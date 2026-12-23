"""Package one clean Windows directory, then smoke-test the extracted ZIP."""
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile


ROOT = Path(__file__).resolve().parents[1]
NAME = "ImageLead"
ENTRY = ROOT / "src/bootstrap/main.py"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def verify_archive(archive, stage):
    # Only unpack the archive created in this build, never a supplied artifact.
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(stage)
    app = stage / NAME
    if not (app / "_internal/PySide6/plugins/platforms/qwindows.dll").is_file():
        raise SystemExit("Missing Qt Windows platform plugin in packaged app.")
    system = Path(os.environ["SystemRoot"])
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("QT_", "QML", "PYTHON", "CONDA", "VIRTUAL_ENV", "PYINSTALLER_"))}
    env["PATH"] = os.pathsep.join([str(system / "System32"), str(system)])
    env["QT_QPA_PLATFORM"] = "offscreen"
    subprocess.run([app / f"{NAME}.exe", "--self-test"],
                   cwd=stage, env=env, timeout=90, check=True)


def build():
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        raise SystemExit("Use python -I tools/team.py build")
    head = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain"))
    if os.getenv("GITHUB_ACTIONS") == "true" and (dirty or head != os.getenv("GITHUB_SHA")):
        raise SystemExit("CI checkout must be clean and match the event commit.")
    run = os.getenv("GITHUB_RUN_ID", "local")
    attempt = os.getenv("GITHUB_RUN_ATTEMPT", "1")
    stamp = datetime.now(timezone.utc)
    suffix = f"{run}-{attempt}" if run != "local" else stamp.strftime("local-%Y%m%d-%H%M%S")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    name = f"{NAME}-{version}-win64-{head[:12]}{'-dirty' if dirty else ''}-{suffix}"
    out = ROOT / "outputs/windows"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        work = Path(temp)
        subprocess.run([
            sys.executable, "-I", "-m", "PyInstaller", "--onedir", "--windowed",
            "--name", NAME, "--log-level", "WARN", "--noupx",
            "--specpath", work, "--workpath", work / "work", "--distpath", work / "dist",
            "--paths", ROOT / "src", "--exclude-module", "matplotlib",
            "--copy-metadata", "nibabel", "--copy-metadata", "packaging",
            "--copy-metadata", "pydicom", "--copy-metadata", "SimpleITK",
            "--copy-metadata", "PySide6-Essentials", "--copy-metadata", "shiboken6",
            "--copy-metadata", "vtk", "--copy-metadata", "pyqtgraph", "--copy-metadata", "numpy",
            ENTRY,
        ], cwd=work, check=True)
        folder = work / "dist" / NAME
        manifest = {
            "kind": "structure-preview", "version": version, "commit": head, "dirty": dirty,
            "prHead": os.getenv("PR_HEAD_SHA") or None, "run": run, "attempt": attempt,
            "timeUTC": stamp.isoformat(), "platform": platform.platform(),
            "python": platform.python_version(), "lockSHA256": sha256(ROOT / "uv.lock"),
            "packages": {d.name: d.version for d in metadata.distributions()},
        }
        (folder / "build-info.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        archive = Path(shutil.make_archive(str(work / name), "zip", folder.parent, NAME))
        verify_archive(archive, work / "unpacked")
        digest = sha256(archive)
        output = out / archive.name
        archive.rename(output)
    (out / f"{name}.zip.sha256").write_text(f"{digest}  {output.name}\n", encoding="ascii")
    print(f"Verified {output.name}\nSHA-256 {digest}")
    if os.getenv("GITHUB_ACTIONS") == "true":
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            print(f"archive={output.relative_to(ROOT).as_posix()}", file=stream)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            print("### Image Lead · Windows x64 影像工作台预览版\n", file=stream)
            print(f"- 构建提交 {head}\n- 解压自检通过\n- 文件 {output.name}\n- SHA-256 {digest}", file=stream)


if __name__ == "__main__":
    build()
