# ComfyUI 설치 · Windows / Linux

**[작업 경로](samples.md)를 먼저 고르고 필요한 항목만 설치하세요.** 이미지 편집은 P-H3, 본제작 3D 생성 초벌은 TRELLIS.2 visualbruno가 기본입니다. TRELLIS.2는 1단계 후 [전용 확장 설치](references/uv-3d.md)를 따르고 4단계로 돌아오세요. 아래 2·3·5단계 예시는 P-H3 기준입니다. 기존 설치는 경로를 지정한 뒤 노드와 모델부터 확인하세요.

[1. 환경](#1-공식-comfyui-설치) → [2. 노드](#2-노드-설치) → [3. 모델](#3-모델-설치) → [4. 실행](#4-서버-실행) → [5. 확인](#5-설치-확인) · [다른 워크플로](#워크플로별-설치표)

| 원하는 작업 | 노드 `-Only` | 모델 `-Only` | 모델 용량 |
|---|---|---|---:|
| [이미지 편집 · P-H3](workflows/image-edit-ph3.md) | `ComfyUI-Easy-Use` | `p-h3` | 35.3 GiB |
| 3D 생성 초벌 · TRELLIS.2 [SV](workflows/3d-gen-trellis2-visualbruno.md) / [MV](workflows/3d-gen-trellis2-mv-visualbruno.md) | [별도 확장](references/uv-3d.md) | `highpoly`에 DINOv3 포함 · TRELLIS.2 본체 별도 | 구성별 상이 |
| 빠른 형태 탐색 · VecShape | `ComfyUI-VecShape` | `vecshape` | 6.58 GiB |
| [생성형 정제 비교 · Direct3D](workflows/3d-refine-direct3d-v3-visualbruno.md) | [별도 확장](references/uv-3d.md#windows-extension-matrix) | 전용 512·1024 + 인코더 | 해상도별 상이 |
| 생성형 정제 비교 · 내장 호환 경로 | 내장, 2단계 생략 | `direct3d-v3` | 6.81 GiB |
| 이미지 편집 대안 · Qwen | `ComfyUI-Easy-Use` | `qwen` | 39.03 GiB |
| 영상 생성 · MiniMax H3 | `ComfyUI-Easy-Use` | `video` | 39.14 GiB |

> **노드**는 실행 코드, **모델**은 가중치입니다. 워크플로 JSON을 복사해도 둘은 설치되지 않습니다. 두 설치 명령 모두 `-Only`를 빼면 전체 목록이 대상입니다. Windows의 전체 노드 목록에는 cu128 전용 설치 절차가 포함됩니다.

## 1. 공식 ComfyUI 설치

원격 Linux 컨테이너는 [전용 스크립트](#linux-container)로 한 번에 설치합니다. Windows와 일반 Linux·WSL2는 리포지토리 루트에서 [PowerShell 7](https://learn.microsoft.com/powershell/scripting/install/install-powershell)(`pwsh`)을 열고 실행합니다. Windows 기본 PowerShell 5.1과 다릅니다.

**준비물:** Git, [uv](https://docs.astral.sh/uv/getting-started/installation/), curl, NVIDIA 드라이버 R580 이상(Linux는 그 미만이면 cu128로 설치). WSL2에서는 Windows 호스트 드라이버를 사용하세요. `uv pip install --help | Select-String cu130`에 결과가 없으면 uv를 업데이트합니다.

**경로 지정 · 공통**

```powershell
$skill = 'skills/total-comfy'
$comfy = '.local/ComfyUI'
$models = '.local/models'
```

기존 환경이라면 `$comfy`는 `main.py`가 있는 폴더, `$models`는 `diffusion_models/` 등이 들어 있는 모델 루트로 바꾸세요.

**신규 설치만 실행** · `$comfy`는 아직 없는 폴더여야 합니다. [setup_uv.py](setup_uv.py)가 Python 3.13과 Torch(Windows 2.10 / Linux 2.11)를 설치하고 GPU 연산을 확인합니다.

```powershell
uv run --no-project --python 3.13 "$skill/setup_uv.py" $comfy
```

## 2. 노드 설치

서버를 중지하고 같은 터미널에서 진행합니다. 첫 줄은 [nodes.txt](nodes.txt)에서 선택한 저장소·버전·설치 명령을 보여줍니다. 내용을 확인한 뒤 둘째 줄로 설치하세요.

```powershell
pwsh "$skill/install_nodes.ps1" -ComfyUI $comfy -Only ComfyUI-Easy-Use -DryRun
pwsh "$skill/install_nodes.ps1" -ComfyUI $comfy -Only ComfyUI-Easy-Use
```

성공하면 `custom_nodes/ComfyUI-Easy-Use/`가 생기고 마지막에 `pip check`가 실행됩니다. 같은 이름의 폴더를 ZIP으로 이미 설치했다면 덮어쓰지 말고 5단계에서 노드가 인식되는지 먼저 확인하세요.

## 3. 모델 설치

첫 줄에서 [models.txt](models.txt)의 파일별 상태와 `to download/move` 용량을 확인하세요. `exists`는 재사용, `download`는 다운로드, `move`는 기존 파일을 `$models`로 **이동**한다는 뜻입니다. 모델을 ComfyUI 안에 그대로 두려면 `$models = "$comfy/models"`로 지정하고 미리보기를 다시 실행하세요.

```powershell
pwsh "$skill/install_models.ps1" -ComfyUI $comfy -ModelsDir $models -Only p-h3 -DryRun
pwsh "$skill/install_models.ps1" -ComfyUI $comfy -ModelsDir $models -Only p-h3
```

별도 모델 루트를 쓰면 설치기가 `extra_model_paths.yaml`에 검색 경로를 추가합니다. 이후에도 **같은 `$models`**를 사용하세요.

- 빠른 탐색용 VecShape를 선택했다면 2단계는 `-Only ComfyUI-VecShape`, 3단계는 `-Only vecshape`입니다. VecShape INT8, DINOv2-L, BiRefNet을 받으며 별도 모델 루트에는 `models/VecShape_int8`과 `models/facebook` 연결이 필요합니다. 내장 정제까지 비교할 때만 3단계 두 줄 모두 `-Only 'vecshape,direct3d-v3'`로 변경합니다. 공유 파일을 제외한 합계는 약 **12.57 GiB**입니다.
- `skip (gated: set HF_TOKEN)`이면 해당 모델의 접근 승인을 받고 `$env:HF_TOKEN = Read-Host -MaskInput`으로 읽기용 토큰을 입력한 뒤 다시 실행합니다. 완료 후 `Remove-Item Env:HF_TOKEN`으로 해제하세요. `-Only`는 `-Delete`, `-Skip`과 함께 쓸 수 없습니다.

## 4. 서버 실행

첫 줄은 브라우저용 워크플로를 복사합니다. 같은 이름의 UI 파일을 교체하므로 개인 수정본은 다른 이름으로 저장하세요. CLI만 쓰면 둘째 줄만 실행합니다.

```powershell
pwsh "$skill/install_workflows.ps1" -ComfyUI $comfy
pwsh "$skill/start_comfy.ps1" -ComfyDir $comfy --disable-auto-launch
```

[ComfyUI 열기](http://127.0.0.1:8188) · 서버 터미널은 열어 두세요.

## 5. 설치 확인

리포지토리 루트에서 **새 터미널**을 열고 설치한 경로만 확인합니다. `NODE_TYPES_OK`는 노드 등록만 뜻합니다. P-H3는 [편집 예시](references/runner.md), TRELLIS.2와 VecShape는 [3D 실행 예시](references/shape-examples.md)로 실제 입력까지 확인하세요.

```powershell
$workflow = 'image-edit-ph3.json'  # 다른 작업이면 선택한 JSON으로 교체
uv run --no-project --python 3.13 skills/total-comfy/run_workflow.py $workflow --check-nodes
```

## 워크플로별 설치표

[3D 형상 경로](samples.md#3d-형상-경로)에서 초벌 생성과 형상 정제를 따로 고르세요. 기존 GLB의 [복구·전사](../total-3d/modules/highpoly.md)에는 ComfyUI가 필요 없습니다. 내장 Direct3D 가중치는 visualbruno 전용 모델 폴더를 대신하지 않습니다.

2단계에는 **노드 폴더명**, 3단계에는 **모델 그룹명**을 넣습니다. 여러 이름은 쉼표로 연결해 작은따옴표로 감싸세요. `별도 설치`는 일반 설치 명령 대신 링크의 확장 절차를 따릅니다. 단, Linux에서는 이 항목들도 2단계 전체 설치(`-Only` 없이)에 포함됩니다.

| 작업 | 노드 `-Only` 또는 별도 설치 | 모델 `-Only` |
|---|---|---|
| [TRELLIS.2 SV](workflows/3d-gen-trellis2-visualbruno.md) · [MV](workflows/3d-gen-trellis2-mv-visualbruno.md) | [별도 설치](references/uv-3d.md) | `highpoly`에 DINOv3 포함 · TRELLIS.2 본체 별도 |
| [VecShape](workflows/3d-gen-vecshape.md) · 빠른 탐색 | `ComfyUI-VecShape` | `vecshape` |
| [Direct3D 내장](workflows/3d-refine-direct3d-v3.md) | 내장 | `direct3d-v3` |
| [Pixal3D 내장](workflows/3d-gen-pixal3d.md) | 내장 · 상용 작업은 MoGe 대신 수동 FOV 사용 | `highpoly` (MoGe 포함) |
| [Direct3D visualbruno](workflows/3d-refine-direct3d-v3-visualbruno.md) | [별도 설치](references/uv-3d.md) | 전용 모델 폴더 필요 · 내장용과 다름 |
| 연구용 [Hi3D](workflows/3d-refine-hi3d.md) | [별도 설치](references/uv-3d.md) · 약관 확인 | `hi3d` |
| [UltraTex](workflows/3d-texture-ultratex.md) | `ComfyUI-UltraTex,ComfyUI-KJNodes,3HoComfyCustomNodes` | `basic-texture` |
| [HairDeck](workflows/3d-hair-hairdeck.md) | `ComfyUI-HairDeck` | `hairdeck` · 노드 먼저 설치 |
| [SkinTokens](workflows/3d-rig-skintokens.md) | `ComfyUI-SkinTokens` · [주의사항](references/install-tools.md#skintokens) | `rigging` |
| [SQuadGen](workflows/3d-retopo-squadgen.md) | `3HoComfyCustomNodes` + SkinTokens | `retopology` |
| [MoCapAnything](workflows/3d-animate-mocapanything.md) | `3HoComfyCustomNodes` | `animating` |
| P-H3 · Qwen · MiniMax H3 | `ComfyUI-Easy-Use` | 각각 `p-h3` · `qwen` · `video` |
| MOSS · Krea2 | `ComfyUI-Easy-Use,3HoComfyCustomNodes` | 각각 `moss` · `krea2` |
| SnapRef | `ComfyUI-Easy-Use,3HoComfyCustomNodes,ComfyUI-SnapRef-Moss/_upstream` | `moss-snapref` |
| 픽셀 아트 | `ComfyUI-Easy-Use,ComfyUI-SpriteFusion-PixelSnapper,ComfyUI-PixelArt-Unfaker` | `pixel-art` |
| 영상 후처리 | `ComfyUI-Easy-Use,ComfyUI-KJNodes,3HoComfyCustomNodes` | `video-postprocess` |
| [긴 영상·3D 가이드·소리 생성](references/long-video.md) | `ComfyUI-KJNodes,3HoComfyCustomNodes` | H3: `video,video-long`(성인용 `video-h3-adult` 추가) · Wan: `wan22-svi`, `wan22-vace` |
| 4뷰 시트 분할 · 메모리 정리 | 각각 `3HoComfyCustomNodes` · `ComfyUI-Memory-Cleaner` | 없음 |

`3HoComfyCustomNodes`는 [SQuadGen과 MoCapAnything 전용 환경](references/install-tools.md#auto-installed-runtimes)도 설치합니다. C++ 컴파일러와 Blender 요구사항을 먼저 확인하세요. [전체 모델 용량과 설치 옵션](references/install-tools.md#model-catalog)

## Linux container

원격 GPU 컨테이너(Kubeflow·Jupyter 등)에서는 1~4단계 대신 아래 스크립트를 순서대로 실행합니다. PowerShell, uv, CUDA Toolkit, Blender, ComfyUI를 모두 영구 볼륨 `$ROOT`에 설치하므로 미리 준비할 것은 `nvidia-smi`, `sudo`, `apt-get`, `g++`뿐입니다. 이 저장소도 영구 볼륨에 두세요.

```bash
export ROOT=/data1                      # 영구 볼륨 경로
cd <저장소>/skills/total-comfy/linux
bash setup_once.sh                      # 도구 + ComfyUI. 볼륨마다 한 번
bash install_nodes.sh                   # nodes.txt의 Linux 노드 전체
bash install_models.sh -Only p-h3       # 필요한 모델 그룹만. 먼저 -DryRun으로 용량 확인
bash install_workflows.sh
bash start_comfy.sh --bg                # 종료: --stop, 로그: $ROOT/logs/comfyui.log
```

`setup_once.sh`는 NVIDIA 드라이버를 보고 CUDA 빌드를 고릅니다. 두 경우 모두 Python 3.13과 Torch 2.11입니다.

| `nvidia-smi` 드라이버 | Torch | 차이 |
|---|---|---|
| 580 이상 | `2.11.0+cu130` | TRELLIS.2 확장은 배포 휠 사용, Direct3D-V3 확장은 빌드 |
| 580 미만 | `2.11.0+cu128` | TRELLIS.2 확장은 빌드, Direct3D-V3 확장은 배포 휠 사용. INT8 가속 라이브러리(comfy-kitchen)도 cu128용으로 빌드 |

드라이버는 호스트가 정하므로 컨테이너 안에서 올릴 수 없습니다. 새 Pod에서는 `source init.sh`로 경로와 apt 패키지를 복구합니다. 원격 접속은 포트를 공개하지 말고 `ssh -L 8188:127.0.0.1:8188 <host>`를 사용하세요. [스크립트 상세와 점검 명령](references/install-tools.md#linux-container-scripts)

### 기존 Linux 설치를 새 Torch로 옮기기

`setup_once.sh`는 이미 있는 `$ROOT/ComfyUI`의 Python과 Torch를 바꾸지 않습니다. 옮기려면 서버를 멈추고 기존 폴더의 이름을 바꾼 뒤 다시 설치합니다.

```bash
bash start_comfy.sh --stop
mv "$ROOT/ComfyUI" "$ROOT/ComfyUI-old"
bash setup_once.sh && bash install_nodes.sh
cp -a "$ROOT/ComfyUI-old/"{input,output,user} "$ROOT/ComfyUI/"
bash install_models.sh -Only p-h3       # 쓰던 모델 그룹. 새 폴더에 모델 경로를 등록
bash install_workflows.sh
```

`$ROOT/models`의 모델은 다시 받지 않습니다. `ComfyUI-old/models`에 직접 넣은 모델은 `$ROOT/models`로 옮기세요. 되돌리려면 새 폴더를 치우고 이름을 원래대로 바꾼 뒤 `setup_once.sh`를 다시 실행해 CUDA Toolkit을 맞춥니다. 새 환경을 확인한 다음 `ComfyUI-old`를 지우세요.

## 업데이트

노드나 모델 추가는 2~3단계에서 필요한 항목만 다시 지정하고 서버를 재시작하세요. ComfyUI·Torch 버전을 바꿀 때는 새 폴더에 설치하고 모델 루트를 재사용합니다. 고정 버전을 바꾸는 Manager의 **Update All**은 사용하지 마세요.
