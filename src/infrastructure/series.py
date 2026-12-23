"""F1/F2. Version 3 is additive. Original v1 and v2 projects open without migration."""

from dataclasses import asdict, replace
import json
import shutil
from uuid import uuid4
from platform_core.models import Problem
from platform_core.fusion import Display, Entry, Fusion, Marker, Series
from .nifti import digest, write_demo


def primary_series(project, volume):
    return Series("MR0", project.exam, "MRI", "MRI", "未知", "", volume.digest, volume)


def encode(value):
    return json.dumps(asdict(value), allow_nan=False)


def entry_from(body):
    data = json.loads(body)
    for key in ("matrix", "initial"):
        data[key] = tuple(tuple(r) for r in data[key])
    data["checks"] = tuple(data["checks"])
    data["landmarks"] = tuple(
        (str(kind), tuple(src), tuple(dst)) for kind, src, dst in data.get("landmarks", ())
    )
    data["markers"] = tuple(Marker(**{**p, "xyz": tuple(p["xyz"])}) for p in data["markers"])
    view = data["view"]
    for key in ("index", "fixed_levels", "moving_levels"):
        view[key] = tuple(view[key])
    data["view"] = Display(**view)
    return Entry(**data)


class SeriesStore:
    def _schema(self):
        self.db.execute("BEGIN IMMEDIATE")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS images(id TEXT PRIMARY KEY, asset TEXT UNIQUE, body TEXT)"
        )
        self.db.execute("CREATE TABLE IF NOT EXISTS alignments(id INTEGER PRIMARY KEY, body TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS marks(id INTEGER PRIMARY KEY, body TEXT)")
        if self.db.execute("PRAGMA user_version").fetchone()[0] < 3:
            self.db.execute("PRAGMA user_version=3")

    def restore_fusion(self, primary, reader, validate):
        images = {}
        if primary:
            images["MR0"] = primary_series(self.project, primary)
        if self.db.execute("PRAGMA user_version").fetchone()[0] < 3:
            return Fusion(tuple(images.values()))
        for key, asset, body in self.db.execute("SELECT id,asset,body FROM images ORDER BY rowid"):
            obj = json.loads(body)
            if obj["key"] != key or not key.isascii() or not key.isalnum() or len(key) > 32:
                raise Problem("序列索引损坏。")
            synthetic = obj.pop("synthetic")
            display_limits = obj.pop("limits", None)
            if key == "MR0":
                if not primary or asset != self.source.name or primary.digest != obj["digest"]:
                    raise Problem("参考影像不匹配。")
                v = primary
            else:
                if asset not in {key + ".nii", key + ".nii.gz"}:
                    raise Problem("影像副本路径不合法。")
                path = self.path.parent / asset
                v = None
                if path.is_file() and not path.is_symlink() and digest(path) == obj["digest"]:
                    if sum(s.volume.pixels.nbytes for s in images.values() if s.volume) > 1024**3:
                        raise Problem("影像总容量超过预览上限。")
                    v = replace(reader.read(path, validate), synthetic=synthetic)
                    if v.digest != obj["digest"]:
                        raise Problem("影像在打开时被修改。")
            if (
                v
                and display_limits
                and len(display_limits) == 2
                and display_limits[1] > display_limits[0]
            ):
                v = replace(v, limits=tuple(display_limits))
            elif v and synthetic and obj["modality"] == "CT":
                v = replace(v, limits=(-980.0, 2050.0))
            images[key] = Series(**{**obj, "volume": v})
        history = tuple(
            entry_from(row[0]) for row in self.db.execute("SELECT body FROM alignments ORDER BY id")
        )
        marks = []
        for (body,) in self.db.execute("SELECT body FROM marks ORDER BY id"):
            obj = json.loads(body)
            marks.append(Marker(**{**obj, "xyz": tuple(obj["xyz"])}))
        return Fusion(tuple(images.values()), history, tuple(marks))

    def store_series(self, series, source):
        base = series.key == "MR0"
        suffix = ".nii.gz" if source and source.name.lower().endswith(".gz") else ".nii"
        final = self.path.parent / (("volume" if base else series.key) + suffix)
        tmp = self.path.parent / (uuid4().hex + suffix)
        if final.exists() or final.is_symlink() or (base and self.source):
            raise Problem("目标副本已存在。")
        try:
            if source:
                shutil.copyfile(source, tmp)
            else:
                write_demo(tmp, series.volume)
            sha = digest(tmp)
            if source and sha != series.digest:
                raise Problem("影像已变化，请重新预检。")
            series = replace(series, digest=sha, volume=replace(series.volume, digest=sha))
            meta = asdict(replace(series, volume=None))
            meta["synthetic"] = series.volume.synthetic
            meta["limits"] = series.volume.limits
            tmp.rename(final)
            try:
                with self.db:
                    self._schema()
                    if base:
                        self.db.execute(
                            "INSERT INTO volume VALUES (1,?,?,?)",
                            (final.name, sha, int(series.volume.synthetic)),
                        )
                    self.db.execute(
                        "INSERT INTO images VALUES (?,?,?)",
                        (series.key, final.name, json.dumps(meta)),
                    )
            except Exception:
                final.unlink(missing_ok=True)
                raise
        finally:
            tmp.unlink(missing_ok=True)
        if base:
            self.source, self.digest, self.synthetic = final, sha, series.volume.synthetic
        return series

    def verify_series(self, series):
        if series.key == "MR0":
            path = self.source
        else:
            (name,) = self.db.execute(
                "SELECT asset FROM images WHERE id=?", (series.key,)
            ).fetchone()
            path = self.path.parent / name
        if not path or path.is_symlink() or not path.is_file() or digest(path) != series.digest:
            raise Problem("影像缺失或已改变，已阻止使用。请重开项目并恢复原始副本。")

    def append_entry(self, entry):
        with self.db:
            self.db.execute("INSERT INTO alignments VALUES (?,?)", (entry.number, encode(entry)))

    def append_marker(self, marker):
        with self.db:
            self._schema()
            self.db.execute("INSERT INTO marks(body) VALUES (?)", (encode(marker),))
