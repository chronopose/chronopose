param([switch]$TensorRT)
$ErrorActionPreference = 'Stop'
$gpu = Join-Path $PSScriptRoot 'backends/gpu'
$python = Join-Path $gpu 'Scripts/python.exe'

function Invoke-Python {
    & $python @args
    if ($LASTEXITCODE -ne 0) { throw "Python command failed: $LASTEXITCODE" }
}

if (-not (Test-Path $python)) {
    & py -3.12 -m venv $gpu
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.12 x64 and retry.' }
}
Invoke-Python -m pip install --upgrade pip
Invoke-Python -m pip install torch==2.11.0 torchvision==0.26.0 --index-url https://download.pytorch.org/whl/cu128
Invoke-Python -m pip install ultralytics==8.4.226 onnxruntime-gpu==1.22.0
if ($TensorRT) {
    Invoke-Python -m pip install --no-deps --only-binary=:all: --index-url https://pypi.nvidia.com tensorrt-cu12-libs==10.9.0.34
}
Invoke-Python -c "import torch, onnxruntime as ort; print('CUDA:', torch.cuda.is_available()); print('Providers:', ort.get_available_providers())"
Write-Host 'GPU environment ready. Open ChronoPose.exe and choose CUDA, PyTorch or TensorRT.'
