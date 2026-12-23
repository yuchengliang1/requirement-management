"""Qt regression including a late waveform and a real mouse drag."""

import os, sys, tempfile, time, unittest
from unittest.mock import patch
from pathlib import Path
from concurrent.futures import Future

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import numpy as np
from bootstrap.main import prepare_app, Window, assemble
from platform_core.models import Volume, Geometry
from visualization.surface import surface


class JointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or prepare_app()
        # Existing tests initialize the process-wide QApplication themselves.

    def wait(self, w):
        until = time.monotonic() + 15
        while (w.busy or w.signal_panel.pending) and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        self.assertFalse(w.busy or w.signal_panel.pending)

    @patch("workbench.window.QMessageBox.warning")
    def test_a02_drag_and_review(self, warning):
        with tempfile.TemporaryDirectory() as folder:
            w = Window(assemble(), remember=False)
            w.show()
            try:
                self.wait(w)
                p = w.signal_panel
                old = p.serial
                p.events.setCurrentRow(1)
                p.finish(old, Future())
                self.wait(w)
                self.assertIsNone(w.panels[0].canvas.mark)
                self.assertEqual(p.span, (13200, 13300))
                p.events.setCurrentRow(2)
                self.assertEqual(p.sel.state, "choose")
                p.choice.setCurrentIndex(2)
                self.assertEqual(p.sel.point.result, "P03@1")
                w.mode.click()
                self.assertTrue(p.isHidden())
                w.mode.click()
                with patch(
                    "workbench.window.QFileDialog.getExistingDirectory", return_value=folder
                ):
                    w.example_action.trigger()
                    self.wait(w)
                self.assertTrue(p.new.isEnabled())
                viewport = p.plot.viewport()
                QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=QPoint(135, 60))
                QTest.mouseMove(viewport, QPoint(240, 60))
                QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=QPoint(240, 60))
                self.wait(w)
                a, b = p.span
                self.assertLess(a, b)
                self.assertIsNone(p.current)
                with patch("workbench.signals.editor", return_value=(a, b, "added")):
                    p.new.click()
                    self.wait(w)
                self.assertEqual(p.current.label, "added")
                with patch(
                    "workbench.signals.decide", return_value=("", "REJECT", "OTHER", "test")
                ):
                    p.review.click()
                    self.wait(w)
                self.assertEqual(w.session.snapshots[0].event, p.current)
                self.assertTrue(p.archive.isEnabled())
                warning.assert_not_called()
            finally:
                w.close()

    def test_projection_physical_spacing(self):
        a = np.diag([2.0, 1.0, 3.0, 1.0])
        g = Geometry((21, 31, 15), a, np.linalg.inv(a))
        pixels = np.zeros(g.shape, dtype=np.float32, order="F")
        pixels[4:16, 6:18, 3:12] = 100
        v = Volume(g, pixels, (0, 100), "test")
        rgb, c, axes, span, depth = surface(v, 0, 0, 50, 96)
        self.assertAlmostEqual(depth[48, 48], 5.5 - 15, delta=0.15)
        self.assertFalse(np.isfinite(depth[0, 0]))
        self.assertTrue(np.allclose(axes @ axes.T, np.eye(3)))
        self.assertEqual(rgb.shape, (96, 96, 3))
