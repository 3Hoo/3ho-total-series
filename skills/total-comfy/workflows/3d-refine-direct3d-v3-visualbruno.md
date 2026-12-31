# 3d-refine-direct3d-v3-visualbruno

## 용도
`visualbruno/ComfyUI-Direct3D-V3` 커스텀 노드로 Blender 직접 조형·외부·생성 GLB를 받아 생성형 정제를 별도로 비교할 때 쓰는 단일뷰 경로입니다. 일반 복구·전사는 [하이폴리 도구](../../total-3d/modules/highpoly.md)를 우선합니다. 확장을 사용할 수 없으면 [공식 내장 경로](3d-refine-direct3d-v3.md)를 선택합니다. 기본 해상도를 `1024`(`512 → 1024` 독립 출력)로 두어 16 GB VRAM에서 먼저 시험하고, 필요 시 `resolution=1536`을 명시적으로 선택할 수 있습니다.

## 입력 설명
- `MeshPath`: 참조 카메라와 방향·자세가 일치하는 초벌 GLB(+Z 정면, +Y 위). 로컬 메시는 자동 업로드되지 않으므로 서버 `ComfyUI/input/3d/` 또는 같은 서버 출력(`3d/파일명.glb [output]`)을 지정합니다.
- `image`: 같은 방향의 정면 이미지.
- `RemoveBackground`: `true`(기본)면 코어 BiRefNet으로 배경 제거, `false`면 투명 PNG 알파 채널(`InvertMask`로 전경=1 변환)을 사용합니다. 전경 마스크를 전달해 노드 내부의 배경 제거 모델 다운로드를 피합니다. 입력 알파가 유효한지 확인하세요.
- `resolution`: 최종 출력 해상도(`512` / `1024` / `1536`, 기본 `1024`). 지연 평가 `ComfySwitchNode`로 선택된 분기만 실행하며, `1024` 선택 시 `1536` 체크포인트는 디스크에서 읽지도 않습니다.
- `seed`: 샘플링 시드(기본 `2026`).
- `steps`: 단계당 스텝 수(기본 `15`).
- `guidance_scale`: CFG 강도(기본 `4.0`).
- `target_faces`: 최종 삼각형 감면 목표(기본 `2000000`, `0`이면 전체 유지, 0보다 크면 최소 `10000`).
- `max_tokens`: 단계별 최대 sparse voxel 패치 수(기본 `150000`; 16 GB VRAM에서 `1536` OOM이 나면 낮춰 시험).
- `SavePath`: 출력 저장 접두사.

## 출력 설명
`Save3DAdvanced` #900. `Direct3DV3RefineMesh` → `MeshToFile3D`로 정제된 형상용 GLB 1개를 저장합니다. 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
- Linux는 `install_nodes`가 `ComfyUI-Direct3D-V3`를 자동 설치합니다([휠·빌드 구분](../references/uv-3d.md#linux-builds)). Windows는 [별도 설치](../references/uv-3d.md)가 필요합니다. `COMFY_URL` 또는 `--url`로 해당 노드를 설치한 서버를 지정하세요.
- **노드·모델:** `nodes.txt`의 Linux 목록에만 포함되며, 전용 모델은 `models.txt`에 없습니다. `visualbruno/ComfyUI-Direct3D-V3`의 지오메트리 전용 커밋 `e83a652b2301052b7113f83fd037c57f883fed78`과 텍스처 노드가 추가된 `18f04d8f` 모두에서 `Direct3DV3ModelLoader`·`Direct3DV3RefineMesh` 스키마가 동일합니다.
- **CUDA 확장 ABI:** `e83a652b`는 `fillhole_cpp`·`cudavoxelize` 2종(`18f04d8f`는 `direct3d_texture_voxelization` + `nvdiffrast`/`xatlas` 추가)을 요구합니다. 업스트림 프리빌드 휠은 Windows `cp313` (`torch2.10.cu130` / `torch2.11.cu128`) 및 Linux `cp313` (`torch2.11.cu128`)만 포함하므로, 다른 Python/Torch/CUDA 조합에서는 호환 휠 또는 소스 빌드가 필요합니다(OS·ABI 불일치 휠 설치 금지).
- **오프라인 모델 배치·라이선스:** `models/direct3d_v3/Direct3D-V3-1.1-INT8/`에 `visualbruno/Direct3D-V3-1.1-int8`(MIT)의 `config.json`·`model_index.json`·`shape_transformers_512/`·`shape_transformers_1024/`(1536 실행 시 `shape_transformers_1536/` 추가)를 두고, 로컬 `image_encoder/`(`visualbruno/dinov3-vith16plus-pretrain-lvd1689m`, Meta DINOv3 License)를 배치해 `model_index.json`의 `"image_encoder": "./image_encoder"`로 지정하면 런타임 HF 다운로드 없이 실행됩니다.

## 실행 예시
```powershell
# 16 GB VRAM 기본: 512 → 1024 독립 출력
uv run python "$skill/run_workflow.py" 3d-refine-direct3d-v3-visualbruno.json `
  --var "image=front.png" --var "MeshPath=3d/asset.glb [output]" `
  --var "SavePath=3d/asset_d3d_vb_1024" --out ./output/review

# 1536 명시 선택 (max_tokens 조절 가능)
uv run python "$skill/run_workflow.py" 3d-refine-direct3d-v3-visualbruno.json `
  --var "image=front.png" --var "MeshPath=3d/asset.glb [output]" `
  --var resolution=1536 --var max_tokens=120000 `
  --var "SavePath=3d/asset_d3d_vb_1536" --out ./output/review
```
노드 등록과 추론 성공은 다릅니다. [환경별 검증 범위](../references/validation.md#cuda-13-runtime)를 확인하세요.
