[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Image,
    [Parameter(Mandatory)][string]$Out,
    [string]$Carrier = "$HOME/.game-assets/characters/crimson_witch/review/face-fit-akane/portrait/CrimsonWitch_Face.blend",
    [string]$ArtistAtlas = "$HOME/.game-assets/characters/crimson_witch/modeling/face_fit/witch-face-atlas.png",
    [string]$MoGe = "$env:LOCALAPPDATA/3ho-model-cache/MoGe",
    [string]$Comfy = 'D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install'
)
$ErrorActionPreference = 'Stop'
function Run([string]$Program, [array]$ArgList) {
    & $Program @ArgList
    if ($LASTEXITCODE -ne 0) { throw "Exit $LASTEXITCODE from $Program" }
}
$Out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
if (Test-Path -LiteralPath $Out) { throw "Choose a new output directory: $Out" }
$Carrier = (Resolve-Path -LiteralPath $Carrier).Path
$Image = (Resolve-Path -LiteralPath $Image).Path
$ArtistAtlas = (Resolve-Path -LiteralPath $ArtistAtlas).Path
$pipeline = Join-Path $PSScriptRoot 'eye_pipeline'
$py = "$Comfy/python_embeded/python.exe"
$uv = @('run','--no-project','--with','numpy','--with','pillow','--with','scipy','python')
$blend = @('-b','--factory-startup','--disable-autoexec')
$obs = "$Out/observation/observation.json"
$rig = "$Out/rig"
Run uv (@('run','--no-project','--script',"$PSScriptRoot/eye_observer/observe.py",$Image,'--out',"$Out/observation"))
Run $py @("$pipeline/surface_evidence.py",'--observation',$obs,'--moge',$MoGe,'--weights',"$Comfy/ComfyUI/models/Ruicheng/moge-2-vitl/model.pt",'--out',"$Out/depth")
Run uv ($uv + @("$pipeline/iris_appearance.py",$obs,$ArtistAtlas,"$Out/iris"))
Run blender ($blend + @($Carrier,'--python-exit-code','1','-P',"$pipeline/build_witch_eye.py",'--','--obs',$obs,'--depth',"$Out/depth/face-visible-surface.npz",'--iris-dir',"$Out/iris",'--out',$rig))
$scene = $blend + @("$rig/Witch_EyeRig.blend",'--python-exit-code','1','-P')
Run blender ($scene + @("$pipeline/review_eye_rig.py",'--','validate'))
Run blender ($scene + @("$pipeline/export_eye_rig.py",'--','--obs',$obs))
Run $py @("$pipeline/join_glb_motion.py","$rig/Witch_EyeRig.glb","$rig/Witch_Eyes_Motion.glb")
Run blender ($blend + @('--python-exit-code','1','-P',"$pipeline/check_eye_glb.py",'--',"$rig/Witch_Eyes_Motion.glb"))
Run uv ($uv + @("$pipeline/eye_sheet.py",$rig,'--obs',$obs))
Run blender ($scene + @("$pipeline/review_eye_rig.py",'--','frames'))
Run ffmpeg @('-v','error','-n','-framerate','24','-start_number','1','-i',"$rig/motion-frames/%03d.png",'-frames:v','84','-c:v','libx264','-crf','16','-pix_fmt','yuv420p','-movflags','+faststart',"$rig/Witch_EyeRig.mp4")
Write-Output "WITCH_EYE_DEMO_READY $rig"
