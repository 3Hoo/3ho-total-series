<#
.SYNOPSIS
Download every model in models.txt into one models folder and make ComfyUI find it. pwsh 7 (Windows and Linux).

.DESCRIPTION
Downloads missing files into -ModelsDir (default: <ComfyUI>/models). Interrupted downloads resume from <file>.part.
Before downloading, it checks that the missing files fit in the free space of -ModelsDir.

With -Delete, files in -ModelsDir not listed as active in models.txt (including commented-out, unlisted, and -Skip'd entries)
are deleted before checking free space and downloading. Active .part files and placeholder files (put_*_here, .gitkeep, .gitignore)
are preserved, and when -ModelsDir is separate, files inside <ComfyUI>/models are never deleted.

When -ModelsDir is a separate folder (e.g. another volume), ComfyUI/models is not used for model files:
- Models still sitting in <ComfyUI>/models are moved into -ModelsDir instead of downloaded again.
- ComfyUI finds the files through a generated block in <ComfyUI>/extra_model_paths.yaml.
- Lines marked "comfy" in models.txt belong to nodes that ignore extra_model_paths. Their top folder
  (e.g. skintoken) is linked as <ComfyUI>/models/<folder> -> <ModelsDir>/<folder>.

.EXAMPLE
pwsh install_models.ps1 -ComfyUI <COMFYUI_DIR> -ModelsDir <MODELS_DIR> -DryRun
pwsh install_models.ps1 -ComfyUI /data1/ComfyUI -ModelsDir /data2/models -Skip moss,qwen
pwsh install_models.ps1 -ComfyUI <COMFYUI_DIR> -ModelsDir <MODELS_DIR> -Delete -DryRun
#>
param(
    [string]$ComfyUI = ".",
    [string]$ModelsDir = "",
    [string]$List = (Join-Path $PSScriptRoot "models.txt"),
    [string]$Python = "",    # ComfyUI python override for .py installer directives
    [string[]]$Skip = @(),   # [section] names in models.txt
    [switch]$Force,          # re-download files that already exist
    [switch]$DryRun,         # list files with sizes and totals, change nothing
    [switch]$Delete          # delete files in -ModelsDir not active in models.txt before syncing
)

$ErrorActionPreference = "Stop"
$curlExe = if ($IsWindows) { "curl.exe" } else { "curl" }
$platform = if ($IsWindows) { "windows" } else { "linux" }

$resolvedComfy = (Resolve-Path $ComfyUI).Path
if (-not (Test-Path (Join-Path $resolvedComfy "main.py"))) {
    throw "Not a ComfyUI folder: $resolvedComfy"
}
$listDir = Split-Path -Parent (Resolve-Path $List).Path
$comfyModelsDir = Join-Path $resolvedComfy "models"
if (-not $ModelsDir) { $ModelsDir = $comfyModelsDir }
New-Item -ItemType Directory -Path $ModelsDir -Force | Out-Null
$ModelsDir = (Resolve-Path $ModelsDir).Path
$separate = ($ModelsDir -ne $comfyModelsDir)

$skipSet = @($Skip | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ })

function Test-SafeRelativePath([string]$Rel, [string]$RawLine) {
    $norm = $Rel.Replace('\', '/').Trim('/')
    if (-not $norm -or $norm -eq '.' -or $norm.Contains(':') -or $norm.StartsWith('/') -or (($norm -split '/') -contains '..')) {
        throw "Invalid relative path '$Rel' in: $RawLine"
    }
    return $norm
}

function Resolve-InstallerPath([string]$Rel) {
    $cand = Join-Path $PSScriptRoot $Rel
    if (Test-Path -LiteralPath $cand) { return (Resolve-Path -LiteralPath $cand).Path }
    $cand = Join-Path $listDir $Rel
    if (Test-Path -LiteralPath $cand) { return (Resolve-Path -LiteralPath $cand).Path }
    throw "Installer script not found: $Rel"
}

function Resolve-ComfyPython {
    if ($Python) { return (Resolve-Path -LiteralPath $Python).Path }
    $found = @(
        (Join-Path $resolvedComfy "..\python_embeded\python.exe"),
        (Join-Path $resolvedComfy ".venv\Scripts\python.exe"),
        (Join-Path $resolvedComfy ".venv/bin/python")
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $found) { throw "ComfyUI python not found; pass -Python" }
    return (Resolve-Path -LiteralPath $found).Path
}

# Parse models.txt:
#   [section] ...
#   <url> <path> [gated] [comfy]
#   [windows|linux] keep <dir-under-ModelsDir>
#   [windows|linux] link <comfy-relpath> -> <models-relpath>
#   [windows|linux] installer <skill-relative-script> [args...]
$entries = [ordered]@{}
$keepDirs = [System.Collections.Generic.List[string]]::new()
$customLinks = [System.Collections.Generic.List[object]]::new()
$installers = [System.Collections.Generic.List[object]]::new()
$sections = @()
$section = ""
foreach ($raw in Get-Content $List -Encoding UTF8) {
    $line = ($raw -replace '#.*$', '').Trim()
    if (-not $line) { continue }
    if ($line -match '^\[([^\]]+)\]') {
        $section = $Matches[1].Trim().ToLower()
        $sections += $section
        continue
    }
    $tokens = @(-split $line)
    if ($skipSet -contains $section) { continue }
    $only = $null
    $rest = $tokens
    if ($tokens[0] -in "windows", "linux") {
        $only = $tokens[0]
        $rest = @($tokens | Select-Object -Skip 1)
        if ($rest.Count -eq 0) { throw "Incomplete platform directive in ${List}: $raw" }
    }
    if ($rest[0] -eq "keep") {
        if ($rest.Count -ne 2) { throw "Invalid keep directive in ${List} (expected 'keep <dir>'): $raw" }
        if ($only -and $only -ne $platform) { continue }
        $keepDirs.Add((Test-SafeRelativePath $rest[1] $raw))
        continue
    }
    if ($rest[0] -eq "link") {
        if ($rest.Count -ne 4 -or $rest[2] -ne "->") {
            throw "Invalid link directive in ${List} (expected 'link <comfy-rel> -> <models-rel>'): $raw"
        }
        if ($only -and $only -ne $platform) { continue }
        $customLinks.Add([pscustomobject]@{
            Section   = $section
            ComfyRel  = Test-SafeRelativePath $rest[1] $raw
            ModelsRel = Test-SafeRelativePath $rest[3] $raw
            Status    = ""
        })
        continue
    }
    if ($rest[0] -eq "installer") {
        if ($rest.Count -lt 2) { throw "Invalid installer directive in ${List} (expected 'installer <script> [args...]'): $raw" }
        if ($only -and $only -ne $platform) { continue }
        $installers.Add([pscustomobject]@{
            Section = $section
            Script  = $rest[1]
            Args    = @($rest | Select-Object -Skip 2)
            Path    = Resolve-InstallerPath $rest[1]
            Status  = "pending"
        })
        continue
    }
    if ($only) { throw "Platform filter is only supported on keep/link/installer directives: $raw" }
    if ($tokens.Count -lt 2) { throw "Invalid line in ${List} (expected '<url> <path> [gated] [comfy]'): $raw" }
    $rel = Test-SafeRelativePath $tokens[1] $raw
    # A path shared by several sections is downloaded once; remember every section that uses it.
    if ($entries.Contains($rel)) { $entries[$rel].Section += ",$section"; continue }
    $entries[$rel] = [pscustomobject]@{
        Section   = $section
        Path      = $rel
        Folder    = $rel.Split('/')[0]
        Url       = $tokens[0]
        Gated     = ($tokens -contains "gated")
        Comfy     = ($tokens -contains "comfy")
        DestPath  = Join-Path $ModelsDir $rel
        ComfyPath = Join-Path $comfyModelsDir $rel
        Size      = $null   # bytes; $null = unknown
        Status    = ""
    }
}
foreach ($s in $skipSet) {
    if ($sections -notcontains $s) { throw "Unknown section '$s'. Sections: $($sections -join ', ')" }
}
$entries = @($entries.Values)

function Test-RealFile([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    return ($item -and -not $item.PSIsContainer -and $item.LinkType -notin "SymbolicLink", "Junction")
}

foreach ($e in $entries) {
    if ((Test-Path $e.DestPath) -and -not $Force) {
        $e.Status = "exists"
        $e.Size = (Get-Item $e.DestPath).Length
    } elseif ($separate -and -not $Force -and (Test-RealFile $e.ComfyPath)) {
        # Left over from an install into ComfyUI/models: move it instead of downloading it again.
        $e.Status = "move from ComfyUI/models"
        $e.Size = (Get-Item $e.ComfyPath).Length
    } elseif ($e.Gated -and -not $env:HF_TOKEN) {
        $e.Status = "skip (gated: set HF_TOKEN)"
    } else {
        $e.Status = "download"
    }
}

# Remote sizes for files still to download. HEAD gives Content-Length (or x-linked-size on HF redirects);
# hosts that omit it (ModelScope) answer a 1-byte range request with "Content-Range: bytes 0-0/<total>".
$nullDev = if ($IsWindows) { "NUL" } else { "/dev/null" }
$todo = @($entries | Where-Object { $_.Status -eq "download" })
$sizes = $todo | ForEach-Object -ThrottleLimit 8 -Parallel {
    $e = $_
    $auth = if ($env:HF_TOKEN -and $e.Url -match 'huggingface\.co') { @("-H", "Authorization: Bearer $($env:HF_TOKEN)") } else { @() }
    $head = (& $using:curlExe -sIL --max-time 30 @auth $e.Url) -join "`n"
    $size = $null
    if ($head -match '(?im)^x-linked-size:\s*(\d+)') { $size = [long]$Matches[1] }
    else {
        $lens = [regex]::Matches($head, '(?im)^content-length:\s*(\d+)') | ForEach-Object { [long]$_.Groups[1].Value }
        if ($lens) { $last = $lens[-1]; if ($last -gt 1MB) { $size = $last } }   # tiny = error page, not the file
    }
    if (-not $size) {
        $range = (& $using:curlExe -sL --max-time 30 -r 0-0 -o $using:nullDev -D - @auth $e.Url) -join "`n"
        if ($range -match '(?im)^content-range:\s*bytes 0-0/(\d+)') { $size = [long]$Matches[1] }
    }
    [pscustomobject]@{ Path = $e.Path; Size = $size }
}
foreach ($s in @($sizes)) { ($todo | Where-Object Path -eq $s.Path).Size = $s.Size }

function Format-GB($bytes) { if ($null -eq $bytes) { "?" } else { "{0:N2}" -f ($bytes / 1GB) } }

# Moves count too: ComfyUI/models is usually on another volume, so a move is a copy into -ModelsDir.
$free = [IO.DriveInfo]::new($ModelsDir).AvailableFreeSpace
$need = 0L
foreach ($e in $entries | Where-Object { $_.Status -in "download", "move from ComfyUI/models" }) {
    if ($e.Size) {
        $part = "$($e.DestPath).part"
        $need += $e.Size - $(if (Test-Path $part) { (Get-Item $part).Length } else { 0 })
    }
}
$unknown = @($todo | Where-Object { $null -eq $_.Size }).Count

$comfyFolders = @($entries | Where-Object Comfy | ForEach-Object Folder | Select-Object -Unique)
$extraFolders = @($entries | Where-Object { -not $_.Comfy } | ForEach-Object Folder | Select-Object -Unique)

$toDelete = @()
[long]$reclaim = 0L
if ($Delete) {
    $cmp = if ($IsWindows) { [System.StringComparer]::OrdinalIgnoreCase } else { [System.StringComparer]::Ordinal }
    $prefixCmp = if ($IsWindows) { [System.StringComparison]::OrdinalIgnoreCase } else { [System.StringComparison]::Ordinal }
    $keepPaths = [System.Collections.Generic.HashSet[string]]::new($cmp)
    foreach ($e in $entries) {
        [void]$keepPaths.Add($e.Path)
        [void]$keepPaths.Add("$($e.Path).part")
    }
    $keepPrefixes = @($keepDirs | ForEach-Object { "$_/" } | Select-Object -Unique)
    $toDelete = @(
        Get-ChildItem -LiteralPath $ModelsDir -Recurse -File -Force |
            Where-Object {
                $_.LinkType -notin "SymbolicLink", "Junction" -and
                $_.Name -notmatch '^(put_.*_here|\.gitkeep|\.gitignore)$'
            } |
            ForEach-Object {
                $rel = [IO.Path]::GetRelativePath($ModelsDir, $_.FullName).Replace('\', '/')
                $keptByDir = $false
                foreach ($p in $keepPrefixes) {
                    if ($rel.StartsWith($p, $prefixCmp)) { $keptByDir = $true; break }
                }
                if (-not $keptByDir -and -not $keepPaths.Contains($rel)) {
                    [pscustomobject]@{ Path = $rel; FullPath = $_.FullName; Size = [long]$_.Length }
                }
            } |
            Sort-Object Path
    )
    if ($toDelete.Count) {
        $reclaim = [long]($toDelete | Measure-Object -Property Size -Sum).Sum
    }
}

Write-Host "Models store: $ModelsDir"
if ($separate) {
    Write-Host "ComfyUI finds it via: $(Join-Path $resolvedComfy 'extra_model_paths.yaml') ($($extraFolders -join ', '))"
    if ($comfyFolders) { Write-Host "Linked into ComfyUI/models (nodes ignore extra paths): $($comfyFolders -join ', ')" }
}
if ($keepDirs.Count) { Write-Host "Protected dirs (-Delete kept): $($keepDirs -join ', ')" }
if ($customLinks.Count) {
    Write-Host "Custom links: $(($customLinks | ForEach-Object { "$($_.ComfyRel) -> $($_.ModelsRel)" }) -join ', ')"
}
if ($Delete) {
    if ($toDelete.Count -gt 0) {
        Write-Host "To delete in ${ModelsDir} ($($toDelete.Count) file(s), $(Format-GB $reclaim) GiB):"
        $toDelete | Format-Table Path, @{ n = "GiB"; e = { Format-GB $_.Size }; a = "right" } -AutoSize |
            Out-String -Width 220 | Write-Host
    } else {
        Write-Host "Nothing to delete in ${ModelsDir}."
    }
}
$entries | Format-Table Section, Path, @{ n = "GiB"; e = { Format-GB $_.Size }; a = "right" }, Status -AutoSize |
    Out-String -Width 220 | Write-Host
if ($installers.Count) {
    Write-Host "Model installers:"
    $installers | Format-Table Section, Script, @{ n = "Args"; e = { $_.Args -join ' ' } } -AutoSize |
        Out-String -Width 220 | Write-Host
}
$total = ($entries | Measure-Object -Property Size -Sum).Sum
$deleteSummary = if ($Delete) { " | to delete $(Format-GB $reclaim) GiB" } else { "" }
$instSummary = if ($installers.Count) { " + $($installers.Count) installer(s)" } else { "" }
Write-Host ("Total {0} GiB | to download/move {1} GiB{2}{3}{4} | free {5} GiB" -f (Format-GB $total), (Format-GB $need),
    $(if ($unknown) { " + $unknown of unknown size" } else { "" }), $instSummary, $deleteSummary, (Format-GB $free))

if ($DryRun) { exit 0 }
if ($Delete -and $toDelete.Count -gt 0) {
    foreach ($d in $toDelete) {
        Remove-Item -LiteralPath $d.FullPath -Force
    }
    Get-ChildItem -LiteralPath $ModelsDir -Recurse -Directory -Force |
        Where-Object { $_.LinkType -notin "SymbolicLink", "Junction" } |
        Sort-Object { $_.FullName.Length } -Descending |
        ForEach-Object {
            if ((@(Get-ChildItem -LiteralPath $_.FullName -Force)).Count -eq 0) {
                Remove-Item -LiteralPath $_.FullName -Force
            }
        }
    Write-Host "Deleted $($toDelete.Count) file(s), freed $(Format-GB $reclaim) GiB."
    $free = [IO.DriveInfo]::new($ModelsDir).AvailableFreeSpace
}
if ($need -gt $free) {
    throw "Not enough space in ${ModelsDir}: need $(Format-GB $need) GiB, free $(Format-GB $free) GiB. Free space or use -Skip <section>."
}

foreach ($e in $entries) {
    try {
        if ($e.Status -eq "move from ComfyUI/models") {
            New-Item -ItemType Directory -Path (Split-Path -Parent $e.DestPath) -Force | Out-Null
            Move-Item -LiteralPath $e.ComfyPath -Destination $e.DestPath
            $e.Status = "moved"
        } elseif ($e.Status -eq "download") {
            Write-Host "== Downloading $($e.Path)"
            New-Item -ItemType Directory -Path (Split-Path -Parent $e.DestPath) -Force | Out-Null
            $part = "$($e.DestPath).part"
            $curlArgs = @("-fL", "--retry", "3", "--retry-delay", "2", "-C", "-", "-o", $part, $e.Url)
            if ($env:HF_TOKEN -and ($e.Url -match "huggingface\.co")) {
                $curlArgs = @("-H", "Authorization: Bearer $($env:HF_TOKEN)") + $curlArgs
            }
            & $curlExe @curlArgs
            # 22 = HTTP error (e.g. 416 on a broken .part), 33 = server refused the resume range:
            # restart from zero once. Any other failure keeps the .part so the next run resumes it.
            if ($LASTEXITCODE -in 22, 33) {
                Remove-Item -Force $part -ErrorAction SilentlyContinue
                & $curlExe @curlArgs
            }
            if ($LASTEXITCODE -ne 0) { throw "curl exit $LASTEXITCODE" }
            Move-Item -Force $part $e.DestPath
            $e.Status = "downloaded"
        }
    } catch {
        $e.Status = "FAILED: $_"
    }
}

function Ensure-FolderLink([string]$LinkPath, [string]$TargetPath) {
    $pathCmp = if ($IsWindows) { [System.StringComparison]::OrdinalIgnoreCase } else { [System.StringComparison]::Ordinal }
    $linkFull = [IO.Path]::GetFullPath($LinkPath).TrimEnd('\', '/')
    $targetFull = [IO.Path]::GetFullPath($TargetPath).TrimEnd('\', '/')
    if ([string]::Equals($linkFull, $targetFull, $pathCmp)) { return "same" }

    # Never pre-create custom_nodes/<node> before install_nodes.ps1 clones it, or git clone will fail.
    $relFromComfy = [IO.Path]::GetRelativePath($resolvedComfy, $linkFull).Replace('\', '/')
    $parts = $relFromComfy -split '/'
    if ($parts.Count -ge 3 -and $parts[0] -eq "custom_nodes") {
        $nodeRoot = Join-Path $resolvedComfy "custom_nodes/$($parts[1])"
        if (-not (Test-Path -LiteralPath $nodeRoot)) {
            Write-Warning "$linkFull skipped: $nodeRoot does not exist yet (run install_nodes.ps1 first, then rerun install_models.ps1)."
            return "skipped (node missing)"
        }
    }

    New-Item -ItemType Directory -Path $targetFull, (Split-Path -Parent $linkFull) -Force | Out-Null
    $item = Get-Item -LiteralPath $linkFull -Force -ErrorAction SilentlyContinue
    if ($item -and $item.LinkType -in "SymbolicLink", "Junction") {
        $rawTarget = @($item.Target | Select-Object -First 1)[0]
        if ($rawTarget) {
            $curFull = [IO.Path]::GetFullPath($rawTarget, (Split-Path -Parent $linkFull)).TrimEnd('\', '/')
            if ([string]::Equals($curFull, $targetFull, $pathCmp)) { return "linked" }
        }
        $item.Delete()
    } elseif ($item) {
        if (Get-ChildItem -LiteralPath $linkFull -Recurse -File -Force) {
            Write-Warning "$linkFull is a real folder with other files; move or delete them, then rerun to link it."
            return "skipped (non-empty folder)"
        }
        Remove-Item -LiteralPath $linkFull -Recurse -Force
    }
    if ($IsWindows) {
        New-Item -ItemType Junction -Path $linkFull -Target $targetFull | Out-Null
    } else {
        & ln -sfn $targetFull $linkFull
        if ($LASTEXITCODE -ne 0) { throw "ln -sfn failed ($LASTEXITCODE): $linkFull -> $targetFull" }
    }
    return "linked"
}

$pyExe = $null
if ($installers.Count) {
    $savedEnv = @{
        COMFYUI_DIR  = $env:COMFYUI_DIR
        MODELS_DIR   = $env:MODELS_DIR
        MODELS_FORCE = $env:MODELS_FORCE
    }
    try {
        $env:COMFYUI_DIR = $resolvedComfy
        $env:MODELS_DIR = $ModelsDir
        $env:MODELS_FORCE = if ($Force) { "1" } else { "0" }
        foreach ($inst in $installers) {
            Write-Host "== Running model installer $($inst.Script) ($($inst.Section))"
            try {
                if ($inst.Path -match '\.py$') {
                    if (-not $pyExe) { $pyExe = Resolve-ComfyPython }
                    & $pyExe -I $inst.Path $ModelsDir $resolvedComfy @($inst.Args)
                } elseif ($inst.Path -match '\.ps1$') {
                    & pwsh -NoProfile -File $inst.Path $ModelsDir $resolvedComfy @($inst.Args)
                } else {
                    throw "Unsupported model installer extension (expected .py or .ps1): $($inst.Script)"
                }
                if ($LASTEXITCODE -ne 0) { throw "exit $LASTEXITCODE" }
                $inst.Status = "ok"
            } catch {
                $inst.Status = "FAILED: $_"
            }
        }
    } finally {
        foreach ($k in $savedEnv.Keys) {
            if ($null -eq $savedEnv[$k]) { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
            else { Set-Item "Env:$k" $savedEnv[$k] }
        }
    }
}

foreach ($lnk in $customLinks) {
    $lnk.Status = Ensure-FolderLink (Join-Path $resolvedComfy $lnk.ComfyRel) (Join-Path $ModelsDir $lnk.ModelsRel)
}

if ($separate) {
    # Folder links for nodes that only look under ComfyUI/models. Junctions need no admin rights on Windows.
    foreach ($f in $comfyFolders) {
        [void](Ensure-FolderLink (Join-Path $comfyModelsDir $f) (Join-Path $ModelsDir $f))
    }

    # Our block in extra_model_paths.yaml, rewritten on every run; anything else in the file is kept.
    $yamlPath = Join-Path $resolvedComfy "extra_model_paths.yaml"
    $begin = "# >>> install_models.ps1 (generated from models.txt) >>>"
    $end = "# <<< install_models.ps1 <<<"
    $block = (@($begin, "comfyui_workflows_models:", "  base_path: '$($ModelsDir.Replace("'", "''"))'", "  is_default: true") +
        @($extraFolders | ForEach-Object { "  ${_}: $_" }) + $end) -join "`n"
    $text = if (Test-Path $yamlPath) { Get-Content -Raw $yamlPath } else { "" }
    $pattern = "(?s)" + [regex]::Escape($begin) + ".*?" + [regex]::Escape($end)
    $text = if ($text -match $pattern) { [regex]::Replace($text, $pattern, { $block }) }
            else { ($text.TrimEnd() + "`n`n" + $block).TrimStart() }
    Set-Content -Path $yamlPath -Value $text -Encoding utf8NoBOM
}

Write-Host ""
$entries | Format-Table Section, Path, Status -AutoSize | Out-String -Width 220 | Write-Host
if ($installers.Count) {
    $installers | Format-Table Section, Script, Status -AutoSize | Out-String -Width 220 | Write-Host
}
if ($customLinks.Count) {
    $customLinks | Format-Table Section, ComfyRel, ModelsRel, Status -AutoSize | Out-String -Width 220 | Write-Host
}
if (($entries | Where-Object { $_.Status -like "FAILED*" }) -or ($installers | Where-Object { $_.Status -like "FAILED*" })) { exit 1 }
