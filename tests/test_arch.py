from pathlib import Path
import tempfile
import unittest

from tools.check_arch import check


class TestArchitecture(unittest.TestCase):
    def scan(self, source, package="visualization"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / package / "example.py"
            path.parent.mkdir()
            path.write_text(source, encoding="utf8")
            return check(root)[1]

    def test_valid(self):
        self.assertEqual([], self.scan("from platform_core import Point\nfrom . import colors"))

    def test_invalid(self):
        for package, source in [
            ("visualization", "from infrastructure import store"),
            ("visualization", "import sqlite3 as db"),
            ("domain", "import computing.worker"),
            ("platform_core", "from domain import event"),
            ("domain", "from ..computing import worker"),
            ("domain", "from src import infrastructure"),
            ("unknown", "pass"),
        ]:
            with self.subTest(source=source):
                self.assertTrue(self.scan(source, package))
