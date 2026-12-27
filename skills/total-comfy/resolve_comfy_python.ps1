param([Parameter(Mandatory)][string]$ComfyDir)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $ComfyDir).Path
$venv = Join-Path $root '.venv'
$embedded = Join-Path (Split-Path -Parent $root) 'python_embeded/python.exe'
$marker = Join-Path $root '.total-comfy-uv'
$managed = Test-Path -LiteralPath $marker
if ($managed -and [IO.File]::ReadAllText($marker) -cne 'ready') {
    throw "Incomplete uv installation: $root. Inspect the setup failure before running ComfyUI."
}
if (!$managed -and (Test-Path -LiteralPath $embedded -PathType Leaf)) {
    return $embedded
}
$relative = if ($IsWindows) { 'Scripts/python.exe' } else { 'bin/python' }
$python = Join-Path $venv $relative
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "No ComfyUI interpreter at $python. Check the runtime or pass an explicit Python path."
}
$python
