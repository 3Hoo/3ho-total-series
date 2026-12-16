# 3d-gen-trellis2

## 용도
TRELLIS.2 단일뷰 초벌 형상

## 입력 설명
`image`: 이미지 1장. `seed`: 구조 샘플링 시드. `SavePath`는 저장 접두사.

## 출력 설명
`Trellis2ExportMesh` #4526. TRELLIS.2 디코더의 메시를 Y-up으로 변환하며 별도 홀 메우기나 리메시는 돌리지 않습니다. 생성물은 형상용 GLB이며 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
기존 visualbruno TRELLIS.2 생성 설정과 모델(`microsoft/TRELLIS.2-4B`)을 사용합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-gen-trellis2.json --var "image=front.png" --out ./output/review
```
