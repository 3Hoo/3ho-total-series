# 3D 형상 워크플로 실행 예시

[설치](../install.md) 후 저장소 루트에서 실행합니다. [카탈로그](../samples.md#3d-형상-경로)에서 목적에 맞는 명령 하나를 고르고, 실행 전에 같은 JSON을 `--check-nodes`로 확인하세요. 아래 이미지는 모두 투명 배경 RGBA PNG입니다.

```powershell
$run = 'skills/total-comfy/run_workflow.py'
```

## 단일뷰 기본 · Kandinsky3D

[격리 설치와 사용 조건](../workflows/3d-gen-kandinsky3d.md)을 확인합니다. 투명 여백이 있는 원본 RGBA 한 장을 넣습니다. 아래 GLB와 조건 PNG를 함께 확인합니다.

```powershell
uv run --no-project --python 3.13 $run 3d-gen-kandinsky3d.json `
  --var "image=part.png" --var seed=51603 --var SavePath=3d/part --var ConditionPath=3d/input `
  --timeout 1200 --out ./output/shape
```

## 4뷰 기본 · TRELLIS.2 visualbruno

**한 장(SV) 비교** · 단일뷰 대안이 필요할 때만 사용합니다.

```powershell
uv run --no-project --python 3.13 $run 3d-gen-trellis2-visualbruno.json `
  --var "image=front.png" --var RemoveBackground=false --var SavePath=3d/part_sv --out ./output/sv
```

**정렬된 4뷰(MV)** · 폭과 뒷면까지 지정할 때 사용합니다. 측면만 커지면 [뷰별 배율 보존](../workflows/3d-gen-trellis2-mv-visualbruno.md#뷰별-배율-보존)을 적용하세요.

```powershell
$imageArgs = @('--var','front=front.png','--var','back=back.png','--var','left=left.png','--var','right=right.png')
uv run --no-project --python 3.13 $run 3d-gen-trellis2-mv-visualbruno.json @imageArgs `
  --var RemoveBackground=false --var SavePath=3d/part_mv --timeout 2400 --out ./output/mv
```

## 대안과 별도 비교

**생성형 정제 비교 · Direct3D-V3** · 기존 GLB는 [코드 기반 복구·전사](../../total-3d/modules/highpoly.md)를 우선합니다. 별도 정제본이 필요할 때만 실행하세요. 직접 조형한 GLB도 받으므로 위 생성기를 먼저 실행할 필요가 없습니다.

```powershell
uv run --no-project --python 3.13 $run 3d-refine-direct3d-v3-visualbruno.json --var "MeshPath=3d/part.glb" --var "image=front.png" --var RemoveBackground=false --var resolution=1024 --var SavePath=3d/part_detail --out ./output/refined
```

GLB는 서버 `input/3d/part.glb`에 먼저 둡니다. 로컬 GLB는 자동 업로드되지 않습니다. 같은 서버의 출력은 실제 파일명으로 `--var "MeshPath=3d/part_00001.glb [output]"`을 지정하세요. 4뷰 정제는 파일명을 `3d-refine-direct3d-v3-visualbruno-mv.json`으로 바꾸고 `--var "image=front.png"` 대신 위의 `@imageArgs`만 사용합니다. TRELLIS.2 전용 여백 설정은 전달하지 않습니다.
