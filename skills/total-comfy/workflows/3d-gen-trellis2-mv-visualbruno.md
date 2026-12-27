# 3d-gen-trellis2-mv-visualbruno

## 용도
`visualbruno/ComfyUI-Trellis2` 업스트림 `MeshOnly` 샘플링 세팅(`heun` / `7.5` / `0.01` / `rescale_t=3.0`)과 RGBA 알파 재결합, 선택형 CuMesh 후처리(구멍 메움·내부 셸 제거·선택 감면)를 적용한 TRELLIS.2 4뷰 초벌 형상 워크플로. 정렬된 4뷰 초벌에 우선 사용합니다. 기존 설정의 원시 출력은 [3d-gen-trellis2-mv](3d-gen-trellis2-mv.md)로 비교합니다.

## 입력 설명
- `front`, `back`, `left`, `right`: 같은 대상의 4뷰(좌우는 대상 기준). 투명 RGBA PNG라면 `RemoveBackground=false`(기본)로 두고 네 뷰에만 이미지를 전달합니다(`*_alpha`는 내부용 슬롯입니다).
- `RemoveBackground`: `false`(기본)면 각 뷰의 `LoadImage` RGB와 마스크를 `JoinImageWithAlpha`로 재결합해 원본 RGBA 알파를 그대로 사용합니다. 불투명 RGB 뷰면 `true`로 설정해 `rembg`를 실행합니다.
- `seed`: 구조 샘플링 시드(기본 `42`).
- `FillHoles`: `true`(기본)면 `Trellis2FillHolesWithCuMesh(max_permieters=1.0)`를 적용하고, `false`면 건너뜁니다.
- `ReconstructQuad`: `true`(기본)면 `Trellis2ReconstructMeshWithQuad(remesh_band=1.0, resolution=1024, remove_floaters=true, remove_inner_faces=true)`로 내부 셸과 부유 파편을 제거합니다.
- `SimplifyMesh` / `target_face_num`: `SimplifyMesh=true`면 MIT `CuMesh` 감면(`method="Cumesh"`, 기본 `500000`면)을 추가합니다.
- `SavePath`: 출력 저장 접두사.

## 출력 설명
`Trellis2ExportMesh` #900. Y-up(`90 degrees`)으로 변환된 형상용 GLB 1개를 저장합니다. 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

`FillHoles=false`, `ReconstructQuad=false`, `SimplifyMesh=false`로 원시 메시와 동일한 결과를 내보낼 수 있습니다(업스트림 `Trellis2ReconstructMeshWithQuad`·`Trellis2SimplifyMesh`의 `OUTPUT_NODE = True` 백그라운드 실행 유의사항은 [3d-gen-trellis2-visualbruno](3d-gen-trellis2-visualbruno.md)와 동일).

## 실행 환경·주의사항
- [별도 설치](../references/uv-3d.md) 후 `COMFY_URL` 또는 `--url`로 해당 노드를 설치한 서버를 지정하세요.
- **핀·샘플러:** `visualbruno/ComfyUI-Trellis2@b0e84c0f29857a444e8bcb5b9be2ea218e96efd0`과 `microsoft/TRELLIS.2-4B`(MIT)를 사용합니다. 4뷰 Shape Cascade 1024도 업스트림과 동일하게 `7.5` / `0.01` / `rescale_t=3.0` / `heun`으로 맞췄습니다.
- **라이선스 경계:** `MeshLib` 노드, `WTiVo`, `Ruicheng/moge-2-vitl`(CC-BY-NC-SA-4.0)을 그래프에서 사용하지 않습니다. 다만 노드 패키지 자체는 시작할 때 `meshlib`을 임포트하므로 사용권을 별도로 확인하세요.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-gen-trellis2-mv-visualbruno.json `
  --var "front=front.png" --var "back=back.png" --var "left=left.png" --var "right=right.png" `
  --var "SavePath=3d/asset_mv_vb_cumesh" --out ./output/review
```
노드 등록과 추론 성공은 다릅니다. [환경별 검증 범위](../references/validation.md#cuda-13-runtime)를 확인하세요.
