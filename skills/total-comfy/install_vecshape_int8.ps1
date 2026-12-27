param([Parameter(Mandatory)][string]$ComfyDir)

$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'This recipe stages weights with NTFS hard links on Windows.' }
$comfy = (Resolve-Path -LiteralPath $ComfyDir).Path
$models = Join-Path $comfy 'models'
$source = Join-Path $models 'VecShape_original'
$target = Join-Path $models 'VecShape_int8'
if (Test-Path -LiteralPath $target) { throw "Refusing to replace $target" }
$node = Join-Path $comfy 'custom_nodes/ComfyUI-VecShape'
$python = & (Join-Path $PSScriptRoot 'resolve_comfy_python.ps1') -ComfyDir $comfy
$tool = Join-Path $node 'tools/quantize_vecshape.py'
if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath $tool)) { throw 'Install ComfyUI and the pinned VecShape node pack first.' }
$commit = & git -C $node rev-parse HEAD
if ($LASTEXITCODE -or $commit -ne '3afe2c5b9dfb72bb77a5b35ee727d23457c8b9a8') { throw "Unexpected VecShape node revision: $commit" }
& git -C $node diff --quiet HEAD -- tools/quantize_vecshape.py
if ($LASTEXITCODE) { throw 'The installed quantizer differs from the pinned source.' }
$expected = [ordered]@{
    'dit/model.safetensors' = '771b2267d7612ab94a4ef5add30ba6108c649334312f2f563e5735a000bcc7f6'
    'vae_decoder/model.safetensors' = '4d80fd3c9aeaa65641b2de51aaea55e986a85ed584a43d9f03527cb649df17dd'
}
foreach ($file in $expected.Keys) {
    if ((Get-FileHash -LiteralPath (Join-Path $source $file) -Algorithm SHA256).Hash -ne $expected[$file]) { throw "Unexpected source checkpoint hash: $file" }
}
$drive = Get-Item -LiteralPath $models | Select-Object -ExpandProperty PSDrive
if ($drive.Free -lt 6GB) { throw 'Allow at least 6 GiB of free disk space for the new INT8 copy.' }
$stage = Join-Path (Split-Path $comfy) ('.vecshape-int8-' + [Guid]::NewGuid())
$inputDir = Join-Path $stage 'original'
$part = Join-Path $stage 'compiled'
New-Item -ItemType Directory -Path "$inputDir/dit","$inputDir/vea" -Force | Out-Null
try {
    foreach ($name in 'config.json','model_index.json') { Copy-Item -LiteralPath "$source/$name" -Destination $inputDir }
    $rev = '91ce3b055dd3564e5db9f519e5a63195ce640050'
    Invoke-WebRequest "https://huggingface.co/wushuang98/VecShape/resolve/$rev/LICENSE" -OutFile "$inputDir/LICENSE" -TimeoutSec 20
    foreach ($pair in @(@('dit','dit'), @('vae_decoder','vea'))) {
        $from, $to = $pair
        Copy-Item -LiteralPath "$source/$from/config.json" -Destination "$inputDir/$to/config.json"
        New-Item -ItemType HardLink -Path "$inputDir/$to/model.safetensors" -Target "$source/$from/model.safetensors" | Out-Null
    }
    & $python -I $tool $inputDir $part
    if ($LASTEXITCODE) { throw 'VecShape quantization failed; the original weights have not been modified.' }
    $check = @'
import json, sys
from pathlib import Path
from safetensors import safe_open
root = Path(sys.argv[1])
with safe_open(root / 'dit/model.safetensors', framework='pt') as f:
    k = 'layers.0.self_attn.query.weight'
    assert f.get_slice(k).get_dtype() == 'I8' and k + '.scale' in f.keys()
with safe_open(root / 'vea/model.safetensors', framework='pt') as f:
    types = {f.get_slice(k).get_dtype() for k in f.keys()}
    assert types == {'F16', 'F32'}, types
assert json.loads((root / 'quantization.json').read_text())['vae'] == 'fp16'
'@
    $check | & $python -I - $part
    if ($LASTEXITCODE) { throw 'The generated weights do not match the INT8 DiT / FP16 decoder contract.' }
    if (Test-Path -LiteralPath $target) { throw "Refusing to replace $target" }
    [IO.Directory]::Move($part, $target)
    Write-Output "Installed $target with the original weights preserved."
} finally {
    Remove-Item -LiteralPath $stage -Recurse -Force
}
