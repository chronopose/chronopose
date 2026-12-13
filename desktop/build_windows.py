"""Build the current desktop sources against a digest-pinned Windows runtime."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parent
BASE_SHA = "c7ef91b0bbad7b4f361c2a42705cf0a231916471e5fe5bf183557cef7547caae"
ASSETS = ("yolo26l-pose.onnx", "yolo26l-pose.pt", "YOLO-LICENSE.txt")
SOURCES = (
    "action_head",
    "four_pose",
    "backend_runtime",
    "pose_overlay",
    "screen_recorder",
    "telegram_notifier",
    "telegram_ui",
    "video_session",
)


def build(base, output, version):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,127}", version):
        raise ValueError("Invalid version")
    with base.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != BASE_SHA:
            raise ValueError("Unexpected base runtime digest")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.resolve()) as work:
        dest = Path(work) / "ChronoPose"
        app = dest / "app"
        app.mkdir(parents=True)
        with zipfile.ZipFile(base) as archive:
            for name in archive.namelist():
                if name.startswith("ChronoPose/runtime/"):
                    archive.extract(name, work)
            for name in ASSETS:
                archive.extract("ChronoPose/app/" + name, work)
        for module in SOURCES:
            shutil.copy2(SOURCE / (module + ".py"), app)
        for name in ("report.json", "four_actions.npz"):
            shutil.copy2(ROOT / "artifacts/four-actions" / name, app)
        shutil.copy2(ROOT / "LICENSE", dest)
        shutil.copy2(SOURCE / "Install-GPU-Backends.ps1", dest)
        readme = (SOURCE / "README.md").read_text("utf8").replace("# ChronoPose v0.3.1", "# ChronoPose " + version)
        (dest / "README.md").write_text(readme, encoding="utf8")
        shutil.copy2(SOURCE / "Launcher.cs", app)
        csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run(
            [
                str(csc),
                "/nologo",
                "/target:winexe",
                "/platform:x64",
                "/codepage:65001",
                "/reference:System.Windows.Forms.dll",
                "/out:" + str(dest / "ChronoPose.exe"),
                str(app / "Launcher.cs"),
            ],
            check=True,
        )
        subprocess.run([str(dest / "runtime/python.exe"), "-I", "-B", "-c", SMOKE], cwd=app, timeout=120, check=True)
        return shutil.make_archive(str(output / f"ChronoPose-{version}-Windows-x64"), "zip", work, dest.name)


SMOKE = """
import sys, os
sys.path.insert(0, os.getcwd())
import screen_recorder, yt_dlp, onnxruntime
from backend_runtime import onnx_engine
from action_head import ActionHead
assert 'DmlExecutionProvider' in onnxruntime.get_available_providers()
ActionHead()
onnx_engine('yolo26l-pose.onnx', 'CPU')
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "data/windows")
    args = parser.parse_args()
    print(build(args.base, args.output, args.version))
