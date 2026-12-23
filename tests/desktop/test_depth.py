"""RF06, RF07, RF10 and R04-R08. Nonclinical offline evidence workflows."""

from dataclasses import replace
import json, sys, tempfile, os, time, unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import numpy as np
from bootstrap.main import assemble, prepare_app, Window
from platform_core.models import Problem, Project
from platform_core.electrodes import Settings, Contact
from platform_core.fusion import Display
from computing.traces import condition, spectrum, peaks
from domain.electrodes import suggest
from workbench.shaft_dialog import ShaftDialog, proposed


class DepthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.g = assemble()
        self.addCleanup(self.g.close)
        self.s = self.g.depth_example(self.folder)
        self.path = self.g.store.path
        self.a, self.b = self.s.lab.live()
        self.v = self.s.lab.reviews[0]

    def revise(self, s, a, contacts=None, retired=False):
        return self.g.save_shaft(
            s, a.code, a.series, "NEW", 8, contacts or a.contacts, "Q", "test", a.number, retired
        )

    def test_detection_and_mapping(self):
        g, s = self.g, self.s
        groups = g.detect(s.fusion.get(self.a.series), 7, 8, 2500)
        self.assertTrue(
            any(len(group) == 7 and all(tag == "候选" for _, tag in group) for group in groups)
        )
        rows = suggest([((0, 0, 0), 20), ((16, 0, 0), 20)], (0, 0, 0), (16, 0, 0), 3, 8)
        self.assertEqual([c[1] for c in rows], ["候选", "插值", "候选"])
        csv = self.folder / "mapping.csv"
        csv.write_text("contact,channel\nA02,A01\nA01,A02\n", encoding="utf8")
        self.assertEqual(g.import_map(s, csv, "A", 2), ("A02", "A01"))
        for body in ("A01,A01\nA02,A01", "A01,A01", "A01,A02\nA01,A03", "A01,A01\nA02,NA"):
            csv.write_text("contact,channel\n" + body, encoding="utf8")
            with self.assertRaises(Problem):
                g.import_map(s, csv, "A", 2)
        c = list(self.a.contacts)
        for bad in (
            replace(c[1], channel="B01"),
            replace(c[1], channel="A03"),
            replace(c[1], xyz=c[0].xyz),
            replace(c[1], xyz=(-9999, 0, 0)),
        ):
            with self.assertRaises(Problem):
                self.revise(s, self.a, c[:1] + [bad] + c[2:])
        self.assertIs(g.current, s)

    def test_signal_identity_direction_and_exclusion(self):
        g, s, a = self.g, self.s, self.a
        t = g.read_traces(s, a, Settings(), 5200, 5600)
        raw = s.recording.read(5200, 5600, (2, 3))
        np.testing.assert_allclose(t.values[2], raw[0] - raw[1])
        avg = g.read_traces(s, a, Settings("average"), 5200, 5600)
        np.testing.assert_allclose(avg.values.mean(axis=0), 0, atol=1e-11)
        excluded = list(a.contacts)
        excluded[1] = replace(excluded[1], excluded=True)
        s, a = self.revise(s, a, excluded)
        self.assertEqual(g.pairs(a, "bipolar")[0], (2, 3))
        self.assertNotIn((0, 2), g.pairs(a, "bipolar"))
        s, a = self.revise(s, a, excluded[::-1])
        reverse = g.read_traces(s, a, Settings(), 5200, 5600)
        np.testing.assert_allclose(reverse.values[3], -t.values[2])
        with self.assertRaises(Problem):
            g.freeze_joint(s, a, s.events[0], (3, 4), Settings(), 5200, 5600, "Q", "x", "保留")
        with self.assertRaises(Problem):
            g.read_traces(s, a, Settings("raw", 10, 5), 5200, 5600)

    def test_dependency_scoped_history(self):
        g, s, item = self.g, self.s, self.v
        original = g.replay_joint(s, item)
        s, _ = self.revise(s, self.b)
        self.assertEqual(g.joint_status(s, item), "当前")
        s, new = self.revise(s, self.a)
        self.assertIn("待复核", g.joint_status(s, item))
        with self.assertRaises(Problem):
            self.revise(s, self.a)
        s, removed = self.revise(s, new, retired=True)
        self.assertTrue(removed.retired)
        self.assertEqual([x.code for x in s.lab.live()], ["B"])
        s, updated = g.edit(s, s.events[0], 5300, 5500, "edited")
        g.close()
        s = g.open(self.path)
        state, a, reg, pts, trace = g.replay_joint(s, item)
        self.assertIn("事件", state)
        self.assertEqual(a, self.a)
        self.assertEqual(pts, original[3])
        np.testing.assert_array_equal(trace.values, original[4].values)
        dst = self.folder / "summary.json"
        doc = g.export_joint(s, item, dst)
        self.assertTrue(doc["historical"])
        self.assertEqual(doc["contacts"], [3, 4])
        self.assertEqual(json.loads(dst.read_text(encoding="utf-8"))["sampleRange"], [5335, 5510])
        with self.assertRaises(Problem):
            g.export_joint(s, item, dst)

    def test_registration_replacement_and_revocation(self):
        g, s, item = self.g, self.s, self.v
        reg = s.fusion.history[0]
        moved = g.move_matrix(reg.matrix, [0, 0, 0], (1, 0, 0, 0, 0, 0))
        prev = g.replay_joint(s, item)[3]
        s = g.record(
            s,
            "MR0",
            self.a.series,
            "ACCEPT",
            moved,
            "manual",
            reg.view,
            "Qa",
            "test",
            (True, True, True),
        )
        self.assertIn("配准", g.joint_status(s, item))
        self.assertEqual(g.replay_joint(s, item)[3], prev)
        s, it = g.freeze_joint(
            s, self.a, s.events[0], (2, 3), Settings(), 4400, 6400, "Q", "test", "保留"
        )
        np.testing.assert_allclose(
            np.subtract(g.replay_joint(s, it)[3], prev), [[1, 0, 0], [1, 0, 0]]
        )
        s = g.record(s, "MR0", self.a.series, "REVOKE", moved, "manual", reg.view, "Qa", "test")
        self.assertEqual(g.joint_status(s, it), "配准已撤销")
        with self.assertRaises(Problem):
            g.export_joint(s, it, self.folder / "revoked.html")
        self.assertFalse((self.folder / "revoked.html").exists())
        with self.assertRaises(Problem):
            g.freeze_joint(s, self.a, s.events[0], (2, 3), Settings(), 4400, 6400, "Q", "x", "保留")

    def test_report_and_missing_asset(self):
        g, s, item = self.g, self.s, self.v
        s, op = g.freeze_joint(
            s,
            self.a,
            s.events[0],
            (2, 3),
            Settings(),
            4400,
            6400,
            "PRIVATE",
            "confidential",
            "保留",
        )
        report = self.folder / "review.html"
        g.export_joint(s, op, report)
        text = report.read_text(encoding="utf8")
        self.assertIn("polyline", text)
        for x in ["PRIVATE", "confidential", str(self.folder), s.project.code]:
            self.assertNotIn(x, text)
        self.assertEqual(g.joint_status(s, item), "历史意见")
        s, pending = g.freeze_joint(
            s, self.a, s.events[0], (2, 3), Settings(), 4400, 6400, "a", "b", "待定"
        )
        with self.assertRaises(Problem):
            g.export_joint(s, pending, self.folder / "other.html")
        g.close()
        (self.path.parent / "IMG002.nii").unlink()
        s = g.open(self.path)
        self.assertEqual(g.joint_status(s, item), "CT 缺失")
        with self.assertRaises(Problem):
            g.replay_joint(s, item)

    def test_marker_corrections_do_not_rewrite_frozen_points(self):
        g, s = self.g, self.s
        a = self.a
        s = g.mark(s, a.series, a.contacts[0].xyz, "X", "A01")
        s = g.record(
            s, "MR0", a.series, "FREEZE", np.eye(4), "demo", Display(s.cursor), "QA", "review"
        )
        mark = s.fusion.markers[0]
        s = g.change_marker(s, mark, a.contacts[1].xyz, "Y", "A02", "QA", "Correction")
        with self.assertRaises(Problem):
            g.change_marker(s, mark, mark.xyz, "OLD", "", "QA", "test")
        s = g.change_marker(s, s.fusion.markers[0], None, "", "", "QA", "retired", True)
        g.close()
        s = g.open(self.path)
        self.assertFalse(s.fusion.markers)
        self.assertEqual(s.fusion.history[-1].markers, (mark,))
        self.assertEqual(len(g.marker_log(s)), 2)

    def test_ct_only_v5_then_add_signal(self):
        g = self.g
        g.close()
        p = Project("CT-STUDY", "TEST", "MAIN")
        g.create(self.folder, p)
        g.confirm(g.inspect(None), p.subject, p.exam)
        s = g.confirm_series(g.inspect_series(g.current, None, "CT"), p.subject, "CT", "S", "未知")
        contacts = [replace(c, channel="") for c in self.a.contacts]
        s, a = g.save_shaft(s, "X", "IMG002", "7", 8, contacts, "Q", "test")
        path = g.store.path
        g.close()
        s = g.open(path)
        self.assertFalse(s.recording)
        self.assertEqual(s.lab.live(), (a,))
        s = g.confirm_signal(g.inspect_signal(None), p.subject, p.exam)
        point = g.estimate(s, s.events[-1])
        g.attach_source(s, s.events[-1], point)
        g.close()
        self.assertEqual(g.open(path).lab.live(), (a,))


class SpectralTests(unittest.TestCase):
    def test_mixed_frequencies(self):
        rate = 1000
        t = np.arange(rate * 2) / rate
        y = np.sin(2 * np.pi * 25 * t) + 2 * np.sin(2 * np.pi * 50 * t)
        cleaned = condition(y[None], rate, Settings("raw", 1, 100, 50))[0]
        f, power, freq, heat, size, step = spectrum(cleaned, rate)
        self.assertEqual(f[power.argmax()], 25)
        self.assertLess(power[100], power[50] * 0.01)
        self.assertEqual(heat.shape[1], len(freq))
        self.assertTrue(np.isfinite(heat).all())
        self.assertEqual(peaks(np.ones(100), rate, 6), [])
        y[550] = 100
        self.assertEqual(peaks(y, rate, 6)[0][0], 550)


class DepthUITests(unittest.TestCase):
    @patch("workbench.shaft_dialog.actions", return_value=True)
    def test_ct_proposal_defaults(self, _actions):
        self.app = prepare_app()
        for manual in (False, True):
            self.assertEqual(proposed(None, manual, synthetic=False), (8, 5, 2300))
            self.assertEqual(proposed(None, manual, synthetic=True), (7, 8, 2500))

    def wait(self):
        until = time.monotonic() + 25
        w = self.w
        while w.busy or w.depth.task or w.signal_panel.pending:
            self.app.processEvents()
            time.sleep(0.01)
            self.assertLess(time.monotonic(), until)
        self.app.processEvents()

    @patch("workbench.window.QMessageBox.warning")
    def test_workflow(self, warn):
        self.app = prepare_app()
        with tempfile.TemporaryDirectory() as tmp:
            w = self.w = Window(assemble(), remember=False)
            w.show()
            p = w.depth
            try:
                self.wait()
                w.tabs.setCurrentWidget(p)
                with patch("workbench.depth.QFileDialog.getExistingDirectory", return_value=tmp):
                    p.demo.click()
                    self.wait()
                self.assertEqual(p.pair, (2, 3))
                self.assertTrue(p.capture.isEnabled())
                d = ShaftDialog(p, [(c, "original") for c in p.a.contacts], 8, p.a)
                d.reverse()
                self.assertEqual(d.rows()[0][0].channel, "A07")
                d.by_name()
                self.assertEqual(d.rows()[0][0].channel, "A01")
                d.close()
                p.hp.setValue(2)
                p.lp.setValue(120)
                self.wait()
                self.assertEqual(p.trace.settings.highpass, 2)
                with patch("workbench.depth.reason", return_value=("QA", "test", "保留")):
                    p.capture.click()
                    self.wait()
                self.assertEqual(p.item.number, 2)
                self.assertTrue(p.publish.isEnabled())
                self.assertFalse(p.controls.isEnabled())
                p.back.click()
                self.wait()
                p.marked(5300, 5510)
                with patch("workbench.depth.editor", return_value=(5300, 5510, "added")):
                    p.add_event.click()
                    self.wait()
                self.assertEqual(w.session.events[-1].channels, ("A03", "A04"))
                p.shaft.setCurrentIndex(1)
                p.switch_shaft()
                self.wait()
                self.assertEqual(p.a.code, "B")
                self.assertEqual(p.pair, (3, 4))
                self.assertEqual(p.event.key, "D03")
                p.chart.setCurrentIndex(2)
                p.render()
                self.assertTrue(p.plots.tf.getPlotItem().items)
                p.to3d.click()
                self.assertEqual(len(w.spatial.view.study_points), 7)
                warn.assert_not_called()
            finally:
                w.close()
