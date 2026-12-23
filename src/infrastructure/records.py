"""F1/F2. Add append-only revisions to a v1 project only after EDF confirmation."""

from dataclasses import asdict
import hashlib
import json
import shutil
from uuid import uuid4
from platform_core.models import Problem
from platform_core.review import Event, Point, Snapshot, DipoleFit
from .edf import demo_edf
from .nifti import digest


def read_event(obj):
    def points(rows):
        out = []
        for p in rows:
            info = p.get("fit")
            if info is not None:
                for k in ("channels", "observed", "predicted"):
                    info[k] = tuple(info[k])
                p["fit"] = DipoleFit(**info)
            out.append(Point(**{**p, "xyz": tuple(p["xyz"])}))
        return tuple(out)

    return Event(
        **{
            **obj,
            "channels": tuple(obj["channels"]),
            "direct": points(obj["direct"]),
            "groups": points(obj["groups"]),
        }
    )


def unique_pairs(items):
    d = dict(items)
    if len(d) != len(items):
        raise Problem("输入文件包含重复字段。")
    return d


class Records:
    def restore(self, reader):
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version == 1 or (
            version >= 3
            and not self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='signal'"
            ).fetchone()
        ):
            return None, (), ()
        sha, synth = self.db.execute("SELECT digest,synthetic FROM signal").fetchone()
        r = reader.read(self.path.parent / "signal.edf", bool(synth))
        if r.digest != sha:
            raise Problem("信号文件与导入版本不一致。")
        events = {}
        versions = {}
        for rev, body in self.db.execute("SELECT rev,body FROM events ORDER BY rowid"):
            e = read_event(json.loads(body))
            if e.rev != rev or e.version != (versions.get(e.key, 0) + 1):
                raise Problem("事件修订链不完整。")
            versions[e.key] = e.version
            events[rev] = e
        for fingerprint in {p.fit.fingerprint for e in events.values() for p in e.direct if p.fit}:
            self._checked_model(fingerprint)
        history = []
        for number, rev, body in self.db.execute("SELECT id,rev,body FROM snapshots ORDER BY id"):
            obj = json.loads(body)
            obj["affine"] = tuple(map(tuple, obj["affine"]))
            history.append(Snapshot(number=number, event=events[rev], **obj))
        return r, tuple(events.values()), tuple(history)

    def commit_signal(self, ticket, events, reader):
        final = self.path.parent / "signal.edf"
        if final.exists() or final.is_symlink():
            raise Problem("项目内已有信号文件，请检查项目目录。")
        tmp = self.path.parent / (uuid4().hex + ".edf")
        try:
            if ticket.path:
                shutil.copyfile(ticket.path, tmp)
            else:
                tmp.write_bytes(demo_edf(ticket.depth_demo))
            tmp.rename(final)
            try:
                r = reader.read(final, ticket.recording.synthetic)
                if r.digest != ticket.recording.digest:
                    raise Problem("信号与预检时不一致，请重新选择。")
                with self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    self.db.execute("CREATE TABLE signal(digest TEXT,synthetic INTEGER)")
                    self.db.execute("CREATE TABLE events(rev TEXT PRIMARY KEY,body TEXT)")
                    self.db.execute(
                        "CREATE TABLE snapshots(id INTEGER PRIMARY KEY,rev TEXT,body TEXT,command TEXT UNIQUE)"
                    )
                    self.db.execute("INSERT INTO signal VALUES(?,?)", (r.digest, int(r.synthetic)))
                    self._insert(events)
                    if self.db.execute("PRAGMA user_version").fetchone()[0] < 3:
                        self.db.execute("PRAGMA user_version=2")
                return r
            except Exception:
                final.unlink(missing_ok=True)
                raise
        finally:
            tmp.unlink(missing_ok=True)

    def _insert(self, events):
        def payload(e):
            data = asdict(e)
            for p in data["direct"] + data["groups"]:
                if p["fit"] is None:
                    del p["fit"]
            return json.dumps(data, allow_nan=False)

        self.db.executemany(
            "INSERT INTO events VALUES(?,?)",
            [(e.rev, payload(e)) for e in events],
        )

    @staticmethod
    def read_forward(path):
        try:
            if path.suffix.lower() != ".json" or not path.is_file() or path.is_symlink():
                raise Problem("请选择本地正向模型 JSON 文件。")
            with path.open("rb") as f:
                data = f.read(32 * 1024**2 + 1)
            if len(data) > 32 * 1024**2:
                raise Problem("模型超过 32 MiB，请缩减源空间网格。")
            return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_pairs)
        except (OSError, ValueError, RecursionError) as exc:
            raise Problem("模型不可读，请检查 UTF-8 JSON 格式。") from exc

    def _checked_model(self, fingerprint):
        row = self.db.execute(
            "SELECT body FROM source_models WHERE digest=?", (fingerprint,)
        ).fetchone()
        if not row or hashlib.sha256(row[0].encode()).hexdigest() != fingerprint:
            raise Problem("正向模型缺失或已更改，请恢复完整项目备份。")
        return row[0]

    def saved_forward(self, fingerprint):
        return json.loads(self._checked_model(fingerprint), object_pairs_hook=unique_pairs)

    def append_source(self, event, fingerprint, doc):
        with self.db:
            # This also creates empty image tables for an EEG + primary MRI v2 project.
            self._schema()
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS source_models(digest TEXT PRIMARY KEY,body TEXT)"
            )
            self.db.execute(
                "INSERT OR IGNORE INTO source_models VALUES(?,?)",
                (
                    fingerprint,
                    json.dumps(doc, sort_keys=True, allow_nan=False, separators=(",", ":")),
                ),
            )
            self._checked_model(fingerprint)
            self._insert([event])
            if self.db.execute("PRAGMA user_version").fetchone()[0] < 4:
                self.db.execute("PRAGMA user_version=4")

    def append_events(self, events):
        with self.db:
            self._insert(events)

    def freeze(self, snapshot):
        body = asdict(snapshot)
        del body["number"], body["event"]
        with self.db:
            self.db.execute(
                "INSERT INTO snapshots VALUES(?,?,?,?)",
                (
                    snapshot.number,
                    snapshot.event.rev,
                    json.dumps(body, allow_nan=False),
                    snapshot.command,
                ),
            )

    def verify_assets(self, r, v):
        for path, sha in [(self.path.parent / "signal.edf", r), (self.source, v)]:
            if sha and (not path or path.is_symlink() or not path.is_file() or digest(path) != sha):
                raise Problem("信号或影像文件缺失或已变更，请恢复完整项目备份。")

    @staticmethod
    def bundle(path):
        with path.open("rb") as f:
            data = f.read(4 * 1024**2 + 1)
        if len(data) > 4 * 1024**2:
            raise Problem("事件包超过 4 MiB。")
        try:
            return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_pairs)
        except (ValueError, RecursionError) as exc:
            raise Problem("无法解析 UTF-8 JSON 事件包。") from exc

    @staticmethod
    def publish(path, body):
        if path.suffix.lower() != ".json" or path.exists() or path.is_symlink():
            raise Problem("请选择一个全新的 .json 文件，已有文件不会被覆盖。")
        tmp = path.parent / (uuid4().hex + ".tmp")
        try:
            tmp.write_text(
                json.dumps(body, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
            )
            # Windows rename fails if the target exists.
            tmp.rename(path)
        finally:
            tmp.unlink(missing_ok=True)
