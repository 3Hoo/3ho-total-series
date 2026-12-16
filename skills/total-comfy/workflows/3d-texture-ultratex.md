# 3d-texture-ultratex

## 용도
리토폴로지와 UV까지 끝난 메시에 UltraTex로 PBR 텍스처(albedo, ORM)를 만들어 베이크합니다. 기본 6뷰에 45° 회전 4뷰를 더한 10뷰 구성입니다.
텍스처 출처는 `texture_source`로 고릅니다.

| texture_source | 루트 | 동작 |
|---|---|---|
| `auto` (기본) | all-in-one | UltraTex가 정면 참고 이미지만 보고 6뷰를 모두 그립니다. 뒤·옆·위·아래는 모델이 지어냅니다. |
| `sheet` | 시트 주입 | 컨셉 단계에서 만든 6방향 시트를 메시 실루엣에 맞춰 Pass 1의 출발점(`init_views`)으로 씁니다. 컨셉의 측면·후면 디자인을 유지할 때 씁니다. |
| `premade` | 기존 뷰 사용 | 저장된 albedo/MR 뷰로 Pass 1 생성을 건너뜁니다. 45° Pass 2 albedo 샘플러는 그대로 실행됩니다. |

## 입력 설명
| --var 키 | 의미 / 제약 |
|---|---|
| ReferenceImage | 정면 이미지 경로(로컬이면 자동 업로드). `sheet`에서는 시트의 정면 뷰 |
| MeshPath | 서버에서 접근 가능한 GLB/OBJ/PLY 경로. 자동 업로드하지 않음. 리토폴로지·UV가 끝난 로우폴리 |
| uv_mode | 메시 UV를 그대로 쓰는 `keep_existing`(기본). `comfy_gpu`/`xatlas`는 UV를 새로 펼침 |
| SavePath | UltraTexBake의 서버 저장 접두사 |
| texture_source | `auto` / `sheet` / `premade` (위 표) |
| SheetBack / SheetLeft / SheetRight / SheetTop / SheetBottom | `sheet` 전용. 시트의 나머지 5뷰 경로 |
| SheetGuideDenoise | `sheet` 전용, 기본 0.6. 낮을수록 시트에 가깝고, 높을수록 메시 형상에 맞춰 다시 칠함 |
| SheetKeep | `sheet` 전용, 기본 0. 1에 가까울수록 시트와 메시 실루엣이 겹치는 안쪽을 시트 그대로 고정(가장자리는 항상 다시 칠함) |
| PremadeAlbedoDir / PremadeMRDir | `premade` 전용. 서버 폴더. 같은 메시·Prep 설정으로 저장된 6장씩(front/right/back/left/top/bottom 정렬 순서) |

### 시트 규칙 (`sheet`)
- 6장 모두 필요합니다: front, back, left, right, top, bottom.
- left/right는 **에셋 자신의** 왼쪽/오른쪽 면입니다(Pixal3D 멀티뷰와 같은 규칙). left 뷰에서 에셋의 정면은 이미지 왼쪽을 향합니다.
- top은 위에서, bottom은 아래에서 본 모습이고, 둘 다 에셋 정면이 이미지 아래쪽을 향합니다.
- 같은 대상·같은 스케일, 직교 시점, 그림자와 하이라이트가 없는 플랫 albedo, 단색 배경. 배경은 BiRefNet으로 제거합니다.
- 메시가 같은 시트(측면 4장)에서 4뷰 생성 워크플로로 만들었을수록 실루엣이 잘 맞습니다.

`UltraTex Fit Sheet Views (3Ho)` 노드가 시트를 메시를 거쳐 UltraTex 카메라 뷰로 재투영합니다. UltraTex 카메라는 가까운 원근(FOV 약 35°)이고 시트는 직교라 2D 정렬로는 깊은 형상이 맞지 않기 때문입니다. 각 시트 뷰는 메시의 직교 투영 bbox를 시트 속 물체 bbox에 맞춰 배치하고, UltraTex 뷰의 각 픽셀은 해당 표면점을 가리지 않고 보는 시트 뷰들의 색을 정면도(cos⁴)로 섞습니다. 메시 1.5만 폴리(삼각형 2.8만)에 약 45초(CPU)가 걸립니다.
`Sheet fit check` 미리보기(빨간 선 = 메시 실루엣, 뷰마다 IoU 표기)로 확인합니다. IoU는 시트 속 물체와 메시 직교 실루엣의 겹침이고, 0.8 미만이면 시트와 메시가 어긋난 것입니다(gothic_statue + 사이버펑크 시트: 0.97~0.99).
albedo Pass 1만 시트를 따릅니다. MR은 정면 이미지로 생성하고, 45° Pass 2는 Pass 1 결과에서 이어집니다.

## 출력 설명
텍스처 GLB, 같은 stem의 `_albedo.png`, `_orm.png`. 중간 albedo/MR 뷰 PNG(`UltraTex_views/<날짜>/albedo|mr`)도 저장하며 `premade`로 재사용할 수 있습니다.
--out에는 최종 파일 외 중간 이미지와 미리보기도 내려옵니다. 같은 basename의 중간 출력은 실행기에서 덮어쓸 수 있으므로 원본 서버 폴더를 기준으로 재사용합니다.
UV 유지 여부, 실루엣, 이음새와 재질을 검증합니다.

## 실행 환경·주의사항
- 커스텀 노드: ComfyUI-UltraTex(최신 커밋 추적, `two_band` 베이크), `UltraTexFitViews3Ho`(3HoComfyCustomNodes), KJNodes, BiRefNet(core RemoveBackground).
- UltraTex 전용 LoRA 로더가 필요합니다. 일반 LoRA 로더로 대체하지 않습니다.
- 모델: FLUX.2 Klein **base** 9B, Qwen 3 8B encoder, flux2 VAE, UltraTex LoRA 2종과 decoder, BiRefNet.
- 메시는 Direct3D-V3에서 만들 필요가 없습니다. 현재 `auto`와 `sheet`는 9B **base** 세트를 사용합니다. GGUF Q4_0과 FP8/BF16은 같은 체크포인트의 다른 표현이지만 로더와 호환되는 경로로 바꿔야 합니다. FLUX.2 4B, distilled 9B, Qwen 등으로 LoRA만 유지한 채 교체하는 것은 지원하지 않습니다. [UltraTex 공식 FLUX.1-dev 경로](https://github.com/yiboz2001/UltraTex)는 별도 LoRA·인코더·VAE/디코더가 필요한 albedo 경로이며, 이 그래프의 MR 경로를 대체하지 않습니다.
- 외부에서 만든 뷰를 베이크할 수 있습니다. 임의 시트를 그대로 넣는 입력은 아니며, 이 메시의 UltraTex 카메라, 프레이밍, 해상도, 뷰 순서에 맞춘 albedo/MR이 필요합니다. 모델 **실행 없이** 6뷰만 베이크하려면 `premade`를 선택하고 `UltraTexBake`(#83)에서 `prep_2`와 `albedo_views_2`를 둘 다 분리한 뒤 Pass 2 미리보기(#82)를 음소거합니다. 생성 모델을 아예 설치하지 않는 환경에서는 생성 분기와 모델 로더를 뺀 Prep + Bake 전용 그래프를 사용합니다. 연결된 비활성 분기도 모델 파일 검증을 받을 수 있습니다.
- [FLUX.2 Klein base 9B 라이선스](https://huggingface.co/black-forest-labs/FLUX.2-klein-base-9B/blob/main/LICENSE.md)는 모델 실행 권한과 출력물 사용 권한을 구분합니다. 상업·프로덕션에서 모델을 실행하기 전 별도 허가 요건을 확인합니다.
- Pass 1, Render Views, Pass 2, Fit Sheet Views의 resolution을 같은 값으로 맞춥니다(기본 1024).
- 분기는 lazy입니다. `auto`에서는 시트 로더와 Fit 노드가 실행되지 않지만, 그래프 검증 때문에 시트 LoadImage 기본값(`example.png`)은 서버 input 폴더에 있어야 합니다.

## 실행 예시
Linux 서버(RTX 3090)에서 gothic_statue(1.5만 폴리, UV 있음) + P-H3 편집으로 만든 사이버펑크 6방향 시트로 실행했습니다.
- `auto`: 7분 44초. 정면은 컨셉을 따르지만 후면·측면·상하면의 컨셉 디자인(밑단 네온, 측면 트레일 라인)은 대부분 사라집니다.
- `sheet`(denoise 0.6, keep 0): 7분 57초. 시트 IoU 0.98~0.99, 6방향 모두 컨셉 디자인이 유지됩니다.
- 열린(한 면짜리) 표면은 앞면이 보이는 시트 뷰의 색을 받습니다. 이 석상의 로브 밑면처럼 경계가 열린 곳은 bottom 시트가 아니라 top 시트 색을 따릅니다(한 면에는 텍스처가 하나뿐).


all-in-one:
```powershell
uv run python "$skill/run_workflow.py" 3d-texture-ultratex.json `
  --var "ReferenceImage=./asset/concept/front.png" --var "MeshPath=<COMFYUI_INPUT_DIR>/asset_low_uv.glb" `
  --var texture_source=auto --var SavePath=UltraTex/asset --out ./asset/texture
```

시트 주입:
```powershell
uv run python "$skill/run_workflow.py" 3d-texture-ultratex.json `
  --var "MeshPath=<COMFYUI_INPUT_DIR>/asset_low_uv.glb" --var texture_source=sheet `
  --var "ReferenceImage=./asset/concept/front.png" --var "SheetBack=./asset/concept/back.png" `
  --var "SheetLeft=./asset/concept/left.png" --var "SheetRight=./asset/concept/right.png" `
  --var "SheetTop=./asset/concept/top.png" --var "SheetBottom=./asset/concept/bottom.png" `
  --var SheetGuideDenoise=0.6 --var SheetKeep=0 --var SavePath=UltraTex/asset --out ./asset/texture
```
