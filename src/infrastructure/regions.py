"""F. Bounded packed masks in SQLite and a fresh NIfTI with primary MRI geometry."""

from dataclasses import asdict
import json
from uuid import uuid4
import nibabel as nib
from platform_core.models import Problem
from platform_core.region import Region
from .meshes import save_models


class RegionStore:
    save_models = staticmethod(save_models)

    def regions(self):
        if not self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='regions'"
        ).fetchone():
            return ()
        items = []
        for n, body in self.db.execute("SELECT id,body FROM regions ORDER BY id"):
            data = json.loads(body)
            data["cursor"] = tuple(data["cursor"])
            data["endpoints"] = tuple(tuple(pt) for pt in data["endpoints"])
            if data["number"] != n:
                raise Problem("区域序号不匹配。")
            items.append(Region(**data))
        return tuple(items)

    def append_region(self, obj, bits):
        with self.db:
            self._lab_tables()
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS regions(id INTEGER PRIMARY KEY,body TEXT,mask BLOB)"
            )
            self.db.execute(
                "INSERT INTO regions VALUES(?,?,?)",
                (obj.number, json.dumps(asdict(obj), allow_nan=False), bits),
            )

    def region_bytes(self, n):
        row = self.db.execute("SELECT mask FROM regions WHERE id=?", (n,)).fetchone()
        if not row:
            raise Problem("找不到区域。")
        return row[0]

    @staticmethod
    def save_mask(path, mask, affine):
        if (
            path.exists()
            or path.is_symlink()
            or not path.name.lower().endswith((".nii", ".nii.gz"))
        ):
            raise Problem("请选择全新的 .nii 或 .nii.gz 文件。")
        temp = path.parent / (
            uuid4().hex + (".nii.gz" if path.name.lower().endswith(".gz") else ".nii")
        )
        try:
            img = nib.Nifti1Image(mask, affine)
            img.header.set_xyzt_units("mm")
            img.set_sform(affine, code=1)
            img.set_qform(None, code=0)
            nib.save(img, temp)
            temp.rename(path)
        finally:
            temp.unlink(missing_ok=True)
