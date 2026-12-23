"""G. Only saved, verified region revisions enter a model or derivative."""

from computing.structures import describe, combine, compare_masks, triangulate, sample_regions
from domain.electrodes import audit
from domain.scene import check_scene
from platform_core.models import Problem


class StructureCommands:
    compare_structures = staticmethod(compare_masks)

    def example_regions(self, s):
        for label, idx, mask in sample_regions(s.volume):
            s, _ = self.save_region(
                s,
                label,
                idx,
                (),
                mask.astype("uint8", order="F"),
                "DEMO",
                "合成体模教学选区，不代表真实解剖分界",
            )
        return s

    def structures(self, s, numbers):
        self.fusion_session(s)
        if not 1 <= len(numbers) <= 6 or len(set(numbers)) != len(numbers):
            raise Problem("一次请选择 1 至 6 个不同的已保存区域。")
        v = s.volume
        self.store.verify_assets("", v.digest)
        items = []
        for n in numbers:
            if type(n) is not int or not 1 <= n <= len(s.regions):
                raise Problem("区域不存在，请重新载入。")
            r = s.regions[n - 1]
            if not r.count or r.volume != v.digest or r.number != n:
                raise Problem("只能读取主 MRI 上已保存且非空的区域。")
            items.append(describe(v.geometry, r, self._read_mask(s, r)))
        return tuple(items)

    def derive_region(self, s, first, second, op, name, idx, user, note):
        audit(user, note)
        a, b = self.structures(s, (first, second))
        mask = combine(a, b, op)
        if not mask.any():
            raise Problem("运算结果为空，未创建新区域。")
        method = {"union": "并集", "common": "交集", "subtract": "减去"}[op]
        reason = f"区域 #{first} {method} #{second}  /  {note.strip()}"
        if len(reason) > 500:
            raise Problem("请缩短理由，连同来源记录最多 500 字。")
        return self.save_region(s, name, idx, (), mask, user, reason)

    def model_contacts(self, s):
        points = []
        for shaft in s.lab.live():
            active = s.fusion.active("MR0", shaft.series)
            series = s.fusion.get(shaft.series)
            if not active or not series or not series.volume or shaft.digest != series.digest:
                continue
            for i, c in enumerate(shaft.contacts):
                if c.excluded:
                    continue
                xyz = self.project_xyz(active.matrix, c.xyz)
                idx = s.volume.geometry.index(xyz)
                if idx is not None:
                    points.append((shaft.name(i), xyz, idx, shaft.number, active.number))
        return tuple(points)

    def export_models(self, s, styles, path):
        """Each input is a region revision, an RGB tuple and opacity in percent."""
        if any(
            len(color) != 3
            or any(type(x) is not int or not 0 <= x <= 255 for x in color)
            or type(alpha) is not int
            or not 1 <= alpha <= 100
            for _, color, alpha in styles
        ):
            raise Problem("模型颜色或不透明度无效。")
        items = self.structures(s, tuple(n for n, _, _ in styles))

        def models():
            for obj, (_, color, alpha) in zip(items, styles):
                g = s.volume.geometry
                info = dict(
                    region=obj.region.number,
                    maskSHA256=obj.region.digest,
                    voxels=obj.region.count,
                    volumeMm3=self.volume_mm3(g, obj.region.count),
                    centroidMm=obj.centroid,
                    rgb=color,
                    opacity=alpha / 100,
                )
                yield info, triangulate(g, obj)

        return self.store.save_models(path, models(), len(items))

    def model_view(self, s, scene):
        self.fusion_session(s)
        contacts = self.model_contacts(s)
        numbers = check_scene(s, scene, len(contacts))
        items = self.structures(s, numbers)
        rows = []
        sources = set()
        if scene["showContacts"] or scene["contact"]:
            for name, xyz, idx, shaft, registration in contacts:
                series = s.fusion.get(s.lab.shafts[shaft - 1].series)
                if series.key not in sources:
                    self.store.verify_series(series)
                    sources.add(series.key)
                rows.append(
                    dict(
                        contact=name,
                        shaft=shaft,
                        registration=registration,
                        ctSHA256=series.digest,
                        rasMm=[round(float(x), 6) for x in xyz],
                        voxel=list(idx),
                        regions=[a.region.number for a in items if a.mask[idx]],
                    )
                )
        if scene["contact"] and rows[scene["contact"] - 1]["voxel"] != scene["cursor"]:
            raise Problem("触点与视图位置不一致，请重新定位。")
        dependencies = [dict(region=a.region.number, maskSHA256=a.region.digest) for a in items]
        return items, dict(
            schema="image-lead.model-view/1",
            researchOnly=True,
            space="MRI RAS+ mm",
            mriSHA256=s.volume.digest,
            regions=dependencies,
            contacts=rows,
            view=scene,
        )

    def save_model_view(self, s, scene, path):
        _, doc = self.model_view(s, scene)
        self.store.publish(path, doc)

    def load_model_view(self, s, path):
        self.fusion_session(s)
        try:
            doc = self.store.bundle(path)
        except Problem as exc:
            raise Problem("无法读取模型视图，请使用 4 MiB 以内的 UTF-8 JSON。") from exc
        if not isinstance(doc, dict) or doc.get("schema") != "image-lead.model-view/1":
            raise Problem("请选择 Image Lead 模型视图 JSON。")
        scene = doc.get("view")
        items, expected = self.model_view(s, scene)
        if expected != doc:
            raise Problem("主 MRI、区域、触点或配准信息不一致，未恢复视图。")
        return items, scene
