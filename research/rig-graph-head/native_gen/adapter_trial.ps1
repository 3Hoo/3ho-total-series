[CmdletBinding()]param([Parameter(Mandatory)][string]$Out,[Parameter(Mandatory)][string]$Vitruvian,[Parameter(Mandatory)][string]$Victoria,[Parameter(Mandatory)][string]$Ellie,[Parameter(Mandatory)][string]$Rex,[string]$Python='D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install/python_embeded/python.exe')
$ErrorActionPreference='Stop'
function Run([string]$Stage,[array]$Argv){ & $Python (Join-Path $PSScriptRoot $Stage) @Argv;if($LASTEXITCODE){throw "$Stage failed: $LASTEXITCODE"} }
if(Test-Path $Out){throw 'Output already exists'}
Run prepare.py @('--train',$Vitruvian,'--test',$Ellie,$Rex,'--out',"$Out/base-pack")
Run prepare.py @('--train',$Victoria,'--out',"$Out/adapter-pack")
Run train.py @("$Out/base-pack","$Out/base",'--epochs','4')
Run train.py @("$Out/adapter-pack","$Out/adapt",'--epochs','4','--adapter-base',"$Out/base/last.pt")
Run evaluate.py @("$Out/base-pack","$Out/base/last.pt","$Out/base-eval")
Run evaluate.py @("$Out/base-pack","$Out/adapt/last.pt","$Out/adapt-eval")
