# 3d-refine-hi3d

## 용도
연구용 정면 가이드 형상 정제입니다. Hi3D 약관과 작업별 사용 승인을 확인한 경우에만 실행합니다. 본제작은 [코드 기반 복구·전사](../../total-3d/modules/highpoly.md)를 우선하며, 생성형 정제를 비교할 때는 [Direct3D-V3](3d-refine-direct3d-v3-visualbruno.md)를 씁니다.

## 입력 설명
`MeshPath`: 초벌 GLB. `image`: 정렬된 정면 이미지. `RemoveBackground=false`(기본)는 투명 PNG 알파, `true`는 BiRefNet입니다. `SavePath`는 저장 접두사. `MeshPath`는 UI에서 서버 `input/3d`의 GLB를 선택하거나, CLI에서 `3d/asset.glb [output]`처럼 저장소 위치를 지정합니다. 로컬 메시는 자동 업로드되지 않습니다.

100 MB가 넘는 GLB는 업로드 버튼 대신 서버의 `ComfyUI/input/3d/`에 복사한 다음 노드 목록을 새로고침하고 `3d/파일명.glb`를 선택합니다. 같은 서버의 출력 파일을 CLI에서 다시 쓸 때는 `3d/파일명.glb [output]`처럼 `output/` 기준의 하위 경로 전체를 지정합니다.

## 출력 설명
`Hi3DExport` #12. Hi3D 자체의 경계 루프 메우기(최대 10,000 에지)는 유지하고 별도 메시 복구·감면은 하지 않습니다. 생성물은 형상용 GLB이며 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
[Hi3D 노드와 가중치](../references/install-tools.md#hi3d-optional-refinement), `MeshToTrimesh3Ho`, BiRefNet이 필요합니다. 멀티뷰로 생성한 초벌 GLB도 받지만 정제 가이드는 정면 한 장입니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-refine-hi3d.json --var "image=front.png" --var "MeshPath=3d/asset.glb [output]" --out ./output/review
```
