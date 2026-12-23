import json, sys, tempfile, unittest
from pathlib import Path
from dataclasses import replace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import numpy as np
from bootstrap.main import assemble
from platform_core.models import Problem, Project, Session, Geometry, Volume
from domain.events import parse_bundle, select
from infrastructure.edf import demo_edf


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.g = assemble()
        self.addCleanup(self.g.close)

    def test_01_03_04_13(self):
        doc = json.loads(
            (Path(__file__).resolve().parents[2] / "docs/design/examples/m1.json").read_text(
                encoding="utf8"
            )
        )
        a = np.array(doc["volume"]["affine"])
        geo = Geometry((64, 48, 40), a, np.linalg.inv(a))
        v = Volume(geo, np.empty(0), (0, 1), "dummy")
        r = replace(self.g.signals.read(None), channels=("CH1",))
        session = Session(Project("SYNTH-A", "SYNTH-SUBJECT", "EXAM-A"), v, None, r)
        doc["recording"]["sha256"] = r.digest
        doc["volume"]["sha256"] = v.digest
        e1, e2, e3 = parse_bundle(doc, session)
        self.assertEqual(select(e1, v).index, (25, 20, 15))
        self.assertEqual(select(e2, v).state, "none")
        self.assertEqual(e2.groups[0].result, "P04@1")
        self.assertEqual(select(e3, v).state, "choose")
        self.assertEqual(select(e3, v, "L03@1").point.xyz, (4, 6, -3))
        with self.assertRaises(Problem):
            select(e3, v, "L04@1")
        doc["results"][0]["frameId"] = "DEVICE-1"
        self.assertEqual(select(parse_bundle(doc, session)[0], v).state, "blocked")
        doc["results"][0]["frameId"] = "UNKNOWN"
        with self.assertRaises(Problem):
            parse_bundle(doc, session)
        doc["results"][0]["frameId"] = "RAS-A"
        doc["links"][0]["targetRev"] = "E04@1"
        with self.assertRaises(Problem):
            parse_bundle(doc, session)

    def test_05_06_14_15(self):
        s = self.g.example(self.folder)
        path = self.g.store.path
        e = s.events[0]
        args = (s, e, e.direct[0].link, "ACCEPT", "CONSISTENT", "private free text", 0, "cmd-1")
        s1, snap = self.g.review(*args)
        self.assertEqual(self.g.review(*args)[1], snap)
        with self.assertRaises(Problem):
            self.g.review(*args[:-1], "cmd-2")
        with self.assertRaises(Problem):
            self.g.review(*args[:5], "other", 0, "cmd-1")
        s2, edited = self.g.edit(s1, e, 12000, 12100, "new")
        self.assertEqual(edited.rev, "E01@2")
        self.assertFalse(edited.direct or edited.groups)
        self.g.close()
        reopened = self.g.open(path)
        self.assertEqual(reopened.snapshots, (snap,))
        self.assertEqual(reopened.events, s2.events)
        dest = self.folder / "summary.json"
        self.g.export(reopened, snap, dest)
        data = dest.read_text(encoding="utf8")
        doc = json.loads(data)
        self.assertTrue(doc["historical"])
        self.assertEqual(doc["sampleRange"], [12500, 12600])
        self.assertEqual(doc["xyz"], [10, -20, 15])
        for secret in ("private", "SYNTH", "EXAM-A", str(self.folder)):
            self.assertNotIn(secret, data)
        with self.assertRaises(Problem):
            self.g.export(reopened, snap, dest)
        (path.parent / "signal.edf").unlink()
        with self.assertRaises(Problem):
            self.g.export(reopened, snap, self.folder / "other.json")

    def test_edf_only_and_template(self):
        g = self.g
        g.create(self.folder, Project("PROJ", "SUB", "EXAM"))
        path = g.store.path
        source = self.folder / "external.edf"
        source.write_bytes(demo_edf())
        t = g.inspect_signal(source)
        with self.assertRaises(Problem):
            g.confirm_signal(t, "SUB", "WRONG")
        t = g.inspect_signal(source)
        data = bytearray(source.read_bytes())
        data[-1] ^= 1
        source.write_bytes(data)
        with self.assertRaises(Problem):
            g.confirm_signal(t, "SUB", "EXAM")
        self.assertFalse((path.parent / "signal.edf").exists())
        s = g.confirm_signal(g.inspect_signal(source), "SUB", "EXAM")
        source.unlink()
        template = self.folder / "input.json"
        g.write_template(s, template)
        doc = json.loads(template.read_text(encoding="utf8"))
        doc["events"] = [
            dict(
                rev="Ext@1",
                start=0,
                end=10,
                label="test",
                recordingRev="R@1",
                segmentId="S1",
                channelIds=[],
                origin="external",
            )
        ]
        template.write_text(json.dumps(doc), encoding="utf8")
        s, e = g.import_events(s, template)
        s, snap = g.review(s, e, "", "PENDING", "OTHER", "local", 0, "c")
        with self.assertRaises(Problem):
            g.export(s, snap, self.folder / "draft.json")
        g.close()
        reopened = g.open(path)
        self.assertEqual(reopened.snapshots, (snap,))
        self.assertEqual(reopened.recording.read(0, 10, (0,)).shape, (1, 10))
