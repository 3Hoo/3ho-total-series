# 3d-retopo-squadgen

## 용도
삼각형 메시(하이폴리, AI 생성 메시)를 쿼드 메시로 리토폴로지합니다. 현재 방식은 SQuadGen 하나입니다.

SQuadGen(Microsoft, MIT)은 형상 위에 **단순한 쿼드 레이아웃**을 예측하는 디퓨전 모델이고, QuadTools가 그 레이아웃에서 쿼드 메시를 추출합니다.
**단순하고 깨끗한 Lowpoly 단일 파트 형상**(소품, 하드서피스 블록, 단순 유기체)에 씁니다.
노이즈·디테일이 많은 메시, 논매니폴드, 변형되는 캐릭터처럼 엣지 플로우를 직접 지정해야 하는 메시에는 맞지 않습니다. 그런 경우 [리토폴로지](../../../recipes/3d/retopology.md)에서 수동 패치 편집 등 다른 경로를 선택합니다.

UV는 만들지 않습니다. 결과 쿼드 메시는 Blender에서 언랩합니다.

## 입력 설명
**메시 입력은 `--var MeshPath=<서버 경로>`로 지정**(SkinTokensLoadMesh #13). 서버의 절대 경로 또는 `ComfyUI/input` 기준 상대 경로를 받습니다. `ComfyUI/output`의 파일은 `--set "10.inputs.mesh_path=<output 기준 경로>"`로 직접 지정합니다. GLB/OBJ/PLY 등 trimesh가 읽는 형식 및 FBX를 지원.

| --var 키 | 의미 / 제약 |
|---|---|
| SavePath | `ComfyUI/output` 아래 저장 접두사. 기본 `3d/retopo/mesh`. 같은 접두사는 덮어씀 |
| Subdivisions | 쿼드 밀도. 0 = 레이아웃 그대로(수십 개), 1 올릴 때마다 쿼드 수 ×4. 기본 2 |
| Seed | 샘플링 시드. 기본 0 |
| Candidates | 뽑을 레이아웃 수(시드 = Seed, Seed+1, …). 기본 1. 루프 단순도(FratioN+EratioN)가 가장 높은 하나만 저장. 시간은 개수에 비례 |

### 삼각형 수 맞추기
- 결과 삼각형 수 = 쿼드 수 × 2(엔진 임포트 시 삼각화 기준).
- 쿼드 수 ≈ 레이아웃 쿼드 수 × 4^`Subdivisions`. 레이아웃 쿼드 수는 형상마다 수십~수백이라 미리 알 수 없음. 예산이 빠듯하면 `Subdivisions=0`으로 한 번 돌려 `report`의 면 수를 보고 단계를 정한다.
- 4배 단위라 정확한 목표치는 맞출 수 없음. 예산을 넘지 않는 가장 큰 단계를 고르고, 실루엣이 무너지면 한 단계씩 올릴 것.
- 참고 규모: 입력이 약 3만 삼각형 저폴리일 때 `Subdivisions=2`에서 수천 쿼드(삼각형 약 0.7만~1.5만).

고급 설정은 `--set 10.inputs.<key>=<value>`:
- `resolution`: 잠재 토큰 수 `8192`(기본) / `4096`(VRAM 절약).
- `mix_precision`: `true`면 bfloat16 autocast(VRAM 절약).
- `latent_smoothing`, `smooth_iters`(15), `feature_angle`(150), `threshold`(0.1), `ringsize`(8), `div`(0): QuadExtraction 옵션. 추출이 실패하면 `threshold=0.2 ringsize=4 div=1`을 시도합니다(QuadTools README 권장값). 결과는 이 값들에 민감합니다.

FBX는 Blender 4.x/5.x(`PATH` 또는 `SQUADGEN_BLENDER_PATH`)로 자동 변환됨. 메시 오브젝트의 월드 변환을 반영하고 삼각화하므로 주의. FBX 결과 PLY는 Blender에서 임포트한 장면의 Z-up 좌표.

입력 메시는 하나의 메시로 합쳐지고 UV 심·하드 노멀로 갈라진 정점은 병합됩니다. 임시 입력과 추출용 리메시에서 중복·퇴화 면을 제거하고 면 방향을 정리한 뒤, QuadTools와 동일한 directed-edge 규칙으로 충돌 면을 제외합니다. 추론 질의점은 정리된 PLY의 면 순서 그대로 생성해 추론·추출의 면 대응을 유지합니다. 원본 파일은 수정하지 않으며 제거된 면 수는 콘솔에 출력합니다. 논매니폴드 메시에는 구멍이 남을 수 있으므로 결과 확인이 필요합니다. 여러 파츠가 든 파일은 파츠별로 나눠 실행합니다.

## 출력 설명
- `<SavePath>_quad.ply`: **최종 결과.** 쿼드 메시. `--out`으로 내려받습니다.
- `<SavePath>_layout.glb`: 입력 메시에 예측 레이아웃을 정점 색상으로 입힌 확인용 메시. UV 텍스처가 아니며 xatlas UV 전개를 실행하지 않습니다. 이 미리보기 표현은 모델 조건과 쿼드 추출 필드에 영향을 주지 않습니다.
- 노드의 `report` 출력(PreviewAny #11): 후보별 정점·면 수, `FratioN`/`EratioN`(0~1, 높을수록 루프가 단순), 비정규 정점 수.

좌표는 입력 파일 그대로입니다. **GLB(Y-up)에서 만든 PLY는 Blender에서 `bpy.ops.wm.ply_import(filepath=..., forward_axis="NEGATIVE_Z", up_axis="Y")`로 가져와야 Blender의 glTF 임포트 결과와 겹칩니다.** 기본 옵션으로 가져오면 90° 누워 있습니다.
레이아웃 GLB도 입력 좌표를 그대로 씁니다. PLY/OBJ(Z-up) 입력이면 Blender의 glTF 임포트에서 90° 돌아가 보입니다(확인용이라 무해).

노드는 PLY가 읽히고 비어 있지 않으며 좌표가 유한하고 모든 면이 서로 다른 유효 정점 4개로 구성됐는지 검사합니다. QuadTools가 종료 코드 0으로 남긴 비매니폴드·혼합 다각형 중간 결과도 실패 후보로 처리합니다. 유효 후보가 없으면 워크플로가 오류로 끝납니다. 원본과 겹치는지와 실루엣 보존은 Blender에서 별도로 확인합니다.

## 실행 환경·주의사항
- 커스텀 노드: `3Hoo/3HoComfyCustomNodes`의 `SQuadGenRetopology3Ho`, 결과 미리보기 #14용 `ComfyUI-SkinTokens`의 `SkinTokensRigPreviewer`.
- **별도 런타임 필요.** SQuadGen은 torch 2.9.1을 요구해 ComfyUI python(torch 2.8.0+cu128)에 설치하지 않습니다. `comfy_3ho_retopo/install_squadgen.py`가 격리 venv와 QuadTools 빌드를 만들고, 노드는 그 venv를 subprocess로 실행합니다. 위치는 `SQUADGEN_HOME`(기본 `comfy_3ho_retopo/.squadgen`).
- 모델: `models/squadgen/sqvae_geomae.safetensors`, `sqdiffuse.safetensors`(합계 3.8 GiB).
- VRAM: 가중치만 약 4.1 GB. 실행 전에 ComfyUI가 잡고 있는 모델을 내립니다.
- 유료 API 없음. 공식 지원은 Linux이며 Windows는 이 스킬에서 따로 검증한 구성입니다(install.md).
- 모델 카드는 연구·실험용으로 공개되었다고 밝힙니다. 결과에는 토폴로지 오류나 추출 아티팩트가 있을 수 있으니 사람이 확인합니다.

## 검증 상태
[validation.md](../references/validation.md)의 Retopology 항목 참고.

## 실행 예시
```powershell
$skill = "skills/total-comfy"
uv run python "$skill/run_workflow.py" 3d-retopo-squadgen.json `
  --var MeshPath=3d/object_00001_.glb --var SavePath=3d/retopo/object `
  --var Subdivisions=2 --var Candidates=2 `
  --timeout 1800 --out ./output/retopo
```
VRAM 절약 설정:
```powershell
uv run python "$skill/run_workflow.py" 3d-retopo-squadgen.json --var MeshPath=3d/object.ply `
  --set 10.inputs.resolution=4096 --set 10.inputs.mix_precision=true --timeout 1800 --out ./output/retopo
```
