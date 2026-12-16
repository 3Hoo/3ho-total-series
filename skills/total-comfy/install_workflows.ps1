<#
.SYNOPSIS
Copy the bundled workflows into <ComfyUI>/user/default/workflows with model paths spelled for this OS. pwsh 7 (Linux helper: linux/install_workflows.sh).

.DESCRIPTION
The bundled JSON is saved on Windows ('qwen\x.safetensors'). The UI compares combo values with the server's own
file list ('qwen/x.safetensors' on Linux), so the originals show missing models there. Only strings that end in a
model file extension are rewritten; the source files are never touched. Rerun after the workflows change.

.EXAMPLE
pwsh install_workflows.ps1 -ComfyUI $ROOT/ComfyUI
#>
param(
    [string]$ComfyUI = ".",
    [string]$Separator = $(if ($IsWindows) { '\' } else { '/' })  # override only to test the other OS
)

$out = Join-Path (Resolve-Path $ComfyUI).Path "user/default/workflows"
New-Item -ItemType Directory -Path $out -Force | Out-Null

# A JSON string ending in a model extension; \\ inside it is one escaped backslash.
$modelString = [regex]::new('"(?:[^"\\\r\n]|\\.)*\.(?:safetensors|ckpt|pt|pth|gguf|bin|onnx|sft)"', 'IgnoreCase')
$convert = {
    param($m)
    if ($Separator -eq '/') { $m.Value.Replace('\\', '/') } else { $m.Value.Replace('/', '\\') }
}

foreach ($src in Get-ChildItem (Join-Path $PSScriptRoot "workflows") -Filter *.json) {
    $dest = Join-Path $out $src.Name
    # Older installs symlinked the originals here; writing through a link would overwrite them.
    if (Test-Path $dest) { Remove-Item $dest -Force }
    $text = [IO.File]::ReadAllText($src.FullName)
    [IO.File]::WriteAllText($dest, $modelString.Replace($text, $convert), [Text.UTF8Encoding]::new($false))
    Write-Host "OK $($src.Name)"
}
