#!/usr/bin/env pwsh
<#
.SYNOPSIS
Start ComfyUI through comfy_launch.py (cu128 guard, proxy route patches). pwsh 7, Windows and Linux.

.DESCRIPTION
Python: <ComfyUI>/../python_embeded (Easy-Install), else <ComfyUI>/.venv.
Default ComfyUI args: Windows --windows-standalone-build; Linux --listen 127.0.0.1 --port 8188 (LISTEN/PORT env).
Uploads up to 1024 MB are taken (ComfyUI cuts off more than 100 MB by default); --max-upload-size overrides it.
Linux only: runs under xvfb-run when available; --bg starts a background daemon (log: $ROOT/logs/comfyui.log), --stop stops it.

.EXAMPLE
pwsh start_comfy.ps1 -ComfyDir <COMFYUI_DIR> --use-sage-attention
pwsh start_comfy.ps1 --bg
#>
param(
    [string]$ComfyDir = $env:COMFY_DIR,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$ComfyArgs = @()
)
$ErrorActionPreference = "Stop"

$Root = if ($env:ROOT) { $env:ROOT } else { "/data1" }
if (-not $ComfyDir) {
    $ComfyDir = if ($IsWindows) { Join-Path $PSScriptRoot "ComfyUI" } else { Join-Path $Root "ComfyUI" }
}
$ComfyDir = (Resolve-Path $ComfyDir).Path
$LogDir = Join-Path $Root "logs"
$PidFile = Join-Path $LogDir "comfyui.pid"

$mode = "fg"
if ($ComfyArgs.Count -gt 0 -and $ComfyArgs[0] -in "--bg", "--stop") {
    if ($IsWindows) { throw "$($ComfyArgs[0]) is Linux only" }
    $mode = $ComfyArgs[0].TrimStart("-")
    $ComfyArgs = @($ComfyArgs | Select-Object -Skip 1)
}

if ($mode -eq "stop") {
    if ((Test-Path $PidFile) -and (Get-Process -Id (Get-Content $PidFile) -ErrorAction SilentlyContinue)) {
        Stop-Process -Id (Get-Content $PidFile)
        Remove-Item $PidFile
        Write-Host "ComfyUI stopped"
    } else {
        & pkill -f "comfy_launch.py .*--listen"
        Write-Host $(if ($LASTEXITCODE -eq 0) { "ComfyUI stopped" } else { "No running ComfyUI process found." })
    }
    exit 0
}

# Generated meshes are often larger than ComfyUI's default 100 MB upload limit.
$upload = if ($ComfyArgs -match "^--max-upload-size") { @() } else { @("--max-upload-size", "1024") }

$Python = if ($env:COMFY_PYTHON) { $env:COMFY_PYTHON } else {
    @((Join-Path (Split-Path -Parent $ComfyDir) "python_embeded/python.exe"),
      (Join-Path $ComfyDir ".venv/Scripts/python.exe"),
      (Join-Path $ComfyDir ".venv/bin/python")) | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $Python) { throw "No ComfyUI python found (python_embeded or .venv). Set COMFY_PYTHON." }
$Launcher = Join-Path $PSScriptRoot "comfy_launch.py"

if ($IsWindows) {
    if (-not $ComfyArgs) { $ComfyArgs = @("--windows-standalone-build") }
    # Same as the stock Easy-Install bats: system tools first on PATH
    $env:PATH = "$env:windir\System32;$env:windir\System32\WindowsPowerShell\v1.0;$env:PATH"
    $cmd = @($Python, "-I", "-W", "ignore::FutureWarning", $Launcher, "--comfy-dir", $ComfyDir, "--") + $ComfyArgs + $upload
} else {
    $listen = if ($env:LISTEN) { $env:LISTEN } else { "127.0.0.1" }
    $port = if ($env:PORT) { $env:PORT } else { "8188" }
    $env:PYTORCH_CUDA_ALLOC_CONF = "expandable_segments:True"
    $env:TOKENIZERS_PARALLELISM = "false"
    $cmd = @($Python, "-u", $Launcher, "--comfy-dir", $ComfyDir, "--", "--listen", $listen, "--port", $port) + $ComfyArgs + $upload
    # UltraTex OpenGL and headless Blender need an X display
    if (Get-Command xvfb-run -ErrorAction SilentlyContinue) { $cmd = @("xvfb-run", "-a") + $cmd }
}

Set-Location $ComfyDir
if ($mode -eq "bg") {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
    $log = Join-Path $LogDir "comfyui.log"
    $env:LOG = $log
    # nohup via bash so the daemon outlives this shell and stdout+stderr share one log
    $procId = & bash -c 'nohup "$@" > "$LOG" 2>&1 & echo $!' bash @cmd
    Set-Content $PidFile $procId
    Write-Host "ComfyUI started in background (PID $procId). Logs: tail -f $log"
} else {
    Write-Host "Starting ComfyUI: $($cmd -join ' ')"
    & $cmd[0] @($cmd | Select-Object -Skip 1)
    exit $LASTEXITCODE
}
