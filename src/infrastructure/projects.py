"""F1/F2. A project is a private directory with an exclusive SQLite writer."""

import json
from pathlib import Path
import shutil
import sqlite3
from uuid import uuid4

from platform_core.models import Problem, Project
from .nifti import digest, write_demo
from .records import Records
from .series import SeriesStore
from .lab import LabStore
from .regions import RegionStore


class LocalProject(Records, SeriesStore, LabStore, RegionStore):
    def __init__(self, path, db, project):
        self.path = path
        self.db = db
        self.project = project
        self.source = self.cursor = None
        self.digest = ""
        self.synthetic = False

    @staticmethod
    def _connect(path):
        db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0.12)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA locking_mode=EXCLUSIVE")
            db.execute("BEGIN EXCLUSIVE")
            return db
        except Exception:
            db.close()
            raise

    @classmethod
    def create(cls, parent: Path, project: Project):
        folder = parent.resolve() / project.code
        try:
            folder.mkdir()
        except FileExistsError as exc:
            raise Problem("同名文件夹已存在，请更换项目代号。") from exc
        path = folder / "project.ilproj"
        path.touch(exist_ok=False)
        db = cls._connect(path)
        try:
            with db:
                db.execute("PRAGMA user_version=1")
                db.execute("CREATE TABLE project(code TEXT, subject TEXT, exam TEXT, cursor TEXT)")
                db.execute(
                    "CREATE TABLE volume(id INTEGER PRIMARY KEY CHECK(id=1),"
                    "name TEXT, digest TEXT, synthetic INTEGER)"
                )
                db.execute(
                    "INSERT INTO project VALUES (?,?,?,NULL)",
                    (project.code, project.subject, project.exam),
                )
            return cls(path, db, project)
        except Exception:
            db.close()
            raise

    @classmethod
    def open(cls, path: Path):
        path = path.resolve()
        if path.suffix.lower() != ".ilproj" or not path.is_file():
            raise Problem("请选择 project.ilproj 项目文件。")
        try:
            db = cls._connect(path)
        except sqlite3.OperationalError as exc:
            raise Problem("项目被占用或无法写入。请先关闭其他实例并核对目录权限。") from exc
        try:
            with db:
                if db.execute("PRAGMA user_version").fetchone() not in (
                    (1,),
                    (2,),
                    (3,),
                    (4,),
                    (5,),
                ):
                    raise Problem("不支持该项目版本，未进行修改。")
                code, subject, exam, position = db.execute("SELECT * FROM project").fetchone()
                result = cls(path, db, Project(code, subject, exam))
                row = db.execute("SELECT name, digest, synthetic FROM volume WHERE id=1").fetchone()
                if row:
                    name, result.digest, synthetic = row
                    if name not in {"volume.nii", "volume.nii.gz"}:
                        raise Problem("项目中的资产引用无效。")
                    result.source = path.parent / name
                    if result.source.is_symlink() or not result.source.is_file():
                        raise Problem("项目中的影像缺失，请恢复完整项目文件夹。")
                    result.synthetic = bool(synthetic)
                    result.cursor = tuple(json.loads(position)) if position else None
                return result
        except Exception:
            db.close()
            raise

    def commit(self, ticket):
        suffix = ".nii.gz" if ticket.path and ticket.path.name.lower().endswith(".gz") else ".nii"
        final = self.path.parent / ("volume" + suffix)
        tmp = self.path.parent / (uuid4().hex + suffix)
        if self.source or final.exists():
            raise Problem("项目已有影像或检测到未登记文件，请核对项目目录。")
        try:
            if ticket.path:
                shutil.copyfile(ticket.path, tmp)
            else:
                write_demo(tmp, ticket.volume)
            sha = digest(tmp)
            if ticket.path and sha != ticket.volume.digest:
                raise Problem("文件与预检时不一致，请重新选择并确认。")
            tmp.rename(final)
            try:
                with self.db:
                    self.db.execute(
                        "INSERT INTO volume VALUES (1,?,?,?)",
                        (final.name, sha, int(ticket.volume.synthetic)),
                    )
            except Exception:
                final.unlink(missing_ok=True)
                raise
        finally:
            tmp.unlink(missing_ok=True)
        self.source, self.digest = final, sha
        self.synthetic = ticket.volume.synthetic

    def save(self, cursor):
        with self.db:
            self.db.execute("UPDATE project SET cursor=?", (json.dumps(cursor),))
        self.cursor = cursor

    def close(self):
        self.db.close()
