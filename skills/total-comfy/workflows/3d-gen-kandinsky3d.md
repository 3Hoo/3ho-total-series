# 3d-gen-kandinsky3d

## 용도

투명 배경 한 장에서 무텍스처 형상을 생성한다. 사용권과 실행 환경이 맞으면 단일뷰 초벌에 우선한다. 깊이를 보여 줄 때는 가림이 적은 사선부터 비교한다. 한 방향의 윤곽이 목표라면 그 방향을 쓴다. 모든 각도의 제작용 원화와 승인 절차는 그대로 필요하다. 여러 방향을 동시에 제약하려면 [TRELLIS.2 MV](3d-gen-trellis2-mv-visualbruno.md)를 쓴다.

## 입력 설명

- `--var image=part.png`: 피사체 하나와 투명 여백이 있는 8비트 RGBA PNG. `LoadImage`의 반전 마스크를 `JoinImageWithAlpha`로 복구하고 긴 변 길이의 정사각형에 원래 크기로 가운데 배치한다. 배경이 불투명하거나 마스크가 비면 사각 배경까지 생성하거나 노드가 별도 배경 제거 모델을 요청할 수 있다. 이 경로는 그런 입력을 지원하지 않는다.
- `--var seed=42`, `--var triangles=600000`(목표 상한, `0`은 별도 감면 생략). `--set 4.inputs.tokens=32768`, `--set 4.inputs.coarse_steps=20`, `--set 4.inputs.steps=10`, `--set 4.inputs.guidance_scale=3`이 기본이다. `tokens`는 해상도가 아니라 세부 형상 표본 수다.
- `--var SavePath=3d/part`, `--var ConditionPath=3d/condition`: 서로 다른 서버 저장 접두사. `--out`은 로컬 다운로드 폴더다.

## 출력 설명

`SaveGLB` #5는 형상, `SaveImage` #6은 모델이 실제로 본 RGB 이미지다. 긴 변과 폭의 비율·가림을 원화와 비교한다. `triangles=0`이어도 생성 노드 자체가 약 2천만 삼각형으로 제한할 수 있다. UV·텍스처·리그는 만들지 않는다. 감면 뒤 경계·중복 면·교차·떠 있는 조각을 다시 검사한다. [정투영 윤곽 보정](../../total-3d/modules/highpoly.md#profile-fit)은 출력 방향과 단위를 맞춘 뒤에만 쓴다.

## 실행 환경·주의사항

### 사용권

[노드 v1.0.1](https://github.com/visualbruno/ComfyUI-Kandinsky3D/tree/f0dbb2fe71e72cdcf47bfa5c33aa661663945e8f)와 [공식 geo](https://huggingface.co/ai-forever/Kandinsky3D-geo) 가중치는 Apache-2.0이다. [DINOv3 ViT-H/16+](https://huggingface.co/facebook/dinov3-vith16plus-pretrain-lvd1689m)는 Meta 별도 약관과 접근 승인, [CUDA 확장 등](https://github.com/visualbruno/ComfyUI-Kandinsky3D/blob/f0dbb2fe71e72cdcf47bfa5c33aa661663945e8f/THIRD_PARTY_NOTICES.md)은 개별 조건을 확인한다. 로컬 비교 성공은 상용 승인이나 재배포 허가가 아니다. 프로젝트 허용 범위를 벗어나면 채택하지 않는다.

### 지원 환경

공용 전체 설치와 별개다. 검증 조합은 Windows, Python 3.13, PyTorch 2.10.0+cu130, RTX 5070 Ti 16 GB, ComfyUI 0.48.0, INT8·디스크 오프로딩이다. 동봉 Linux 휠은 Python 3.13, PyTorch 2.11+cu128 전용이며 여기서는 미검증이다. 다른 ABI의 휠을 강제로 설치하지 않는다. 모델과 인코더는 약 16.8 GiB이며 32 GB RAM에서도 동시 작업을 피한다.

### 전용 설치

[전용 ComfyUI 환경](../install.md#1-공식-comfyui-설치)에서 `$skill`을 이 도구의 루트(상위 `total-comfy`), `$comfy`를 설치 루트, `$py`를 해당 Python으로 지정한다. `pip` 및 `hf auth login`을 준비한다. 아래는 새 전용 환경을 위한 설치 예시다. 기존 노드 폴더나 가중치를 덮어쓰지 않는다.

```powershell
$node = Join-Path $comfy 'custom_nodes/ComfyUI-Kandinsky3D'
$geo = Join-Path $comfy 'models/Kandinsky3D/Kandinsky3D-geo'
if ((Test-Path $node) -or (Test-Path $geo)) { throw 'Use a fresh isolated checkout' }
$PSNativeCommandUseErrorActionPreference = $true
$ErrorActionPreference = 'Stop'
git clone https://github.com/visualbruno/ComfyUI-Kandinsky3D.git $node
git -C $node checkout --detach f0dbb2fe71e72cdcf47bfa5c33aa661663945e8f
& $py -m pip install -r "$node/requirements.txt"
& $py "$node/install.py"
& $py -c 'import torch, flex_gemm, librope, igl, mapbox_earcut; print(torch.__version__)'
& $py -m pip check
hf download ai-forever/Kandinsky3D-geo --revision a01e741b3367179a23bef6a338518fc059aca212 --include '*.json' --include '*.safetensors' --local-dir $geo
hf download facebook/dinov3-vith16plus-pretrain-lvd1689m
```

### 무결성 검사와 서버 시작

DINOv3는 노드가 `main` 캐시를 검색하므로 공식 계정으로 먼저 받는다. [검증 리비전](https://huggingface.co/facebook/dinov3-vith16plus-pretrain-lvd1689m/tree/c807c9eeea853df70aec4069e6f56b28ddc82acc)과 캐시가 다르면 재검증한다. 아래 확인 후 **같은 셸에서** `$env:HF_HUB_OFFLINE='1'`로 서버를 시작한다. 공식 캐시가 없을 때 미러로 자동 전환하거나 추가 다운로드하지 않는다. 설치가 막히면 [TRELLIS.2 SV](3d-gen-trellis2-visualbruno.md)나 직접 조형을 별도 선택한다.

```powershell
& $py "$skill/verify_kandinsky3d.py" $geo
if ($LASTEXITCODE) { throw 'Check model revision and hashes' }
$env:HF_HUB_OFFLINE = '1'
& $py "$comfy/main.py" --disable-api-nodes --disable-all-custom-nodes --whitelist-custom-nodes ComfyUI-Kandinsky3D
```

## 실행 예시

[형상 명령](../references/shape-examples.md)과 같이 별도 터미널에서 실행한다. `NODE_TYPES_OK`만으로 성공을 판단하지 않는다.

```powershell
python "$skill/run_workflow.py" 3d-gen-kandinsky3d.json --check-nodes
python "$skill/run_workflow.py" 3d-gen-kandinsky3d.json --var image=part.png --var seed=51603 --timeout 1200 --out ./output/shape
```
