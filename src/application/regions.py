"""G. MRI annotation and physical distance tools. Saved masks are immutable."""

from dataclasses import replace
import hashlib
from datetime import datetime, timezone
import numpy as np
from domain.electrodes import audit
from computing.regions import area
from platform_core.models import Problem
from platform_core.region import Region


def check_index(g, idx):
    if not (len(idx) == 3 and all(type(i) is int and 0 <= i < n for i, n in zip(idx, g.shape))):
        raise Problem("测量位置不在主影像内。")


class RegionCommands:
    region_area = staticmethod(area)

    @staticmethod
    def distance(g, x, y):
        check_index(g, x)
        check_index(g, y)
        return float(np.linalg.norm(g.world(x) - g.world(y)))

    @staticmethod
    def volume_mm3(g, count):
        return abs(float(np.linalg.det(g.affine[:3, :3]))) * count

    def restore_regions(self, store, s):
        items = store.regions()
        for n, r in enumerate(items, 1):
            if (
                not s.volume
                or s.volume.digest != r.volume
                or r.number != n
                or not 0 <= r.parent < n
            ):
                raise Problem("区域记录与主参考影像不匹配。")
            for pos in (r.cursor,) + r.endpoints:
                check_index(s.volume.geometry, pos)
        return replace(s, regions=items)

    def save_region(self, s, label, idx, endpoints, mask, author, note, parent=0):
        self.fusion_session(s)
        audit(author, note)
        if (
            not label.strip()
            or len(label) > 40
            or not label.isprintable()
            or not 0 <= parent <= len(s.regions)
        ):
            raise Problem("请输入区域代号，限 40 字。")
        v = s.volume
        self.store.verify_assets("", v.digest)
        if len(endpoints) not in (0, 2):
            raise Problem("请补全测量点或清除测距。")
        for pos in (idx,) + endpoints:
            check_index(v.geometry, pos)
        if mask.shape != v.geometry.shape or mask.dtype != np.uint8 or mask.max() > 1:
            raise Problem("区域掩膜与主 MRI 不匹配。")
        count = int(mask.sum())
        if not count and not endpoints:
            raise Problem("先选取区域或标记两个测量点。")
        bits = np.packbits(mask.ravel(order="F")).tobytes()
        obj = Region(
            len(s.regions) + 1,
            label.strip(),
            v.digest,
            idx,
            endpoints,
            count,
            hashlib.sha256(bits).hexdigest(),
            author,
            note,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            parent,
        )
        self.store.append_region(obj, bits)
        self.current = replace(s, regions=s.regions + (obj,))
        return self.current, obj

    def region_mask(self, s, r):
        self.fusion_session(s)
        if r not in s.regions or r.volume != s.volume.digest:
            raise Problem("请重选本项目内的区域。")
        self.store.verify_assets("", r.volume)
        return self._read_mask(s, r)

    def _read_mask(self, s, r):
        data = self.store.region_bytes(r.number)
        shape = s.volume.geometry.shape
        n = int(np.prod(shape))
        if len(data) != (n + 7) // 8 or hashlib.sha256(data).hexdigest() != r.digest:
            raise Problem("存储的掩膜损坏，请恢复项目副本。")
        out = np.unpackbits(np.frombuffer(data, dtype=np.uint8), count=n).reshape(shape, order="F")
        if int(out.sum()) != r.count:
            raise Problem("区域体积校验失败。")
        return out

    def export_region(self, s, r, path):
        out = self.region_mask(s, r)
        if not r.count:
            raise Problem("此记录只有距离测量，没有可导出的掩膜。")
        self.store.save_mask(path, out, s.volume.geometry.affine)

    def import_region(self, s, path):
        self.fusion_session(s)
        from domain.validation import check_header

        other = self.reader.read(path, check_header)
        g = s.volume.geometry
        if (
            g.shape != other.geometry.shape
            or not np.allclose(g.affine, other.geometry.affine, rtol=0, atol=1e-4)
            or not np.all((other.pixels == 0) | (other.pixels == 1))
        ):
            raise Problem("请提供与主 MRI 同网格、同方向的 0/1 NIfTI 掩膜。")
        return np.array(other.pixels, dtype=np.uint8, order="F")
