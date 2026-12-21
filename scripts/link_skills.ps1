<#
.SYNOPSIS
Link 3ho-total-series production skills into an agent skills directory via Windows Junctions.
.EXAMPLE
pwsh scripts/link_skills.ps1 -TargetSkillsDir "<YOUR_AGENT_SKILLS_DIR>"
pwsh scripts/link_skills.ps1 -TargetSkillsDir "<YOUR_AGENT_SKILLS_DIR>" -IncludeLegacyAliases
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$TargetSkillsDir,
    [switch]$IncludeLegacyAliases,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SourceSkills = Join-Path $RepoRoot "skills"

if (-not (Test-Path $TargetSkillsDir)) {
    New-Item -ItemType Directory -Force -Path $TargetSkillsDir | Out-Null
}
$ResolvedTarget = (Resolve-Path $TargetSkillsDir).Path

$LinkMap = [ordered]@{
    "total-board" = Join-Path $SourceSkills "total-board"
    "total-3d"    = Join-Path $SourceSkills "total-3d"
    "total-pixel" = Join-Path $SourceSkills "total-pixel"
    "total-vfx"   = Join-Path $SourceSkills "total-vfx"
    "total-comfy" = Join-Path $SourceSkills "total-comfy"
    "total-scout" = Join-Path $SourceSkills "total-scout"
}

if ($IncludeLegacyAliases) {
    $LinkMap["comfyui-workflows"] = Join-Path $SourceSkills "total-comfy"
}

foreach ($entry in $LinkMap.GetEnumerator()) {
    $dst = Join-Path $ResolvedTarget $entry.Key
    $src = $entry.Value
    if (-not (Test-Path $src)) {
        throw "Missing source skill directory: $src"
    }
    if (Test-Path $dst) {
        if (-not $Force) {
            Write-Output "SKIP (already exists; pass -Force to replace): $dst"
            continue
        }
        $item = Get-Item -LiteralPath $dst -Force
        if ($item.LinkType) {
            Remove-Item -LiteralPath $dst -Force
        } else {
            throw "Refusing to delete non-link directory $dst automatically; move or back it up first."
        }
    }
    New-Item -ItemType Junction -Path $dst -Target $src | Out-Null
    Write-Output "LINKED $dst -> $src"
}
