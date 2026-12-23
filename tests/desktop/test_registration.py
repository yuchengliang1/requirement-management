"""AF01–AF16 synthetic fixtures only."""

from dataclasses import replace
from pathlib import Path
import sys, tempfile, unittest, threading
import numpy as np
import nibabel as nib
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, CTImageStorage, generate_uid

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from bootstrap.main import assemble
from platform_core.models import Problem, Project
from platform_core.fusion import Display
from domain.registration import adjust, matrix, check_overlap, map_point
from visualization.overlay import compose
from visualization.planes import Slices, PLANES


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.g = assemble()
        self.addCleanup(self.g.close)

    def create(self):
        return self.g.create(self.root, Project("CASE", "SUB", "MR1"))

    def series(self, s, kind, exam, i):
        path = self.root / (exam + ".nii")
        x = np.zeros((32, 28, 24), np.float32)
        x[7, 9, 4] = i
        a = np.array([[0, -2, 0, 30], [3, 0, 0, -10], [0, 0, -4, 50], [0, 0, 0, 1.0]])
        image = nib.Nifti1Image(x, a)
        image.header.set_xyzt_units("mm")
        nib.save(image, path)
        ticket = self.g.inspect_series(s, path, kind)
        return self.g.confirm_series(ticket, "SUB", exam, kind, "未知")

    def test_ct_first_and_versions(self):
        g = self.g
        s = self.series(self.create(), "CT", "CT1", 5)
        self.assertFalse(s.volume)
        x = s.fusion.series[0]
        s = g.mark(s, x.key, (12, 11, 34), "named")
        s = self.series(s, "MRI", "MR1", 8)
        s = self.series(s, "CT", "CT2", 12)
        self.assertEqual(s.volume.geometry.index((12, 11, 34)), (7, 9, 4))
        v = Display((7, 9, 4))

        def commit(s, act, t, checks=(True, True, True)):
            return g.record(s, "MR0", x.key, act, t, "test", v, "tester", "private", checks)

        t = np.eye(4)
        with self.assertRaises(Problem):
            commit(s, "ACCEPT", t, ())
        s = commit(s, "ACCEPT", t)
        s = commit(s, "FREEZE", t)
        snap = s.fusion.history[-1]
        delta = adjust(t, np.zeros(3), [2, 0, 0, 0, 0, 0])
        s = commit(s, "REJECT", delta)
        self.assertEqual(s.fusion.active("MR0", x.key).number, 1)
        s = commit(s, "ACCEPT", delta)
        self.assertIsNone(s.fusion.active("MR0", s.fusion.series[2].key))
        with self.assertRaises(Problem):
            commit(s, "ACCEPT", adjust(t, np.zeros(3), [999, 0, 0, 0, 0, 0]))
        path = g.store.path
        g.close()
        s = g.open(path)
        self.assertEqual(s.fusion.history[1], snap)
        out = g.export_fusion(s, snap, self.root / "out.json")
        self.assertTrue(out["historical"])
        self.assertNotIn("private", str(out))
        self.assertNotIn("SUB", str(out))
        s = commit(s, "FREEZE", delta)
        second = s.fusion.history[-1]
        s = commit(s, "REVOKE", delta)
        self.assertIsNone(s.fusion.active("MR0", x.key))
        with self.assertRaises(Problem):
            g.export_fusion(s, second, self.root / "revoked.json")
        (path.parent / "IMG001.nii").unlink()
        with self.assertRaises(Problem):
            g.export_fusion(s, snap, self.root / "missing.json")
        g.close()
        self.assertIsNone(g.open(path).fusion.get(x.key).volume)

    def test_known_geometry_and_blend(self):
        t = adjust(np.eye(4), np.zeros(3), [10, -5, 2, 0, 0, 0])
        self.assertTrue(np.allclose(map_point(t, (1, 2, 3)), (11, -3, 5)))
        with self.assertRaises(Problem):
            matrix(np.diag([-1, 1, 1, 1]))
        s = self.series(self.create(), "MRI", "MR1", 10)
        sl = Slices(s.volume)
        tr = adjust(np.eye(4), np.zeros(3), [2, 0, 0, 0, 0, 0])
        inv = s.volume.geometry.inverse @ np.linalg.inv(tr)
        p = (7, 8, 4)
        a = sl.read(PLANES[0], p, sl.image, inv)
        u, v = sl.position(PLANES[0], p)
        self.assertAlmostEqual(a[round(v), round(u)], 10)
        self.assertTrue((a < -3e38).any())
        img = np.full(a.shape, 36, np.uint8)
        settings = Display(p, alpha=0, moving_levels=(10, 5))
        self.assertTrue((compose(img, a, settings) == 36).all())
        rgb = compose(img, a, replace(settings, alpha=100))
        self.assertTrue((rgb[a < -3e38] == 36).all())
        self.assertEqual(rgb[round(v), round(u), 0], 255)

    def test_automatic_and_cancel(self):
        s = self.g.demo()
        a, b = [x.volume for x in s.fusion.series]
        stop = threading.Event()
        stop.set()
        with self.assertRaises(Problem):
            self.g.register(a, b, np.eye(4), stop, lambda _: None)
        stop.clear()
        result = self.g.register(a, b, np.eye(4), stop, lambda _: None)
        for p in [(20, 40, 50), (84, 105, 80), (130, 130, 115)]:
            self.assertLess(
                np.linalg.norm(map_point(result, b.geometry.world(p)) - a.geometry.world(p)), 1.0
            )

    def test_point_fit_and_independent_check(self):
        t = adjust(np.eye(4), np.array([5.0, 6.0, 1.0]), [10, -5, 2, 12, -11, 33])
        pairs = [
            ("fit", p, tuple(map_point(t, p)))
            for p in ((1, 5, 2), (6, 12, 1), (1, -3, -2), (3, 1, 1))
        ]
        pairs.append(("check", (0, 0, 0), tuple(t[:3, 3] + [3, 4, 0])))
        self.assertTrue(np.allclose(self.g.fit_points(pairs), t))
        self.assertTrue(np.allclose(self.g.residuals(t, pairs), [5.0], atol=1e-10, rtol=0))
        with self.assertRaises(Problem):
            self.g.fit_points(pairs[:2])
        with self.assertRaises(Problem):
            self.g.fit_points([pairs[0]] * 3)

    def test_candidate_centers_in_native_space(self):
        s = self.g.demo()
        ct = s.fusion.series[-1].volume
        pts = self.g.candidates(ct, 2500)
        self.assertGreater(len(pts), 4)
        self.assertTrue(all(ct.geometry.index(pos) is not None for pos, n in pts))
        self.assertFalse(self.g.candidates(ct, 4000))

    def files(self, indices):
        folder = self.root / generate_uid()[-8:]
        folder.mkdir()
        group, study = generate_uid(), generate_uid()
        for i, k in enumerate(indices):
            fm = FileMetaDataset()
            fm.TransferSyntaxUID = ExplicitVRLittleEndian
            fm.MediaStorageSOPClassUID = CTImageStorage
            fm.MediaStorageSOPInstanceUID = generate_uid()
            f = folder / f"{i}.dcm"
            d = FileDataset(str(f), {}, file_meta=fm, preamble=b"\0" * 128)
            d.SOPClassUID = CTImageStorage
            d.SOPInstanceUID = fm.MediaStorageSOPInstanceUID
            d.SeriesInstanceUID = group
            d.StudyInstanceUID = study
            d.PatientID = "SUB"
            d.Modality = "CT"
            d.PixelSpacing = [1.0, 2.0]
            d.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
            d.ImagePositionPatient = [3, 4, 5 + k * 2]
            d.Rows = d.Columns = 8
            d.BitsAllocated = d.BitsStored = 16
            d.HighBit = 15
            d.PixelRepresentation = 0
            d.SamplesPerPixel = 1
            d.PhotometricInterpretation = "MONOCHROME2"
            d.RescaleSlope = 2
            d.RescaleIntercept = -100
            d.PixelData = np.full((8, 8), k, dtype="<u2").tobytes()
            d.save_as(f, enforce_file_format=True)
        return self.g.scan_series(folder)[0]

    def test_dicom(self):
        g = self.g
        s = self.create()
        for indices in ([1, 1, 2], [1, 2, 4]):
            with self.assertRaises(Problem):
                g.inspect_series(s, self.files(indices), "CT")
        scan = self.files([2, 0, 1])
        with self.assertRaises(Problem):
            g.inspect_series(s, replace(scan, subject="OTHER"), "CT")
        t = g.inspect_series(s, scan, "CT")
        self.assertEqual(t.unit, "")
        self.assertTrue(np.allclose(t.volume.geometry.world((3, 2, 1)), (-9, -6, 7)))
        self.assertEqual(t.volume.pixels[0, 0].tolist(), [-100, -98, -96])
        with self.assertRaises(Problem):
            g.confirm_series(t, "WRONG", "CT1", "scan", "未知")
        s = g.confirm_series(g.inspect_series(s, scan, "CT"), "SUB", "CT1", "scan", "未知")
        p = g.store.path
        g.close()
        self.assertEqual(g.open(p).fusion.series[0].volume.pixels[0, 0].tolist(), [-100, -98, -96])
