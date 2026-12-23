"""Simulated research workflow using the same Windows Qt widgets."""

import sys, os, time, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from bootstrap.main import assemble, prepare_app, Window
import numpy as np


class FusionWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = prepare_app()

    def wait(self):
        w = self.w
        until = time.monotonic() + 30
        while w.busy or w.fusion.stop or w.signal_panel.pending:
            self.app.processEvents()
            if time.monotonic() > until:
                self.fail("timeout")
            time.sleep(0.01)
        self.app.processEvents()

    @patch("workbench.window.QMessageBox.warning")
    @patch(
        "workbench.fusion.decision", return_value=("REVIEW", "synthetic only", (True, True, True))
    )
    def test_publish_history_and_revoke(self, dlg, warn):
        with tempfile.TemporaryDirectory() as tmp:
            self.w = w = Window(assemble(), remember=False)
            w.show()
            try:
                self.wait()
                with patch("workbench.window.QFileDialog.getExistingDirectory", return_value=tmp):
                    w.example_action.trigger()
                    self.wait()
                p = w.fusion
                w.tabs.setCurrentWidget(p)
                self.app.processEvents()
                p.auto.click()
                p.cancel.click()
                self.assertIsNone(p.active)
                p.auto.click()
                self.wait()
                self.assertGreater(p.t[0, 3], 8)
                self.assertIsNone(w.current_overlay)
                p.accept.click()
                self.wait()
                self.assertTrue(p.use.isEnabled())
                self.assertEqual(w.current_overlay[2], 1)
                with patch("workbench.fusion.point_dialog", return_value=("P3", "P3")):
                    p.mark.click()
                    self.wait()
                self.assertEqual(len(w.session.fusion.markers), 1)
                p.use.click()
                self.wait()
                self.assertEqual(w.tabs.currentIndex(), 0)
                self.assertEqual(w.signal_panel.focus_channel, "P3")
                w.tabs.setCurrentWidget(p)
                p.freeze.click()
                self.wait()
                frozen = p.active
                p.values[0].setValue(3.0)
                self.assertIsNone(p.loaded)
                self.assertTrue(
                    np.allclose(
                        w.current_overlay[0].inverse,
                        p.b.volume.geometry.inverse @ np.linalg.inv(frozen.matrix),
                    )
                )
                p.undo.click()
                self.assertTrue(np.allclose(p.t, frozen.matrix))
                p.redo.click()
                self.assertFalse(np.allclose(p.t, frozen.matrix))
                p.accept.click()
                self.wait()
                self.assertEqual(p.active.number, 3)
                p.load_history(2)
                self.assertEqual(p.loaded.action, "FREEZE")
                self.assertFalse(p.use.isEnabled())
                self.assertTrue(p.export.isEnabled())
                p.show_active()
                p.revoke.click()
                self.wait()
                self.assertIsNone(p.active)
                self.assertIsNone(w.current_overlay)
                self.assertTrue(all(v.canvas.layer is None for v in w.panels))
                self.assertFalse(w.spatial.view.study_points)
                warn.assert_not_called()
            finally:
                w.close()
