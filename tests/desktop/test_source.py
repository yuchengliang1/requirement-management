"""R06. Scalp EEG inversion, model binding, versioning and Qt regressions."""

import json, sys, os, tempfile, time, unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import numpy as np
from bootstrap.main import prepare_app, Window, assemble
from computing.dipole import fit_dipole, sphere_gain
from domain.source import forward, demonstration
from infrastructure.nifti import write_demo
from infrastructure.edf import demo_edf
from platform_core.models import Problem, Project
from workbench.brain import FitDialog
from PySide6.QtWidgets import QMessageBox


class SourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = assemble().demo()
        cls.doc = demonstration(cls.demo)
        cls.model = forward(cls.demo, cls.doc)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.g = assemble()
        self.addCleanup(self.g.close)

    def test_forward_against_independent_radial_series(self):
        m = self.model
        u = m.sensors / np.linalg.norm(m.sensors, axis=1, keepdims=True)
        for center in ((0, 0, 0), (-16, 28, 36), (24, -12, -16)):
            a = np.array(center, float)
            r = np.linalg.norm(a)
            direction = a / r if r else np.array([0, 0, 1])
            analytic = sphere_gain(m.sensors, a[None, :], m.center, m.radius)[0] @ direction
            coeff = [0] + [(2 * l + 1) * (r / m.radius) ** (l - 1) for l in range(1, 100)]
            reference = np.polynomial.legendre.legval(u @ direction, coeff)
            np.testing.assert_allclose(analytic, reference, atol=1e-10)
            pulse = np.zeros((len(u), 120))
            pulse[:, 110] = reference
            x, fit = fit_dipole(m, pulse, 100, 1000, "", "")
            np.testing.assert_allclose(x, a)
            self.assertGreater(fit.score, 0.999999)
            self.assertEqual(fit.peak, 110)

    def test_manual_event_and_snapshots(self):
        g = self.g
        s = g.example(self.folder)
        path = g.store.path
        s, event = g.edit(s, None, 20450, 20560, "manual")
        self.assertFalse(event.direct)
        p = g.estimate(s, event)
        self.assertEqual(p.fit.peak, 20500)
        self.assertLess(np.linalg.norm(np.array(p.xyz) - (29, -19, 35)), 6)
        self.assertTrue(0.99 < p.fit.distant < p.fit.score)
        self.assertFalse(s.snapshots)
        g.discard_source(p)
        with self.assertRaises(Problem):
            g.attach_source(s, event, p)
        p = g.estimate(s, event)
        s, e, link = g.attach_source(s, event, p)
        self.assertEqual(e.version, 2)
        self.assertEqual(g.selection(e, s.volume, link).index, s.volume.geometry.index(p.xyz))
        again = g.estimate(s, e)
        self.assertEqual(g.attach_source(s, e, again), (s, e, link))
        s, snap = g.review(s, e, link, "ACCEPT", "OTHER", "research", 0, "source")
        old = g.estimate(s, e)
        s, new = g.edit(s, e, 20300, 20480, "new")
        with self.assertRaises(Problem):
            g.attach_source(s, e, old)
        self.assertFalse(new.direct)
        g.close()
        s = g.open(path)
        self.assertEqual(s.snapshots[0], snap)
        self.assertFalse(s.events[-1].direct)
        doc = g.export(s, snap, self.folder / "out.json")
        self.assertTrue(doc["historical"])
        self.assertEqual(doc["origin"], "local-ecd")
        self.assertEqual(doc["xyz"], list(p.xyz))
        self.assertNotIn(p.fit.fingerprint, json.dumps(doc))

    def test_input_rejection(self):
        s = self.demo
        doc = self.doc
        for changes in [
            {"kind": "SEEG"},
            {"montage": "bipolar"},
            {"modality": "MEG"},
            {"unit": "m"},
            {"frame": "LPS"},
            {"radiusMm": None},
            {"centerMm": [50, 0, 0]},
            {"volumeSHA256": "other"},
            {"recordingSHA256": "other"},
            {"channels": ["C4"] * 12},
            {"channels": list(s.recording.channels[:7])},
            {"electrodesMm": [[0, 0, 0]] * 12},
            {"electrodesMm": [[float("nan"), 0, 0]] * 12},
        ]:
            with self.subTest(fields=list(changes)), self.assertRaises(Problem):
                forward(s, {**doc, **changes})
        for a, b in [(50, 110), (12500, 12501), (1000, 21000)]:
            e = replace(s.events[-1], start=a, end=b)
            with self.assertRaises(Problem):
                self.g.estimate(replace(s, events=(e,)), e)
        with self.assertRaises(Problem):
            self.g.estimate(replace(s, volume=None), s.events[0])
        for y in (
            np.zeros((12, 110)),
            np.full((12, 110), np.inf),
            np.tile(np.arange(110), (12, 1)),
        ):
            with self.assertRaises(Problem):
                fit_dipole(self.model, y, 100, 1000, "", "")

    def test_discrete_leadfield_and_ambiguity(self):
        s = self.demo
        doc = self.doc.copy()
        for k in ("centerMm", "radiusMm"):
            del doc[k]
        sites = np.array([[i * 10 - 40, 0, 12] for i in range(9)])
        rng = np.random.default_rng(55)
        gain = rng.normal(size=(9, 12, 3))
        doc.update(kind="leadfield", sourcesMm=sites.tolist(), gain=gain.tolist())
        y = rng.normal(size=(1, 150)) + rng.normal(size=(12, 1))
        y[:, 119:124] += (gain[7] @ np.array([1, -3, 2]))[:, None]
        xyz, f = fit_dipole(forward(s, doc), y, 100, 1000, "", "")
        self.assertEqual(xyz, (30, 0, 12))
        self.assertAlmostEqual(f.score, 1)
        for bad in (gain[:, :10], gain[:, :, :1], np.zeros_like(gain), np.tile(gain[7], (9, 1, 1))):
            with self.assertRaises(Problem):
                fit_dipole(forward(s, {**doc, "gain": bad.tolist()}), y, 100, 1000, "", "")

    def test_external_model_reorder_reopen_and_tamper(self):
        g = self.g
        g.create(self.folder, Project("S-01", "ONE", "A"))
        # Only procedural fixtures, passed through the external-file route.
        mr = self.folder / "reference.nii"
        write_demo(mr, self.demo.volume)
        g.confirm(g.inspect(mr), "ONE", "A")
        edf = self.folder / "external.edf"
        edf.write_bytes(demo_edf())
        s = g.confirm_signal(g.inspect_signal(edf), "ONE", "A")
        s, e = g.edit(s, None, 20450, 20560, "event")
        path = g.store.path
        with self.assertRaises(Problem):
            g.estimate(s, e)
        f = self.folder / "model.json"
        g.source_template(s, f)
        with self.assertRaises(Problem):
            g.estimate(s, e, f)
        doc = json.loads(f.read_text(encoding="utf-8"))
        doc.update(
            centerMm=[0, 0, 0],
            radiusMm=84,
            electrodesMm=self.doc["electrodesMm"][::-1],
            channels=doc["channels"][::-1],
        )
        f.write_text(json.dumps(doc))
        p = g.estimate(s, e, f)
        self.assertEqual(p.xyz, self.golden())
        s, e, link = g.attach_source(s, e, p)
        self.assertEqual(g.store.db.execute("PRAGMA user_version").fetchone()[0], 4)
        g.close()
        f.unlink()
        s = g.open(path)
        q = g.estimate(s, s.events[-1], reuse=p.fit.fingerprint)
        self.assertEqual(q.fit, p.fit)
        (path.parent / "signal.edf").write_bytes(b"changed")
        with self.assertRaises(Problem):
            g.attach_source(s, s.events[-1], q)

    def golden(self):
        return assemble().estimate(self.demo, self.demo.events[-1]).xyz

    def test_model_damage_is_detected(self):
        g = self.g
        s = g.example(self.folder)
        path = g.store.path
        e = s.events[-1]
        g.attach_source(s, e, g.estimate(s, e))
        with g.store.db:
            g.store.db.execute("UPDATE source_models SET body='{}'")
        g.close()
        with self.assertRaises(Problem):
            g.open(path)

    def test_preserve_external_candidates(self):
        s = self.g.example(self.folder)
        e = s.events[0]
        point = self.g.estimate(s, e)
        s, new, link = self.g.attach_source(s, e, point)
        self.assertEqual(new.direct[:-1], e.direct)
        self.assertEqual(new.groups, e.groups)
        self.assertEqual(self.g.selection(new, s.volume).state, "choose")
        self.assertEqual(self.g.selection(new, s.volume, link).point, point)
        self.assertFalse(s.snapshots)


class SourceUITests(unittest.TestCase):
    def wait(self):
        limit = time.monotonic() + 25
        while self.w.busy or self.w.signal_panel.pending:
            self.app.processEvents()
            time.sleep(0.01)
            self.assertLess(time.monotonic(), limit)
        self.app.processEvents()

    @patch.object(QMessageBox, "warning")
    def test_preview_cancel_apply_and_clear(self, warn):
        self.app = prepare_app()
        with tempfile.TemporaryDirectory() as temp:
            self.w = w = Window(assemble(), remember=False)
            w.show()
            try:
                self.wait()
                p = w.signal_panel
                with patch("workbench.window.QFileDialog.getExistingDirectory", return_value=temp):
                    w.example_action.trigger()
                    self.wait()
                p.marked(20450, 20560)
                self.assertFalse(p.source.isEnabled())
                with patch("workbench.signals.editor", return_value=(20450, 20560, "added")):
                    p.new.click()
                    self.wait()
                original = p.current
                with patch.object(FitDialog, "exec", return_value=0):
                    p.source.click()
                    self.wait()
                self.assertEqual(original, p.current)
                self.assertIsNone(p.sel.point)
                with patch.object(FitDialog, "exec", return_value=1):
                    p.source.click()
                    self.wait()
                self.assertEqual(p.sel.point.fit.peak, 20500)
                self.assertTrue(p.detail.isVisible())
                self.assertIsNotNone(p.plot.peak_line)
                self.assertEqual(w.index, p.sel.index)
                self.assertTrue(all(v.canvas.mark == w.index for v in w.panels))
                self.assertIsNotNone(w.spatial.view.marker)
                p.events.setCurrentRow(1)
                self.wait()
                self.assertIsNone(p.plot.peak_line)
                self.assertFalse(p.detail.isVisible())
                self.assertTrue(all(v.canvas.mark is None for v in w.panels))
                self.assertIsNone(w.spatial.view.marker)
                warn.assert_not_called()
            finally:
                w.close()
