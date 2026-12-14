[CmdletBinding()] param(
    [Parameter(Mandatory)][string]$Corpus,
    [Parameter(Mandatory)][string[]]$TrainId,
    [Parameter(Mandatory)][string[]]$TestId,
    [Parameter(Mandatory)][string]$Out,
    [string]$Python='D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install/python_embeded/python.exe'
)
$ErrorActionPreference='Stop'
function Invoke-Stage([string]$Script,[array]$Argv) {
    & $Python (Join-Path $PSScriptRoot $Script) @Argv
    if ($LASTEXITCODE -ne 0) {throw "Failed $Script ($LASTEXITCODE)"}
}
$Corpus=(Resolve-Path -LiteralPath $Corpus).Path
$Out=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
if (Test-Path -LiteralPath $Out) {throw "Choose a fresh run directory: $Out"}
$train=$TrainId|ForEach-Object {Join-Path $Corpus $_};$test=$TestId|ForEach-Object {Join-Path $Corpus $_}
Invoke-Stage 'prepare.py' (@('--train')+@($train)+@('--test')+@($test)+@('--out',"$Out/pack"))
Invoke-Stage 'train.py' @("$Out/pack","$Out/model",'--epochs','12','--batch','12','--seed','7143')
Invoke-Stage 'evaluate.py' @("$Out/pack","$Out/model/epoch-001.pt","$Out/eval-001")
Invoke-Stage 'evaluate.py' @("$Out/pack","$Out/model/last.pt","$Out/eval-012")
Invoke-Stage 'figure.py' @("$Out/pack","$Out/eval-012","$Out/figure.png")
