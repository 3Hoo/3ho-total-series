# 3d-gen-trellis2-mv

## 용도
TRELLIS.2 4뷰의 기존 설정 비교용입니다. 본제작 기본은 [visualbruno MV](3d-gen-trellis2-mv-visualbruno.md)입니다.

## 입력 설명
`front`, `back`, `left`, `right`: 같은 대상의 4뷰, 좌우는 대상 기준. `seed`: 구조 샘플링 시드. `SavePath`는 저장 접두사.

## 출력 설명
`Trellis2ExportMesh` #4726. 네 뷰를 생성에 사용하며 별도 홀 메우기나 리메시는 돌리지 않습니다. 생성물은 형상용 GLB이며 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
visualbruno TRELLIS.2 멀티뷰 생성 경로와 `microsoft/TRELLIS.2-4B`를 사용합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-gen-trellis2-mv.json --var "front=front.png" --var "back=back.png" --var "left=left.png" --var "right=right.png" --out ./output/review
```
