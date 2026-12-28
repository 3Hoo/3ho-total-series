# 3D 형상 워크플로 실행 예시

[카탈로그](../samples.md#3d-형상-경로)에서 고른 경로만 사용합니다.

[설치](../install.md) 후 저장소 루트에서 실행합니다. A와 B는 대안입니다. C는 A·B 없이도 실행할 수 있습니다. 각 실행 전에 선택한 JSON을 `--check-nodes`로 확인하세요.

```powershell
$run = 'skills/total-comfy/run_workflow.py'

# A. 투명 PNG 한 장 → 초벌. SageAttention과 diso 대신 SDPA와 CPU 마칭 큐브를 사용합니다.
uv run --no-project --python 3.13 $run 3d-gen-vecshape.json --var "image=front.png" --var RemoveBackground=false --set 7.inputs.decoder_attention=sdpa --set 9.inputs.marching_cubes=cpu --out ./output/coarse

# B. 투명 PNG 네 장 → 초벌
$views = @('--var','front=front.png','--var','back=back.png','--var','left=left.png','--var','right=right.png')
uv run --no-project --python 3.13 $run 3d-gen-trellis2-mv-visualbruno.json @views --var RemoveBackground=false --out ./output/coarse

# C. 직접 조형하거나 검수한 GLB + 투명 PNG → 별도 정제본
uv run --no-project --python 3.13 $run 3d-refine-direct3d-v3-visualbruno.json --var "MeshPath=3d/part.glb" --var "image=front.png" --var RemoveBackground=false --var resolution=1024 --var SavePath=3d/part_detail --out ./output/refined
```

C의 GLB는 서버 `input/3d/part.glb`에 먼저 둡니다. 로컬 GLB는 자동 업로드되지 않습니다. 같은 서버에서 생성한 결과를 그대로 쓰려면 실제 파일명으로 `--var "MeshPath=3d/part_00001.glb [output]"`을 지정하세요. 4뷰 정제는 C에서 파일명을 `3d-refine-direct3d-v3-visualbruno-mv.json`으로 바꾸고 `--var "image=front.png"` 대신 B의 `@views`를 사용합니다.
