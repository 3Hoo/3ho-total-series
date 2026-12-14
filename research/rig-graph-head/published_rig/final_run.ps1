[CmdletBinding()]param([Parameter(Mandatory)][string]$Out,[string]$Python='D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install/python_embeded/python.exe')
$ErrorActionPreference='Stop'
$Root=Split-Path $PSScriptRoot -Parent
function Run([string]$File,[array]$Argv){& $Python "$PSScriptRoot/$File" @Argv;if($LASTEXITCODE){throw "$File exited $LASTEXITCODE"}}
if(Test-Path $Out){throw 'Choose an unused output directory'}
$Out=(New-Item -ItemType Directory $Out).FullName
$C="$Root/data/paired-native-film-anime";$Sheet="$Root/runs/sheet-eye-intake/cases/blender-studio-gabby-v3";$Pack="$Root/runs/native-head-film-anime/pack";$Model="$Root/runs/atlas-face-balanced/epoch-48.pt"
Run periorbit.py @('fit',$C,$Sheet,"$Root/runs/chart-head-targets/gabby-tokens.npy",$Pack,"$Out/orbit.npz")
$Inputs=@{'rain-v4'="$C/rain-v4/view-front.png";'amarillo-blender-chan'="$C/amarillo-blender-chan/view-front.png";'gabby-front'="$Sheet/view-front.png";'gabby-profile'="$Sheet/view-profile.png"}
foreach($Case in $Inputs.Keys){Run infer_head.py @($Model,"$Out/orbit.npz",$Inputs[$Case],"$Out/$Case");if($Case -in 'rain-v4','amarillo-blender-chan'){Run static_eval.py @($C,$Case,"$Out/$Case/prediction.npz","$Root/runs/pretrained-parts-worker/$Case/parts.npz","$Out/$Case/evaluation.json")}}
Run preview.py @($C,$Out,"$Out/heads.png");Run verify_charts.py @($Out);Run chart_video.py @($Out)
