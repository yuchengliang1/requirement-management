"""F. Immutable electrode revisions and review references in one local project."""

import csv
from dataclasses import asdict
import json
from uuid import uuid4
from platform_core.models import Problem
from platform_core.electrodes import Contact, Shaft, Evidence, Settings
from .records import read_event
from .series import encode


class LabStore:
    def _lab_tables(self):
        self._schema()
        self.db.execute("CREATE TABLE IF NOT EXISTS shafts(id INTEGER PRIMARY KEY,body TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS joint(id INTEGER PRIMARY KEY,body TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS corrections(id INTEGER PRIMARY KEY,body TEXT)")
        self.db.execute("PRAGMA user_version=5")

    def append_shaft(self, shaft):
        with self.db:
            self._lab_tables()
            self.db.execute("INSERT INTO shafts VALUES(?,?)", (shaft.number, encode(shaft)))

    def append_joint(self, item):
        with self.db:
            self._lab_tables()
            self.db.execute("INSERT INTO joint VALUES(?,?)", (item.number, encode(item)))

    def load_lab(self):
        if self.db.execute("PRAGMA user_version").fetchone()[0] < 5:
            return (), ()
        shafts = []
        for i, body in self.db.execute("SELECT id,body FROM shafts ORDER BY id"):
            obj = json.loads(body)
            obj["contacts"] = tuple(
                Contact(**{**c, "xyz": tuple(c["xyz"])}) for c in obj["contacts"]
            )
            a = Shaft(**obj)
            if a.number != i:
                raise Problem("电极记录序号不一致。")
            shafts.append(a)
        reviews = []
        for i, body in self.db.execute("SELECT id,body FROM joint ORDER BY id"):
            obj = json.loads(body)
            obj["pair"] = tuple(obj["pair"])
            obj["settings"] = Settings(**obj["settings"])
            item = Evidence(**obj)
            if item.number != i:
                raise Problem("联合复核序号不一致。")
            row = self.db.execute("SELECT body FROM events WHERE rev=?", (item.event,)).fetchone()
            reviews.append((item, read_event(json.loads(row[0])) if row else None))
        return shafts, reviews

    def revise_marker(self, old, new, user, reason, stamp):
        with self.db:
            self._lab_tables()
            ids = [
                i
                for i, body in self.db.execute("SELECT id,body FROM marks")
                if json.loads(body) == json.loads(encode(old))
            ]
            if len(ids) != 1:
                raise Problem("原标记已变化，请重新打开项目。")
            entry = dict(
                before=asdict(old),
                after=asdict(new) if new else None,
                author=user,
                reason=reason,
                when=stamp,
            )
            self.db.execute(
                "INSERT INTO corrections(body) VALUES(?)", (json.dumps(entry, allow_nan=False),)
            )
            if new:
                self.db.execute("UPDATE marks SET body=? WHERE id=?", (encode(new), ids[0]))
            else:
                self.db.execute("DELETE FROM marks WHERE id=?", ids)

    def marker_history(self):
        if self.db.execute("PRAGMA user_version").fetchone()[0] < 5:
            return []
        return [
            json.loads(x[0])
            for x in self.db.execute("SELECT body FROM corrections ORDER BY id DESC")
        ]

    @staticmethod
    def channel_map(path):
        try:
            if (
                path.suffix.lower() != ".csv"
                or not path.is_file()
                or path.is_symlink()
                or path.stat().st_size > 65536
            ):
                raise Problem("请选择 64 KiB 内的本地 CSV 文件。")
            with path.open(encoding="utf-8-sig", newline="") as file:
                rows = csv.reader(file, strict=True)
                if next(rows, None) != ["contact", "channel"]:
                    raise Problem("CSV 第一行应为 contact,channel。")
                data = {}
                for key, ch in rows:
                    if key in data or not ch or ch in data.values():
                        raise Problem("映射有空通道或重复项。")
                    data[key] = ch
                return data
        except (OSError, ValueError, csv.Error) as exc:
            raise Problem("无法读取两列 UTF-8 映射表。") from exc

    @staticmethod
    def report(path, text):
        if path.suffix.lower() != ".html" or path.exists() or path.is_symlink():
            raise Problem("请指定新的 .html 文件。")
        tmp = path.parent / (uuid4().hex + ".tmp")
        try:
            tmp.write_text(text, encoding="utf-8")
            tmp.rename(path)
        finally:
            tmp.unlink(missing_ok=True)
