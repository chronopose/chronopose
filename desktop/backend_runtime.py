"""Inference adapters. Accelerated engines are isolated in a separate process."""

import importlib.util
import json
import os
import queue
import struct
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np

APP = Path(__file__).resolve().parent
SHAPE = (1, 3, 640, 640)
ACCELERATED = ("CUDA", "PyTorch", "TensorRT")
BACKENDS = ("Авто", "DirectML", *ACCELERATED, "CPU")


def onnx_engine(model, name):
    import onnxruntime as ort

    providers = {
        "DirectML": ["DmlExecutionProvider", "CPUExecutionProvider"],
        "CPU": ["CPUExecutionProvider"],
        "CUDA": ["CUDAExecutionProvider", "CPUExecutionProvider"],
        "TensorRT": ["TensorrtExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider"],
    }[name]
    if providers[0] not in ort.get_available_providers():
        raise RuntimeError(f"{providers[0]} недоступен в установленном ONNX Runtime.")
    if name in ("CUDA", "TensorRT") and hasattr(ort, "preload_dlls"):
        ort.preload_dlls()
    opts = ort.SessionOptions()
    opts.enable_mem_pattern = False
    opts.intra_op_num_threads = 4
    requested = providers[0]
    if name == "TensorRT":
        cache = Path(os.environ.get("LOCALAPPDATA", str(APP.parent))) / "ChronoPose" / "TensorRT"
        try:
            cache.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        else:
            providers = [
                (requested, {"trt_engine_cache_enable": True, "trt_engine_cache_path": str(cache)}),
                *providers[1:],
            ]
    session = ort.InferenceSession(str(model), opts, providers=providers)
    if session.get_providers()[0] != requested:
        raise RuntimeError(f"{name} не загрузился. Проверьте CUDA/cuDNN/TensorRT DLL.")
    session.disable_fallback()
    input_name = session.get_inputs()[0].name

    def infer(blob):
        return session.run(None, {input_name: blob})[0][0]

    infer(np.zeros(SHAPE, np.float32))
    return infer


def torch_engine(model):
    import torch
    from ultralytics import YOLO

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA недоступна в установленном PyTorch.")
    net = YOLO(str(model))

    def infer(blob):
        image = torch.from_numpy(blob)
        with torch.inference_mode():
            result = net.predict(image, device=0, imgsz=640, conf=0.38, verbose=False)[0]
        boxes = result.boxes.data.detach().cpu().numpy()
        points = result.keypoints.data.detach().cpu().numpy().reshape(-1, 51)
        return np.concatenate((boxes[:, :6], points), axis=1)

    infer(np.zeros(SHAPE, np.float32))
    return infer


def send(pipe, kind, payload):
    pipe.write(kind + struct.pack("<I", len(payload)) + payload)
    pipe.flush()


def receive(pipe):
    head = pipe.read(5)
    if len(head) != 5:
        raise RuntimeError("Процесс GPU завершён. Проверьте окружение и драйверы.")
    kind, size = head[:1], struct.unpack("<I", head[1:])[0]
    data = pipe.read(size)
    if len(data) != size:
        raise RuntimeError("Неполный ответ процесса GPU.")
    return kind, data


def worker(name, onnx, checkpoint):
    # The protocol uses stdout, while third-party libraries may print progress.
    pipe = sys.stdout.buffer
    sys.stdout = sys.stderr
    try:
        if name == "PyTorch":
            infer = torch_engine(checkpoint)
        else:
            # PyTorch's CUDA and cuDNN DLLs can be shared by ONNX Runtime GPU.
            if name == "TensorRT":
                dll_paths = [
                    Path(path) for path in os.environ.get("CHRONOPOSE_TENSORRT_DIRS", "").split(os.pathsep) if path
                ]
                for module in ("tensorrt_libs", "tensorrt_cu12_libs"):
                    spec = importlib.util.find_spec(module)
                    if spec and spec.submodule_search_locations:
                        dll_paths.extend(Path(path) for path in spec.submodule_search_locations)
                _dll_handles = [os.add_dll_directory(str(path)) for path in dll_paths]
                os.environ["PATH"] = os.pathsep.join([*map(str, dll_paths), os.environ.get("PATH", "")])
                try:
                    import tensorrt  # noqa: F401
                except ImportError:
                    pass
            infer = onnx_engine(onnx, name)
        send(pipe, b"J", b'{"ok":true}')
        while True:
            size = int(np.prod(SHAPE))
            raw = sys.stdin.buffer.read(size)
            if not raw:
                return
            if len(raw) != size:
                raise RuntimeError("Incomplete input frame")
            rows = np.ascontiguousarray(
                infer(np.frombuffer(raw, np.uint8).reshape(SHAPE).astype(np.float32) / 255.0), dtype=np.float32
            )
            if rows.ndim != 2 or rows.shape[1] != 57:
                raise RuntimeError(f"Unexpected pose output shape: {rows.shape}")
            send(pipe, b"A", rows.tobytes())
    except Exception as exc:
        send(pipe, b"J", json.dumps({"ok": False, "error": str(exc)}).encode("utf-8"))


class Backend:
    def __init__(self, name="Авто", python_path=None, stop=None, trt_dir=None):
        self.process = None
        self.name = name
        onnx = APP / "yolo26l-pose.onnx"
        if name not in ACCELERATED:
            if name == "Авто":
                try:
                    self.infer = onnx_engine(onnx, "DirectML")
                    self.name = "DirectML"
                except Exception:
                    self.infer = onnx_engine(onnx, "CPU")
                    self.name = "CPU"
            else:
                self.infer = onnx_engine(onnx, name)
            return

        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        default = APP.parent / "backends" / "gpu" / "Scripts" / "python.exe"
        if python_path:
            executable = Path(python_path)
        elif default.exists():
            executable = default
        else:
            # Allow the project developer to reuse its existing CUDA environment.
            repo = next((p for p in APP.parents if (p / "data/venv-cuda/Lib/site-packages").exists()), None)
            if repo is None:
                raise RuntimeError("Установите GPU-окружение (Install-GPU-Backends.ps1) или выберите его Python.")
            executable = Path(sys.executable).with_name("python.exe")
            sites = [
                repo / "data/desktop-build/v03-ort-gpu",
                repo / "data/desktop-build/v03-trt",
                repo / "data/venv-cuda/Lib/site-packages",
            ]
            env["PYTHONPATH"] = os.pathsep.join(map(str, sites))
            env["YOLO_CONFIG_DIR"] = str(repo / "data/yolo-config")
        if not executable.is_file():
            raise RuntimeError("Указанный Python не найден.")
        if name == "TensorRT":
            config = APP.parent / "backends" / "tensorrt-path.txt"
            configured = config.read_text(encoding="utf-8-sig").strip() if config.is_file() else ""
            directory = trt_dir or configured or env.get("CHRONOPOSE_TENSORRT_DIR")
            if directory:
                root = Path(directory)
                dll_dirs = [p for p in (root, root / "bin", root / "lib") if p.is_dir()]
                env["CHRONOPOSE_TENSORRT_DIRS"] = os.pathsep.join(map(str, dll_dirs))
                env["PATH"] = os.pathsep.join([*map(str, dll_dirs), env.get("PATH", "")])
        checkpoint = APP / "yolo26l-pose.pt"
        if name == "PyTorch" and not checkpoint.exists():
            raise RuntimeError("Не найден файл yolo26l-pose.pt.")
        self.process = subprocess.Popen(
            [str(executable), "-u", str(APP / "backend_runtime.py"), "--worker", name, str(onnx), str(checkpoint)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            ready = queue.Queue(1)
            stdout = self.process.stdout

            def await_start():
                try:
                    ready.put(receive(stdout))
                except Exception as exc:
                    ready.put(exc)

            reader = threading.Thread(target=await_start, daemon=True)
            reader.start()
            while True:
                try:
                    packet = ready.get(timeout=0.1)
                    break
                except queue.Empty:
                    if stop is not None and stop.is_set():
                        raise RuntimeError("Запуск GPU отменён.") from None
            if isinstance(packet, Exception):
                raise packet
            kind, data = packet
            response = json.loads(data)
            if kind != b"J" or not response.get("ok"):
                raise RuntimeError(response.get("error", "Не удалось запустить GPU."))
        except Exception:
            self.close()
            raise

    def run(self, blob):
        if self.process is None:
            return self.infer(blob)
        self.process.stdin.write(np.rint(blob * 255).astype(np.uint8).tobytes())
        self.process.stdin.flush()
        kind, data = receive(self.process.stdout)
        if kind == b"J":
            raise RuntimeError(json.loads(data).get("error", "Ошибка инференса."))
        return np.frombuffer(data, np.float32).reshape(-1, 57)

    def close(self):
        if self.process is not None:
            process, self.process = self.process, None
            try:
                process.stdin.close()
                process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait()
            finally:
                process.stdout.close()


if __name__ == "__main__" and len(sys.argv) == 5 and sys.argv[1] == "--worker":
    worker(sys.argv[2], sys.argv[3], sys.argv[4])
