"""Run checks against a disposable copy of the Git index."""
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    with tempfile.TemporaryDirectory() as temp:
        prefix = Path(temp).resolve().as_posix() + "/"
        subprocess.run(["git", "checkout-index", "--all", "--prefix=" + prefix], check=True)
        for command in (["tools/check_arch.py"], ["-m", "unittest", "discover", "-s", "tests", "-v"]):
            result = subprocess.run([sys.executable, "-B", *command], cwd=temp)
            if result.returncode:
                return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
