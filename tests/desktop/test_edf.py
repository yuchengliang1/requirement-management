import sys, tempfile, unittest
from dataclasses import replace
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from domain.intervals import window
from infrastructure.edf import EdfReader, demo_edf
from platform_core.models import Problem


class SignalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.edf"
        self.data = bytearray(demo_edf())
        self.path.write_bytes(self.data)

    def test_calibration_and_order(self):
        self.data[256 + 96 * 12 : 256 + 96 * 12 + 8] = b"mV      "
        self.path.write_bytes(self.data)
        r = EdfReader().read(self.path)
        self.assertEqual(r.rate, 1000)
        raw = np.frombuffer(self.data, dtype="<i2", offset=256 * 13).reshape(30, 12, 1000)
        x = window(r, 950, 1050, (1, 0))
        self.assertFalse(x.flags.writeable)
        np.testing.assert_allclose(
            x,
            raw[:2, [1, 0]].transpose(1, 0, 2).reshape(2, -1)[:, 950:1050]
            * np.array([[0.1], [100.0]]),
            atol=1e-7,
        )
        self.assertEqual(window(r, 12500, 12600, (0,)).shape, (1, 100))

    def test_a08_invalid_file(self):
        for at, v in [
            (192, b"EDF+D"),
            (256 + 96 * 12, b"xx"),
            (256 + 216 * 12, b"500     "),
            (236, b"-1      "),
        ]:
            data = self.data.copy()
            data[at : at + len(v)] = v
            self.path.write_bytes(data)
            with self.subTest(at=at), self.assertRaises(Problem):
                EdfReader().read(self.path)
        self.path.write_bytes(self.data[:-1])
        with self.assertRaises(Problem):
            EdfReader().read(self.path)

    def test_a12_gap(self):
        r = replace(EdfReader().read(None), gaps=((1000, 1200),))
        for a, b in [(900, 1000), (1200, 1300)]:
            self.assertEqual(window(r, a, b, (0,)).size, 100)
        for a, b in [(0, 1001), (1199, 1201), (0, 30001), (5, 5), (-1, 2)]:
            with self.assertRaises(Problem):
                window(r, a, b, (0,))
