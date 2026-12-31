# 3d-refine-direct3d-v3-visualbruno-mv

## 용도
`visualbruno/ComfyUI-Direct3D-V3` 커스텀 노드의 `Direct3DV3RefineMeshMultiview`로 4뷰(`front`, `back`, `left`, `right`) 형상 정제를 수행하는 워크플로. Blender 직접 조형·외부·생성 GLB와 정렬된 4뷰로 생성형 정제를 별도 비교할 때만 사용합니다. 일반 복구·전사는 [하이폴리 도구](../../total-3d/modules/highpoly.md)를 우선합니다. 확장을 사용할 수 없으면 [공식 내장 경로](3d-refine-direct3d-v3-mv.md)를 선택합니다. 기본 해상도는 `1024`(`512 → 1024`)이며 `resolution=1536`을 별도로 선택할 수 있습니다.

## 입력 설명
- `MeshPath`: 로컬 파일은 자동 업로드되지 않습니다. 네 참조 이미지와 방향·자세가 일치하는 초벌 GLB(+Z 정면, +Y 위).
- `front`, `back`, `left`, `right`: 메시와 정렬된 4뷰(좌우는 캐릭터 기준 `left=+X`, `right=-X`).
- `RemoveBackground`: `true`(기본)면 코어 BiRefNet으로 4뷰 배경 제거, `false`면 네 투명 PNG의 알파 채널(`InvertMask`)을 사용합니다.
- `resolution`: `512` / `1024` / `1536` (기본 `1024`; 지연 평가 `ComfySwitchNode`로 선택된 분기만 실행).
- `seed`: 샘플링 시드(기본 `2026`).
- `steps`: 단계당 스텝 수(기본 `15`).
- `guidance_scale`: CFG 강도(기본 `4.0`).
- `target_faces`: 최종 삼각형 감면 목표(기본 `2000000`, `0`이면 전체 유지).
- `max_tokens`: 단계별 최대 sparse voxel 패치 수(기본 `150000`).
- `view_sharpness`: 뷰 전환 선명도(기본 `2.0`, 범위 `0.5`–`16.0`).
- `SavePath`: 출력 저장 접두사.

## 출력 설명
`Save3DAdvanced` #900. `Direct3DV3RefineMeshMultiview` → `MeshToFile3D`로 정제된 형상용 GLB 1개를 저장합니다. 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
- Linux는 `install_nodes`가 `ComfyUI-Direct3D-V3`를 자동 설치합니다([휠·빌드 구분](../references/uv-3d.md#linux-builds)). Windows는 [별도 설치](../references/uv-3d.md)가 필요합니다. `COMFY_URL` 또는 `--url`로 해당 노드를 설치한 서버를 지정하세요.
- **노드·모델:** `nodes.txt`의 Linux 목록에만 포함되며, 전용 모델은 `models.txt`에 없습니다. `visualbruno/ComfyUI-Direct3D-V3` `e83a652b`(지오메트리 전용)와 `18f04d8f`(텍스처 추가) 모두에서 `Direct3DV3RefineMeshMultiview` 입출력 스키마가 호환됩니다.
- **CUDA 확장·오프라인 모델·라이선스:** 단일뷰 [3d-refine-direct3d-v3-visualbruno](3d-refine-direct3d-v3-visualbruno.md)와 동일하게 `Direct3D-V3-1.1-INT8`(MIT) + 로컬 `image_encoder/`(Meta DINOv3 License)를 사용하며, 전경 마스크를 항상 공급해 런타임 BiRefNet 다운로드를 방지합니다.

## 실행 예시
```powershell
# 16 GB VRAM 기본: 4뷰 512 → 1024 독립 출력
uv run python "$skill/run_workflow.py" 3d-refine-direct3d-v3-visualbruno-mv.json `
  --var "front=front.png" --var "back=back.png" --var "left=left.png" --var "right=right.png" `
  --var "MeshPath=3d/asset.glb [output]" --var "SavePath=3d/asset_d3d_vb_mv_1024" --out ./output/review

# 4뷰 1536 명시 선택
uv run python "$skill/run_workflow.py" 3d-refine-direct3d-v3-visualbruno-mv.json `
  --var "front=front.png" --var "back=back.png" --var "left=left.png" --var "right=right.png" `
  --var "MeshPath=3d/asset.glb [output]" --var resolution=1536 `
  --var "SavePath=3d/asset_d3d_vb_mv_1536" --out ./output/review
```
노드 등록과 추론 성공은 다릅니다. [환경별 검증 범위](../references/validation.md#cuda-13-runtime)를 확인하세요.
