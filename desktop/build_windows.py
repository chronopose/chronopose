"""Build with the project's Windows .venv (OpenCV, NumPy and Pillow)."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parent
MODEL = ROOT / "data/models/yolo26l-pose.onnx"


def build(out):
    dest = out / "ChronoPose"
    dest.mkdir(parents=True)
    rt = dest / "runtime"
    app = dest / "app"
    rt.mkdir()
    app.mkdir()
    base = Path(sys.base_prefix)
    for pattern in ("python*.exe", "*.dll", "LICENSE.txt"):
        for item in base.glob(pattern):
            shutil.copy2(item, rt)
    skip = shutil.ignore_patterns("__pycache__", "test", "tests", "idlelib", "ensurepip", "site-packages")
    for name in ("Lib", "DLLs", "tcl"):
        shutil.copytree(base / name, rt / name, ignore=skip)
    site = Path(sys.prefix) / "Lib/site-packages"
    for pattern in (
        "numpy", "numpy.libs", "PIL", "cv2", "numpy-*.dist-info",
        "opencv_python_headless-*.dist-info", "pillow-*.dist-info",
    ):
        for item in site.glob(pattern):
            shutil.copytree(item, rt / "Lib/site-packages" / item.name, ignore=skip)
    dml = ROOT / "data/venv-dml/Lib/site-packages"
    for pattern in ("onnxruntime", "onnxruntime_directml-*.dist-info", "packaging", "flatbuffers"):
        for item in dml.glob(pattern):
            shutil.copytree(item, rt / "Lib/site-packages" / item.name, ignore=skip)
    for name in ("four_actions.npz", "report.json"):
        shutil.copy2(ROOT / "artifacts/four-actions" / name, app)
    for name in ("four_pose.py", "action_head.py"):
        shutil.copy2(SOURCE / name, app)
    shutil.copy2(MODEL, app)
    shutil.copy2(SOURCE / "pose_overlay.py", app)
    shutil.copy2(dml / "ultralytics-8.4.220.dist-info/licenses/LICENSE", app / "YOLO-LICENSE.txt")
    shutil.copy2(SOURCE / "screen_recorder.py", app)
    shutil.copy2(SOURCE / "Launcher.cs", app)
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/codepage:65001",
                    "/reference:System.Windows.Forms.dll", "/out:" + str(dest / "ChronoPose.exe"),
                    str(SOURCE / "Launcher.cs")], check=True)
    return dest


if __name__ == "__main__":
    folder = Path(tempfile.mkdtemp(prefix="chronopose_build_"))
    dest = build(folder)
    print(dest, flush=True)
    shutil.make_archive(str(folder / "ChronoPose-v0.2-Windows-x64"), "zip", folder, dest.name)
