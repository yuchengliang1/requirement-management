"""Signal windows, physical measurements, overlays and binary ROI round trips."""

import os, sys, tempfile, time, unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import numpy as np
import nibabel as nib
from bootstrap.main import assemble, prepare_app, Window
from platform_core.models import Problem, Project
from platform_core.electrodes import Settings
from workbench.analysis import SignalLab


class RegionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.g = g = assemble()
        self.addCleanup(g.close)
        self.affine = np.array([[0, -2, 0, 35], [-3, 0, 0, 50], [0, 0, 1, -10], [0, 0, 0, 1.0]])
        self.data = np.zeros((34, 31, 28), np.int16)
        self.data[11:14, 11:14, 11:14] = 50
        self.data[15, 12, 12] = 50
        path = self.folder / "data.nii"
        self.nifti(path, self.data, self.affine)
        g.create(self.folder, Project("REGION", "Q", "MAIN"))
        self.s = g.confirm(g.inspect(path), "Q", "MAIN")
        self.path = g.store.path

    def nifti(self, path, data, mat):
        img = nib.Nifti1Image(data, mat)
        img.header.set_xyzt_units("mm")
        img.set_sform(mat, code=1)
        nib.save(img, path)

    def test_connected_component_flip_and_export(self):
        g, s = self.g, self.s
        idx = (12, 12, 12)
        v = s.volume
        box, local, limit = g.region_area(v, idx, 12, (40, 60))
        m = np.zeros(v.geometry.shape, dtype=np.uint8, order="F")
        m[box] = local
        self.assertEqual(int(m.sum()), 27)
        self.assertFalse(limit)
        self.assertEqual(m[15, 12, 12], 0)
        self.assertAlmostEqual(g.volume_mm3(v.geometry, 27), 162)
        ends = (idx, (13, 14, 12))
        self.assertAlmostEqual(g.distance(v.geometry, *ends), 5)
        s, r = g.save_region(s, "R", idx, ends, m, "ABC", "region")
        s, r2 = g.save_region(s, "R", idx, ends, np.zeros_like(m), "ABC", "points only", r.number)
        self.assertEqual(r2.parent, 1)
        with self.assertRaises(Problem):
            g.export_region(s, r2, self.folder / "empty.nii")
        path = self.folder / "mask.nii.gz"
        g.close()
        s = g.open(self.path)
        self.assertEqual(s.regions, (r, r2))
        g.export_region(s, r, path)
        np.testing.assert_allclose(nib.load(path).affine, self.affine)
        np.testing.assert_array_equal(g.import_region(s, path), m)
        with self.assertRaises(Problem):
            g.export_region(s, r, path)
        with self.assertRaises(Problem):
            g.region_area(v, idx, 10, (60, 70))
        with self.assertRaises(Problem):
            g.import_region(s, self.folder / "data.nii")
        self.affine[0, 3] += 1
        shifted = self.folder / "shift.nii"
        self.nifti(shifted, m, self.affine)
        with self.assertRaises(Problem):
            g.import_region(s, shifted)

    def test_physical_ball_and_mask_integrity(self):
        g, s = self.g, self.s
        box, local, _ = g.region_area(s.volume, (0, 0, 0), 2.1)
        self.assertEqual(int(local.sum()), 4)
        m = np.zeros(self.data.shape, np.uint8)
        m[box] = local
        s, r = g.save_region(s, "A", (0, 0, 0), (), m, "Q", "test")
        with g.store.db:
            g.store.db.execute("UPDATE regions SET mask=x'00'")
        with self.assertRaises(Problem):
            g.region_mask(s, r)

    def test_average_reference_and_export(self):
        g = self.g
        g.close()
        s = g.example(self.folder)
        settings = Settings("average", 1, 120, 50)
        t = g.inspect_window(s, (0, 1, 2), settings, 12000, 13000)
        np.testing.assert_allclose(t.values.mean(axis=0), 0, atol=1e-9)
        s, e = g.edit(s, None, 1, 10, "edge")
        args = ((0, 1, 2), settings, 1, [s.events[0].rev, e.rev])
        ms, rows, used, skipped = g.compare_epochs(s, *args)
        self.assertEqual(rows.shape, (1, 700))
        self.assertAlmostEqual(rows[0, :200].mean(), 0, places=9)
        self.assertEqual(ms[200], 0)
        self.assertEqual(skipped, [e.rev])
        doc = g.save_analysis(
            s, (0, 1, 2), settings, 12000, 13000, 1, args[-1], self.folder / "avg.json"
        )
        self.assertEqual(doc["skipped"], 1)
        np.testing.assert_allclose(rows[0], doc["averageUv"])
        with self.assertRaises(Problem):
            g.compare_epochs(s, (1, 2), settings, 0, args[-1])
        with self.assertRaises(Problem):
            g.inspect_window(s, (1,), settings, 0, 50)


class PreviewTests(unittest.TestCase):
    @patch("workbench.window.QMessageBox.warning")
    def test_panel_switching_and_reopening(self, warn):
        app = prepare_app()
        with tempfile.TemporaryDirectory() as tmp:
            w = Window(assemble(), remember=False)
            w.show()

            def wait(dialog=None):
                until = time.monotonic() + 25
                while w.busy or w.signal_panel.pending or (dialog and dialog.task):
                    app.processEvents()
                    time.sleep(0.01)
                    self.assertLess(time.monotonic(), until)
                app.processEvents()

            try:
                wait()
                dlg = SignalLab(w.signal_panel)
                dlg.show()
                wait(dlg)
                dlg.toggle(dlg.events, True)
                dlg.mode.setCurrentIndex(3)
                dlg.compute()
                wait(dlg)
                self.assertEqual(dlg.result[1].shape, (4, 700))
                dlg.close()
                with patch("workbench.window.QFileDialog.getExistingDirectory", return_value=tmp):
                    w.example_action.trigger()
                    wait()
                u = w.region
                w.tabs.setCurrentWidget(u)
                u.draw("add")
                wait()
                count = u.mask.sum()
                self.assertGreater(count, 0)
                u.undo.click()
                self.assertFalse(u.mask.any())
                u.redo.click()
                self.assertEqual(u.mask.sum(), count)
                u.name.setText("ROI")
                with patch("workbench.regions.reason", return_value=("Q", "test")):
                    u.save()
                    wait()
                self.assertEqual(u.saved_region.count, count)
                u.new()
                u.open_version(1)
                wait()
                self.assertEqual(u.mask.sum(), count)
                self.assertFalse(u.dirty)
                warn.assert_not_called()
            finally:
                w.region.dirty = False
                w.close()
