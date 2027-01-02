# 3d-gen-trellis2-visualbruno

## 용도
`visualbruno/ComfyUI-Trellis2` 업스트림 `MeshOnly.json` 세팅을 그대로 따르는 TRELLIS.2 단일뷰 형상 생성 + 선택형 CuMesh 후처리(구멍 메움·내부 셸 제거·선택 감면) 워크플로. [Kandinsky3D](3d-gen-kandinsky3d.md)와 비교할 단일뷰 대안입니다. 기존 설정의 원시 출력은 [3d-gen-trellis2](3d-gen-trellis2.md)로 비교합니다.

## 입력 설명
- `image`: 이미지 1장. 투명 배경 RGBA PNG라면 `RemoveBackground=false`(기본)로 두고 `image`에만 전달합니다(`image_alpha`는 내부용 슬롯이므로 직접 덮어쓰지 않습니다).
- `RemoveBackground`: `false`(기본)면 `LoadImage`의 RGB와 마스크(반전 알파)를 `JoinImageWithAlpha`로 재결합해 원본 RGBA 알파를 그대로 `Trellis2PreProcessImage`에 전달합니다. 불투명 배경 RGB 이미지면 `true`로 설정해 `rembg`를 실행합니다.
- `seed`: 구조 샘플링 시드(기본 `42`).
- `FillHoles`: `true`(기본)면 `Trellis2FillHolesWithCuMesh(max_permieters=1.0)`를 적용하고, `false`면 건너뜁니다.
- `ReconstructQuad`: `true`(기본)면 `Trellis2ReconstructMeshWithQuad(remesh_band=1.0, resolution=1024, remove_floaters=true, remove_inner_faces=true)`로 내부 셸과 부유 파편을 제거합니다. `false`면 선택 이전 메시를 그대로 내보냅니다.
- `SimplifyMesh` / `target_face_num`: `SimplifyMesh=true`면 MIT `CuMesh` 감면(`method="Cumesh"`, 기본 `500000`면)을 추가합니다. 기본 `false`는 후속 형상 검수와 국소 조형을 위해 감면을 생략합니다.
- `SavePath`: 출력 저장 접두사.

## 출력 설명
`Trellis2ExportMesh` #900. Y-up(`90 degrees`)으로 변환된 형상용 GLB 1개를 저장합니다. 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

- 기본(`FillHoles=true`, `ReconstructQuad=true`, `SimplifyMesh=false`): 업스트림 `MeshOnly.json`의 CuMesh 구멍 메움 + Dual Contouring 내부 셸 제거 경로(상용 MeshLib 단계 제외).
- 원시 비교(`FillHoles=false`, `ReconstructQuad=false`, `SimplifyMesh=false`): 디코더 직후 원시 메시와 동일한 형상을 내보냅니다. 단, 업스트림 `ComfyUI-Trellis2`가 `Trellis2ReconstructMeshWithQuad`·`Trellis2SimplifyMesh`에 `OUTPUT_NODE = True`를 선언해 두어 ComfyUI 엔진이 스위치가 `false`여도 해당 노드를 백그라운드에서 실행할 수 있습니다(내부 `deepcopy`로 인해 내보내는 원시 메시는 오염되지 않음). 순수 원시 실행 시간 측정이 필요하면 [3d-gen-trellis2](3d-gen-trellis2.md)와 병행 비교하세요.

## 실행 환경·주의사항
- [별도 설치](../references/uv-3d.md) 후 `COMFY_URL` 또는 `--url`로 해당 노드를 설치한 서버를 지정하세요.
- **핀·샘플러:** `visualbruno/ComfyUI-Trellis2@b0e84c0f29857a444e8bcb5b9be2ea218e96efd0`과 `microsoft/TRELLIS.2-4B`(MIT)를 사용합니다. Sparse(`12` steps, `7.5`, `0.01`, `rescale_t=5.0`, `heun`, `dino_lock=1.0`, `dino_substeps=8`) → Shape 512(`12` steps, `7.5`, `0.01`, `rescale_t=3.0`, `heun`) → Shape Cascade 1024(`12` steps, `7.5`, `0.01`, `rescale_t=3.0`, `heun`)로 업스트림 `MeshOnly.json`과 일치시켰습니다.
- **라이선스·의존성 경계:** 상용 `MeshLib` 노드(`Trellis2FillHolesNicelyWithMeshlib`, `method="Meshlib"`)와 Windows 전용 `WTiVo`를 사용하지 않으며, `Ruicheng/moge-2-vitl`(CC-BY-NC-SA-4.0)도 호출하지 않습니다. 단, 업스트림 `ComfyUI-Trellis2/nodes.py` 최상단 모듈 임포트 자체에 `meshlib`이 남아 있으므로 배포·상용 환경에서는 `install.md`의 라이선스 경계를 확인하세요.
- **만화풍 일러스트 주의:** 평면 일러스트는 얇은 판이 될 수 있으므로 [3d-gen-trellis2](3d-gen-trellis2.md)와 동일하게 3D 렌더풍 변환 후 입력합니다.

## 실행 예시
```powershell
# 투명 PNG + visualbruno 기본 CuMesh 후처리 (구멍 메움 + 내부 셸 제거)
uv run python "$skill/run_workflow.py" 3d-gen-trellis2-visualbruno.json `
  --var "image=front.png" --var "SavePath=3d/asset_vb_cumesh" --out ./output/review

# 불투명 RGB 이미지 + 원시 출력 비교 (후처리 미적용)
uv run python "$skill/run_workflow.py" 3d-gen-trellis2-visualbruno.json `
  --var "image=front_rgb.png" --var RemoveBackground=true `
  --var FillHoles=false --var ReconstructQuad=false `
  --var "SavePath=3d/asset_vb_raw" --out ./output/review
```
노드 등록과 추론 성공은 다릅니다. [환경별 검증 범위](../references/validation.md#cuda-13-runtime)를 확인하세요.
