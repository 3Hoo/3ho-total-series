param(
    [Parameter(Mandatory)][string]$NodeDir,
    [switch]$BuildOnly
)

$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'This recipe builds the Windows Direct3D-V3 cu128 extension.' }
$node = (Resolve-Path -LiteralPath $NodeDir).Path
$runtime = Join-Path $node '.runtime'
$python = Join-Path $runtime 'Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Install the node private runtime with setup.cmd --runtime-only first.' }
$abi = & $python -c 'import sys, torch; print(f"{sys.version_info.major}.{sys.version_info.minor} {torch.__version__}")'
if ($LASTEXITCODE -or $abi -ne '3.12 2.8.0+cu128') { throw "Expected Python 3.12 / PyTorch 2.8.0+cu128, got $abi" }
if (!$BuildOnly) {
    & $python -c 'import torch; assert torch.cuda.is_available() and torch.cuda.get_device_capability(0) == (12, 0)'
    if ($LASTEXITCODE) { throw 'The built wheel requires a CUDA GPU with compute capability 12.0.' }
}

$cuda = if ($env:CUDA_PATH) { $env:CUDA_PATH } else { Join-Path $env:ProgramFiles 'NVIDIA GPU Computing Toolkit/CUDA/v12.8' }
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
if (!(Test-Path "$cuda/bin/nvcc.exe") -or !(Test-Path $vswhere)) { throw 'CUDA Toolkit 12.8 and Visual Studio 2022 C++ build tools are required.' }
$vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs -or !(Test-Path "$vs/VC/Auxiliary/Build/vcvars64.bat")) { throw 'Visual Studio x64 native tools not found.' }
$stage = Join-Path ([IO.Path]::GetTempPath()) ('direct3d-fillhole-' + [Guid]::NewGuid())
New-Item -Path "$stage/src" -ItemType Directory -Force | Out-Null
$wheels = Join-Path $runtime 'local-wheels'
New-Item -Path $wheels -ItemType Directory -Force | Out-Null
$pin = 'd18f498943257c430258dca739fa99824a43fb5a'
$base = "https://raw.githubusercontent.com/DreamTechAI/Direct3D-V3/$pin"
$sources = [ordered]@{
    'setup.py' = 'fc62d2fbd5548db9cfae6bebefc73531e580365a'
    'src/fillhole.cpp' = '34ef583ff3e0a43cb719bbe71fcd81a51edd37dc'
    'src/fillhole_kernel.cu' = 'e8914175f0629f9fea4dbcfa5bfcf686a96c0064'
    'src/fillhole_kernel.h' = '5cffdd39252e42e470f23ab67e514f9fd290fa3e'
    'LICENSE' = 'e1faaded6e36b103b1a5c4c7fb55014089df7412'
}
try {
    foreach ($name in $sources.Keys) {
        $url = if ($name -eq 'LICENSE') { "$base/LICENSE" } else { "$base/third_party/fill_holes/$name" }
        $file = Join-Path $stage $name
        Invoke-WebRequest $url -OutFile $file -TimeoutSec 20
        $hash = & git hash-object -- $file
        if ($LASTEXITCODE -or $hash -ne $sources[$name]) { throw "Source hash mismatch: $name" }
    }
    & git -C $stage apply (Join-Path $PSScriptRoot 'references/direct3d-fillhole-windows.patch')
    if ($LASTEXITCODE) { throw 'Windows kernel patch did not apply to the pinned source.' }

    $cmd = @"
@echo off
setlocal
call "$vs\VC\Auxiliary\Build\vcvars64.bat" -vcvars_ver=14.38
if errorlevel 1 exit /b 1
set "CUDA_HOME=$cuda"
set "CUDA_PATH=%CUDA_HOME%"
set "PATH=%CUDA_HOME%\bin;$runtime\Scripts;%PATH%"
set "TORCH_CUDA_ARCH_LIST=12.0"
set "DISTUTILS_USE_SDK=1"
set "MAX_JOBS=2"
set "PIP_NO_CACHE_DIR=1"
"$python" -m pip install --only-binary=:all: --no-deps wheel==0.45.1 ninja==1.13.0
if errorlevel 1 exit /b 1
"$python" -m pip wheel --no-build-isolation --no-deps -w "$wheels" .
exit /b %errorlevel%
"@
    [IO.File]::WriteAllText((Join-Path $stage 'build.cmd'), ($cmd -replace '\r?\n', "`r`n"), [Text.Encoding]::Default)
    Push-Location $stage
    try { & cmd.exe /d /c build.cmd; if ($LASTEXITCODE) { throw 'CUDA wheel build failed.' } }
    finally { Pop-Location }
    $wheel = Get-Item -LiteralPath (Join-Path $wheels 'fillhole_cpp-0.1.1+torch2.8.cu128-cp312-cp312-win_amd64.whl')
    Get-FileHash -LiteralPath $wheel.FullName
    if (!$BuildOnly) {
        & $python -m pip install --force-reinstall --no-index --no-deps $wheel.FullName
        if ($LASTEXITCODE) { throw 'Failed to install fillhole_cpp in the private runtime.' }
        $smoke = @'
import sys, torch
from pathlib import Path
assert torch.cuda.get_device_capability(0) == (12, 0), 'The wheel targets SM 12.0'
sys.path.insert(0, str(Path(sys.argv[1]) / 'vendor' / 'Direct3D-V3'))
from direct3d.utils.fill_holes import fill_holes_torch, _group_edges
verts = torch.tensor([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]], device='cuda')
faces = torch.tensor([[0,2,1],[0,1,3],[0,3,2]], device='cuda')
filled = fill_holes_torch(verts, faces)
assert len(filled) == 4 and _group_edges(filled, len(verts))[2].eq(2).all()
print('fillhole_cpp: GPU smoke test passed (3 open edges -> 0)')
'@
        $smoke | & $python - $node
        if ($LASTEXITCODE) { throw 'fillhole_cpp GPU smoke test failed.' }
    }
} finally {
    Remove-Item -LiteralPath $stage -Recurse -Force
}
