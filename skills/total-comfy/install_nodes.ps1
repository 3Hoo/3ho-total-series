<#
.SYNOPSIS
Install or sync the custom nodes listed in nodes.txt. pwsh 7 (Windows and Linux; Linux helper: linux/install_nodes.sh).

.DESCRIPTION
Pinned nodes are always moved to their pinned commit. Unpinned nodes are cloned at the latest commit
and left alone afterwards unless -Update is given. requirements.txt and the line's "!" scripts run
until they succeed once for the current commit (or again for all nodes with -Force).

.EXAMPLE
pwsh install_nodes.ps1 -ComfyUI <COMFYUI_DIR>
pwsh install_nodes.ps1 -ComfyUI $ROOT/ComfyUI
#>
param(
    [string]$ComfyUI = ".",
    [string]$List = (Join-Path $PSScriptRoot "nodes.txt"),
    [string]$Python,
    [switch]$Update,  # move unpinned nodes to their latest commit
    [switch]$Force    # rerun requirements and scripts for every node
)

$ErrorActionPreference = "Stop"
$platform = if ($env:OS -eq "Windows_NT") { "windows" } else { "linux" }

$ComfyUI = (Resolve-Path $ComfyUI).Path
if (-not (Test-Path (Join-Path $ComfyUI "main.py"))) { throw "Not a ComfyUI folder: $ComfyUI" }
$nodesDir = Join-Path $ComfyUI "custom_nodes"

if (-not $Python) {
    $Python = @(
        (Join-Path $ComfyUI "..\python_embeded\python.exe"),  # Easy-Install / portable
        (Join-Path $ComfyUI ".venv\Scripts\python.exe"),
        (Join-Path $ComfyUI ".venv/bin/python")
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Python) { throw "ComfyUI python not found; pass -Python" }
}
$Python = (Resolve-Path $Python).Path
Write-Host "ComfyUI: $ComfyUI`nPython:  $Python`n"

function Invoke-Native {
    $exe = $args[0]
    $rest = @($args | Select-Object -Skip 1)  # keep an array: splatting a lone string passes its characters
    & $exe @rest
    if ($LASTEXITCODE) { throw "failed ($LASTEXITCODE): $exe $rest" }
}

# Parse nodes.txt
$entries = @()
foreach ($raw in Get-Content $List) {
    $line = ($raw -replace '#.*$', '').Trim()
    if (-not $line) { continue }
    $parts = $line -split '!'
    $tokens = -split $parts[0]
    $repo, $pin = $tokens[0] -split '@', 2
    $only = $null
    $installer = $null
    $dest = ($repo -split '/')[-1] -replace '\.git$', ''
    for ($i = 1; $i -lt $tokens.Count; $i++) {
        if ($tokens[$i] -in "windows", "linux") { $only = $tokens[$i] }
        elseif ($tokens[$i] -eq "->") { $i++; $dest = $tokens[$i] }
        elseif ($tokens[$i] -eq "installer") {
            if (++$i -ge $tokens.Count) { throw "Missing installer path in: $raw" }
            $installer = Join-Path $PSScriptRoot $tokens[$i]
        }
        else { throw "Unknown option '$($tokens[$i])' in: $raw" }
    }
    if ($only -and $only -ne $platform) { continue }
    $commands = @()
    foreach ($c in ($parts | Select-Object -Skip 1)) {
        $argv = @(-split $c)
        if ($argv.Count) { $commands += , $argv }
    }
    $entries += [pscustomobject]@{
        Name     = $dest
        Url      = if ($repo -match '://') { $repo } else { "https://github.com/$repo" }
        Pin      = $pin
        Dir      = Join-Path $nodesDir $dest
        Commands = $commands
        Changed  = $false
        InstallStamp = ""
        Installer = $installer
        Status   = ""
    }
}

# 1. Clone / checkout everything first, so "-> folder" entries can land inside another node.
foreach ($e in $entries) {
    try {
        $before = $null
        if (Test-Path (Join-Path $e.Dir ".git")) {
            $before = git -C $e.Dir rev-parse HEAD
        } elseif (Test-Path $e.Dir) {
            throw "folder exists but is not a git checkout"
        } else {
            Invoke-Native git clone -q $e.Url $e.Dir
        }
        if ($e.Pin) {
            git -C $e.Dir cat-file -e "$($e.Pin)^{commit}" 2>$null
            if ($LASTEXITCODE) { Invoke-Native git -C $e.Dir fetch -q origin $e.Pin }
            Invoke-Native git -C $e.Dir checkout -q --detach $e.Pin
        } elseif ($Update -and $before) {
            Invoke-Native git -C $e.Dir fetch -q origin HEAD
            Invoke-Native git -C $e.Dir checkout -q --detach FETCH_HEAD
        }
        Invoke-Native git -C $e.Dir submodule update -q --init --recursive
        $after = git -C $e.Dir rev-parse HEAD
        # Step 2 records the commit it finished for, so a failed step 2 is retried on the next run.
        $stamp = Join-Path $e.Dir (git -C $e.Dir rev-parse --git-path install_nodes_done)
        $done = if (Test-Path $stamp) { (Get-Content $stamp -Raw).Trim() } else { "" }
        $e.InstallStamp = $after
        if ($e.Installer) {
            # A corrected recipe must run even when the upstream commit has not changed.
            $e.InstallStamp += " installer:" + (Get-FileHash $e.Installer -Algorithm SHA256).Hash
        }
        if ($e.Commands.Count) {
            $e.InstallStamp += " cmds:" + (($e.Commands | ForEach-Object { $_ -join ' ' }) -join ';')
        }
        $e.Changed = $Force -or ($done -ne $e.InstallStamp)
        $e.Status = if (-not $before) { "installed" } elseif ($before -ne $after) { "changed" } else { "ok" }
        $e.Status += " " + $after.Substring(0, 7)
    } catch {
        $e.Status = "FAILED: $_"
    }
}

# 2. Dependencies and scripts, in list order, for new or changed nodes only.
foreach ($e in $entries | Where-Object Changed) {
    Write-Host "== $($e.Name)"
    Push-Location $e.Dir
    try {
        $req = Join-Path $e.Dir "requirements.txt"
        if ($e.Installer) {
            Invoke-Native $Python -I $e.Installer $e.Dir
        } elseif (Test-Path $req) {
            Invoke-Native $Python -I -m pip install -q -r $req
        }
        foreach ($cmd in $e.Commands) { Invoke-Native $Python @cmd }
        Set-Content (Join-Path $e.Dir (git -C $e.Dir rev-parse --git-path install_nodes_done)) $e.InstallStamp
    } catch {
        $e.Status = "FAILED: $_"
    } finally {
        Pop-Location
    }
}

Write-Host ""
$entries | Format-Table Name, Status -AutoSize | Out-String -Width 200 | Write-Host
# pip install can exit 0 while leaving other installed distributions incompatible.
Write-Host "Checking the shared Python environment (pip check)..."
& $Python -I -m pip check
$dependencyFailed = $LASTEXITCODE -ne 0
if ($dependencyFailed) { Write-Warning "Dependency conflicts remain. Node stamps record completed install steps, not environment compatibility. No automatic package rollback was attempted." }
if ($dependencyFailed -or ($entries | Where-Object { $_.Status -like "FAILED*" })) { exit 1 }
