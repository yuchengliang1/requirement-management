"""Synthetic geometry, occlusion, immutable derivatives, export and visual replay."""

import os, sys, json, struct, tempfile, time, unittest, zipfile
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import nibabel as nib
import numpy as np
from PySide6.QtCore import Qt
from bootstrap.main import assemble, prepare_app, Window
from computing.structures import triangulate
from platform_core.models import Problem, Project
from visualization.structures import render_models


class ModelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.g = g = assemble()
        self.addCleanup(g.close)
        affine = np.array([[0, -2, 0, 45], [-3, 0, 0, 57], [0, 0, 1.5, -8], [0, 0, 0, 1.0]])
        shape = (24, 20, 22)
        img = nib.Nifti1Image(np.arange(np.prod(shape), dtype=np.int16).reshape(shape), affine)
        img.header.set_xyzt_units("mm")
        img.set_sform(affine, code=1)
        path = self.root / "image.nii"
        nib.save(img, path)
        g.create(self.root, Project("NO-IDENTITY", "SUBJECT", "TEST"))
        s = g.confirm(g.inspect(path), "SUBJECT", "TEST")
        self.geo = s.volume.geometry
        self.idx = (4, 6, 8)
        self.a = np.zeros(shape, np.uint8, order="F")
        self.a[:8, 3:10, 4:14] = 1
        self.b = np.zeros_like(self.a)
        self.b[4:12, 3:10, 4:14] = 1
        for mask in (self.a, self.b):
            s, _ = g.save_region(s, "PRIVATE-REGION", self.idx, (), mask, "PRIVATE-USER", "why")
        self.s = s
        self.items = g.structures(s, (1, 2))
        self.styles = ((1, (240, 0, 0), 100), (2, (0, 210, 0), 100))

    def test_border_closure_outward_winding_reflection_and_spacing(self):
        a = self.items[0]
        self.assertFalse(a.mask.flags.writeable)
        center = self.geo.world((3.5, 6, 8.5))
        np.testing.assert_allclose(a.centroid, center)
        mesh = triangulate(self.geo, a)
        np.testing.assert_allclose(mesh.vertices.min(axis=0), center - [7, 12, 7.5])
        np.testing.assert_allclose(mesh.vertices.max(axis=0), center + [7, 12, 7.5])
        xyz = mesh.vertices[mesh.faces]
        normals = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
        self.assertTrue(np.all(((xyz.mean(axis=1) - center) * normals).sum(axis=1) > 0))
        edges = np.vstack([mesh.faces[:, [i, (i + 1) % 3]] for i in range(3)])
        self.assertTrue(
            (np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)[1] == 2).all()
        )

    def test_depth_clip_pick_and_coincident_surfaces(self):
        def render(clip=None, styles=self.styles, items=self.items):
            rgb, c, axes, span, d = render_models(self.geo, items, styles, 0, 0, clip, 101)
            return rgb[50, 50], c + axes[2] * d[50, 50], d

        # Posterior viewer looks along +A. Higher I is nearer, so B occludes A.
        rgb, hit, _ = render()
        self.assertGreater(rgb[1], rgb[0])
        self.assertEqual(self.b[self.geo.index(hit)], 1)
        rgb, hit, _ = render((1, 1, 49.0))
        self.assertGreater(rgb[0], rgb[1])
        self.assertGreaterEqual(hit[1], 49.0 - 1e-5)
        self.assertEqual(self.a[self.geo.index(hit)], 1)
        # The clipped front falls in the intersection, so later B wins.
        rgb, hit, _ = render((1, 1, 40.0))
        self.assertGreater(rgb[1], rgb[0])
        self.assertTrue(np.isnan(render((1, -1, -100))[2]).all())
        self.assertTrue(np.isnan(render(styles=())[2]).all())
        rgb, _, _ = render(styles=((1, (240, 0, 0), 100), (2, (0, 210, 0), 40)))
        self.assertTrue(rgb[0] > 0 and rgb[1] > 0)

    def test_immutable_derived_versions_and_empty_results(self):
        g, s = self.g, self.s
        self.assertEqual(g.compare_structures(*self.items), (280, 840, 280, 0.5))
        for op, expected in (
            ("union", self.a | self.b),
            ("common", self.a & self.b),
            ("subtract", self.a & (1 - self.b)),
        ):
            s, r = g.derive_region(s, 1, 2, op, "C", self.idx, "tester", "check")
            self.assertIn("#2", r.note)
            np.testing.assert_array_equal(g.region_mask(s, r), expected)
        with self.assertRaises(Problem):
            g.derive_region(s, 2, 5, "common", "D", self.idx, "tester", "empty")
        with self.assertRaises(Problem):
            g.structures(self.s, (1,))
        path = g.store.path
        g.close()
        s = g.open(path)
        self.assertEqual(len(s.regions), 5)
        np.testing.assert_array_equal(g.region_mask(s, s.regions[0]), self.a)
        for bad in ((), (0,), (1, 1), (1, 2, 3, 4, 5, 6, 7), (-1,)):
            with self.assertRaises(Problem):
                g.structures(s, bad)

    def test_mesh_exports_reverify_and_no_partial_files(self):
        g, s = self.g, self.s
        path = self.root / "scene.zip"
        faces = g.export_models(s, self.styles, path)
        with zipfile.ZipFile(path) as z:
            self.assertEqual(set(z.namelist()), {"regions.obj", "regions.mtl", "regions.json"})
            raw = z.read("regions.json")
            self.assertNotIn(b"PRIVATE", raw)
            doc = json.loads(raw)
            self.assertAlmostEqual(doc["models"][0]["volumeMm3"], 560 * 9)
            lines = z.read("regions.obj").splitlines()
            vertices = [x for x in lines if x.startswith(b"v ")]
            triangles = [x for x in lines if x.startswith(b"f ")]
            self.assertEqual(len(triangles), faces)
            self.assertEqual(max(int(i) for x in triangles for i in x.split()[1:]), len(vertices))
        stl = self.root / "mesh.stl"
        count = g.export_models(s, self.styles[:1], stl)
        data = stl.read_bytes()
        self.assertEqual(len(data), 84 + 50 * count)
        self.assertEqual(struct.unpack_from("<I", data, 80)[0], count)
        with self.assertRaises(Problem):
            g.export_models(s, self.styles[:1], stl)
        self.assertEqual(data, stl.read_bytes())
        broken = self.root / "broken.zip"
        with patch(
            "application.structures.triangulate",
            side_effect=[triangulate(self.geo, self.items[0]), Problem("failed")],
        ):
            with self.assertRaises(Problem):
                g.export_models(s, self.styles, broken)
        self.assertFalse(broken.exists())
        self.assertFalse(list(self.root.glob("*.part")))
        with g.store.db:
            g.store.db.execute("UPDATE regions SET mask=x'00' WHERE id=2")
        with self.assertRaises(Problem):
            g.export_models(s, self.styles, broken)
        self.assertFalse(broken.exists())

    def test_replay_validates_geometry_and_display_values(self):
        scene = dict(
            layers=[[1, [255, 255, 0], 100, True], [2, [0, 255, 127], 65, False]],
            camera=[324, 30, 1.7],
            cursor=list(self.idx),
            section=-2,
            active=1,
            compare=2,
            contact=0,
            showContacts=False,
        )
        file = self.root / "view.json"
        self.g.save_model_view(self.s, scene, file)
        self.assertEqual(self.g.load_model_view(self.s, file)[1], scene)
        doc = json.loads(file.read_text(encoding="utf8"))
        self.assertEqual(doc["contacts"], [])
        doc["regions"][0]["maskSHA256"] = "invalid"
        file.write_text(json.dumps(doc))
        with self.assertRaises(Problem):
            self.g.load_model_view(self.s, file)
        for field, bad in [
            ("camera", [0, 0, float("nan")]),
            ("cursor", [-1, 0, 0]),
            ("layers", [[1, [0, 0, 256], 100, True]]),
            ("active", False),
            ("section", 4),
            ("contact", 1),
        ]:
            with self.assertRaises(Problem):
                self.g.model_view(self.s, dict(scene, **{field: bad}))


class ModelWindowTests(unittest.TestCase):
    @patch("workbench.window.QMessageBox.warning")
    def test_example_contact_replay_and_project_switch(self, warn):
        app = prepare_app()
        with tempfile.TemporaryDirectory() as tmp:
            w = Window(assemble(), remember=False)
            w.show()
            m = w.models

            def wait():
                until = time.monotonic() + 30
                app.processEvents()
                while w.busy or w.signal_panel.pending or m.timer.isActive() or m.pending:
                    app.processEvents()
                    time.sleep(0.01)
                    self.assertLess(time.monotonic(), until)
                app.processEvents()

            try:
                wait()
                w.tabs.setCurrentWidget(m)
                self.assertFalse(m.items)
                with patch(
                    "workbench.structures.QFileDialog.getExistingDirectory", return_value=tmp
                ):
                    m.example_button.click()
                wait()
                self.assertEqual(len(m.items), 4)
                self.assertEqual(len(m.contacts), 14)
                self.assertIsNotNone(m.view.buffer)
                m.contact.setCurrentIndex(3)
                m.visit(3)
                m.alpha.setValue(64)
                m.clip.setCurrentIndex(1)
                m.layers.item(0).setCheckState(Qt.Unchecked)
                m.rotate(-51, 18)
                wait()
                scene = m.scene()
                path = Path(tmp) / "view.json"
                with patch(
                    "workbench.structures.QFileDialog.getSaveFileName", return_value=(str(path), "")
                ):
                    m.save_view.click()
                wait()
                doc = json.loads(path.read_text(encoding="utf8"))
                self.assertEqual(doc["contacts"][2]["regions"], [2, 4])
                self.assertEqual(doc["contacts"][2]["contact"], "A03")
                m.reset_view()
                m.visibility(True)
                m.show_points.setChecked(False)
                with patch(
                    "workbench.structures.QFileDialog.getOpenFileName", return_value=(str(path), "")
                ):
                    m.restore_view.click()
                wait()
                self.assertEqual(m.scene(), scene)
                self.assertEqual(m.viewer.idx, m.contacts[2][2])
                for i, code in enumerate((0, -3, 3, -2, 2, -1, 1)):
                    m.apply_view((m.items, dict(scene, section=code)))
                    self.assertEqual(m.clip.currentIndex(), i)
                    self.assertEqual(m.scene()["section"], code)
                wait()
                with patch(
                    "workbench.structures.derivation",
                    return_value=("common", "C", "tester", "exercise"),
                ):
                    m.derive.click()
                wait()
                self.assertEqual(len(w.session.regions), 5)
                self.assertEqual(m.current().region.number, 5)
                m.edit.click()
                wait()
                self.assertEqual(w.region.saved_region.number, 5)
                w.tabs.setCurrentWidget(m)
                m.rotate(1, 2)
                w.close_project()
                wait()
                self.assertIsNone(m.view.buffer)
                self.assertFalse(m.items)
                self.assertFalse(m.contacts)
                warn.assert_not_called()
            finally:
                w.close()
