"""Single entry point for local developers and Windows CI. Requires CPython + pip."""
import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "local"
VENV = ROOT / ".venv"
PYTHON = VENV / "Scripts/python.exe"
PIN = ROOT / "tools/uv-windows.txt"


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def get_uv(check_only):
    version = PIN.read_text(encoding="ascii").split()[0].split("==")[1]
    target = LOCAL / "env-tools" / version
    locations = [target / folder / "uv.exe" for folder in ("bin", "Scripts")]
    if not any(path.is_file() for path in locations):
        if check_only:
            raise SystemExit("Run python -I tools/team.py first.")
        run(sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
            "install", "--only-binary=:all:", "--no-deps", "--no-compile", "--require-hashes",
            "--index-url", "https://pypi.org/simple", "--target", target, "-r", PIN)
    return next(path for path in locations if path.is_file())


def prepare(mode):
    if sys.platform != "win32" or platform.machine() != "AMD64" or sys.maxsize < 2**32:
        raise SystemExit("Use Windows x64 and a 64-bit bootstrap Python.")
    if VENV.resolve() != VENV or LOCAL.resolve() != LOCAL:
        raise SystemExit("Refusing to manage linked .venv or local directories.")
    if VENV.exists():
        cfg = VENV / "pyvenv.cfg"
        if not cfg.is_file() or "prompt = image-lead-workstation" not in cfg.read_text(encoding="utf-8"):
            raise SystemExit("Unrelated .venv found. Use a separate checkout.")
    # Scope settings to this process and its children. Never sync the caller's active environment.
    for key in list(os.environ):
        if key.startswith(("UV_", "QT_", "QML", "PYTHON", "CONDA_", "PYQTGRAPH_")):
            del os.environ[key]
    os.environ.pop("VIRTUAL_ENV", None)
    os.environ.update(
        UV_PROJECT_ENVIRONMENT=str(VENV), UV_CACHE_DIR=str(LOCAL / "cache"),
        UV_PYTHON_INSTALL_DIR=str(LOCAL / "interpreters"),
        UV_PYTHON_BIN_DIR=str(LOCAL / "python-bin"), UV_HTTP_TIMEOUT="120",
        PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYQTGRAPH_QT_LIB="PySide6",
    )
    python_version = (ROOT / ".python-version").read_text(encoding="ascii").strip()
    uv = get_uv(mode == "check")
    options = ["--python", python_version, "--managed-python", "--no-build",
               "--default-index", "https://pypi.org/simple", "--no-progress"]
    if mode != "check":
        run(uv, "python", "install", python_version, "--no-bin", "--no-registry", "--no-progress")
    if mode == "lock":
        run(uv, "lock", *options)
    if mode != "check":
        run(uv, "sync", "--locked", *options)
    run(uv, "sync", "--locked", "--check", "--offline", *options)
    run(PYTHON, "-I", "-c",
        "import platform,sys; sys.exit(0 if platform.python_version()==sys.argv[1] else 1)",
        python_version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", default="sync",
                        choices=["sync", "check", "lock", "build"])
    mode = parser.parse_args().mode
    prepare(mode)
    run(PYTHON, "-B", "tools/check_arch.py")
    run(PYTHON, "-B", "-m", "unittest", "discover", "-s", "tests", "-v")
    run(PYTHON, "-I", "-m", "unittest", "discover", "-s", "tests/desktop", "-v")
    run(PYTHON, "-I", "tools/desktop_probe.py", "--self-test")
    run(PYTHON, "-I", "src/bootstrap/main.py", "--self-test")
    if mode == "build":
        run(PYTHON, "-I", "tools/build_windows.py")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
