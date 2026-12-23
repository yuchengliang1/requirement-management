"""Real NIfTI IO, SQLite locks, VTK world reslicing and offscreen Qt interactions."""

import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import nibabel as nib
import numpy as np
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from bootstrap.main import assemble, prepare_app
from platform_core.models import Problem, Project
from visualization.planes import PLANES, Slices
from workbench.window import Window


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.service = assemble()
        self.addCleanup(self.service.close)
        self.project = Project("P01", "SUB-1", "MR-01")
        self.service.create(self.folder, self.project)
        self.path = self.folder / "P01/project.ilproj"
        self.input = self.folder / "input.nii.gz"
        self.make_image()

    def make_image(self, units="mm", transform=None, qform=None, data=None):
        if data is None:
            data = np.zeros((20, 21, 22), np.float32)
            data[7, 9, 4] = 100.0
        matrix = np.eye(4) if transform is None else transform
        image = nib.Nifti1Image(data, matrix)
        image.header.set_xyzt_units(units)
        if qform is not None:
            image.set_qform(qform, code=1)
        nib.save(image, self.input)

    def test_a09_lock_and_switch(self):
        other = assemble()
        self.addCleanup(other.close)
        with self.assertRaisesRegex(Problem, "占用"):
            other.open(self.path)
        self.service.close()
        self.assertEqual(other.open(self.path).project, self.project)

    def test_a09_frozen_copy_and_cursor(self):
        ticket = self.service.inspect(self.input)
        self.service.confirm(ticket, "SUB-1", "MR-01")
        self.service.close((7, 9, 4))
        self.input.unlink()
        session = self.service.open(self.path)
        self.assertEqual(session.cursor, (7, 9, 4))
        self.assertFalse(session.volume.pixels.flags.writeable)
        self.assertEqual(session.volume.pixels[session.cursor], 100)
        with self.assertRaises(Problem):
            self.service.inspect(None)

    def test_a10_binding_and_expired_ticket(self):
        ticket = self.service.inspect(self.input)
        with self.assertRaisesRegex(Problem, "不一致"):
            self.service.confirm(ticket, "SUB-1", "OTHER")
        self.assertIsNone(self.service.store.source)
        ticket = self.service.inspect(self.input)
        self.service.create(self.folder, Project("P02", "SUB-1", "MR-01"))
        with self.assertRaisesRegex(Problem, "过期"):
            self.service.confirm(ticket, "SUB-1", "MR-01")
        self.assertIsNone(self.service.store.source)

    def test_source_changed_and_missing_copy(self):
        ticket = self.service.inspect(self.input)
        with self.input.open("ab") as f:
            f.write(b"changed")
        with self.assertRaisesRegex(Problem, "不一致"):
            self.service.confirm(ticket, "SUB-1", "MR-01")
        self.assertIsNone(self.service.store.source)
        self.make_image()
        self.service.confirm(self.service.inspect(self.input), "SUB-1", "MR-01")
        stored = self.service.store.source
        self.service.close()
        stored.unlink()
        with self.assertRaisesRegex(Problem, "缺失"):
            self.service.open(self.path)

    def test_a08_block_bad_header(self):
        for opts, expected in [
            ({"units": "unknown"}, "毫米"),
            ({"qform": np.diag([-1.0, 1.0, 1.0, 1.0])}, "冲突"),
            ({"data": np.zeros((3, 4, 5, 2), np.float32)}, "三维"),
            ({"data": np.full((3, 4, 5), np.nan, np.float32)}, "非有限"),
        ]:
            with self.subTest(opts=expected):
                self.make_image(**opts)
                with self.assertRaisesRegex(Problem, expected):
                    self.service.inspect(self.input)
        self.assertIsNone(self.service.store.source)

    def test_missing_orientation(self):
        image = nib.Nifti1Image(np.zeros((2, 3, 4), np.uint8), None)
        image.header.set_xyzt_units("mm")
        nib.save(image, self.input)
        with self.assertRaisesRegex(Problem, "方向"):
            self.service.inspect(self.input)

    def test_cancel_preflight_preserves_empty_project(self):
        ticket = self.service.inspect(self.input)
        self.service.cancel()
        with self.assertRaisesRegex(Problem, "过期"):
            self.service.confirm(ticket, "SUB-1", "MR-01")
        self.service.close()
        self.assertIsNone(self.service.open(self.path).volume)
        self.assertFalse(list(self.path.parent.glob("*.nii*")))

    def test_changed_asset_does_not_displace_active_project(self):
        self.service.confirm(self.service.inspect(self.input), "SUB-1", "MR-01")
        copy = self.service.store.source
        second = Project("P02", "SUB-2", "MR-02")
        self.service.create(self.folder, second)
        data = np.zeros((20, 21, 22), np.float32)
        self.make_image(data=data)
        copy.write_bytes(self.input.read_bytes())
        with self.assertRaisesRegex(Problem, "不一致"):
            self.service.open(self.path)
        self.assertEqual(self.service.store.project, second)

    def test_a11_known_flipped_point(self):
        self.make_image(
            transform=np.array([[0, -2, 0, 30], [3, 0, 0, -10], [0, 0, -4, 50], [0, 0, 0, 1.0]])
        )
        slices = Slices(self.service.inspect(self.input).volume)
        index = (7, 9, 4)
        np.testing.assert_allclose(slices.geo.world(index), [12, 11, 34])
        self.assertEqual(slices.geo.index((12, 11, 34)), index)
        self.assertIsNone(slices.geo.index((120, 11, 34)))
        for plane, known in zip(PLANES, [(11, 12), (11, 4), (12, 4)]):
            np.testing.assert_allclose(slices.position(plane, index), known)
            self.assertEqual(slices.pick(plane, index, *known), index)
            self.assertEqual(slices.read(plane, index)[known[1], known[0]], 100.0)

    def test_oblique_reslice_interpolation(self):
        data = np.indices((15, 16, 17), dtype=np.float32)
        # A linear field has a known value at every interpolated point.
        field = 2 * data[0] + 3 * data[1] + 5 * data[2]
        self.make_image(
            transform=np.array([[0.8, -0.6, 0, 1], [0.6, 0.8, 0, 2], [0, 0, 2, 3], [0, 0, 0, 1]]),
            data=field,
        )
        slices = Slices(self.service.inspect(self.input).volume)
        index = (6, 7, 8)
        for plane in PLANES:
            x, y = slices.position(plane, index)
            self.assertEqual(slices.pick(plane, index, x, y), index)
            values = slices.read(plane, index)
            i, j = int(x), int(y)
            restored = (
                np.array([1 - y + j, y - j])
                @ values[j : j + 2, i : i + 2]
                @ np.array([1 - x + i, x - i])
            )
            self.assertAlmostEqual(restored, field[index], places=3)


class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = prepare_app()

    def wait(self):
        until = time.monotonic() + 20
        while self.win.busy and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        self.assertFalse(self.win.busy)

    @patch("workbench.window.QMessageBox.warning")
    def test_toolbar_roundtrip(self, warning):
        with tempfile.TemporaryDirectory() as folder:
            self.win = w = Window(assemble(), remember=False)
            w.show()
            try:
                self.wait()
                with (
                    patch("workbench.window.project_dialog", return_value=["P", "S", "E"]),
                    patch("workbench.window.QFileDialog.getExistingDirectory", return_value=folder),
                ):
                    w.new_action.trigger()
                    self.wait()
                self.assertIsNone(w.index)
                with patch("workbench.window.project_dialog", return_value=["S", "E"]):
                    w.sample.click()
                    self.wait()
                self.assertTrue(w.session.volume.synthetic)
                canvas = w.panels[0].canvas
                target = canvas.target()
                point = QPoint(round(target.center().x() + 25), round(target.center().y() + 14))
                QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=point)
                self.assertGreater(w.index[0], 84)
                self.assertLess(w.index[1], 104)
                self.assertTrue(all(p.canvas.index == w.index for p in w.panels))
                w.panels[1].full.click()
                self.assertTrue(w.panels[0].isHidden())
                w.panels[1].full.click()
                self.assertFalse(w.panels[0].isHidden())
                w.sidebar.sync.setChecked(False)
                old = canvas.settings
                w.change_levels(110.0, 60.0)
                self.assertEqual(canvas.settings, old)
                self.assertEqual(w.panels[1].canvas.settings, (110.0, 60.0))
                previous = w.index
                w.save_action.trigger()
                self.wait()
                w.close_action.trigger()
                self.wait()
                self.assertIsNone(w.session.project)
                with patch(
                    "workbench.window.QFileDialog.getOpenFileName",
                    return_value=(str(Path(folder) / "P/project.ilproj"), ""),
                ):
                    w.open_action.trigger()
                    self.wait()
                self.assertEqual(w.index, previous)
                warning.assert_not_called()
            finally:
                w.close()
