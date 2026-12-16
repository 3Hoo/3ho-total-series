# image-split-multiview-2x2

## 용도
2×2 멀티뷰 시트를 네 장으로 분할합니다. 생성·업스케일은 하지 않습니다.

## 입력 설명
- `--var Image=<path>`: 이미지 한 장. 정사각형, 짝수 크기, 최소 2048×2048.
- 배치: 좌상 front, 우상 left, 좌하 back, 우하 right.
- `--var savepath_and_partname=<prefix>`: 서버 출력 접두사. 예: parts/body.
- 각 칸이 실제로 올바른 방향인지 확인하는 것은 호출자 책임입니다.

## 출력 설명
PNG 4장. 접두사 뒤에 _front, _left, _back, _right가 붙고 저장 노드가 카운터를 추가합니다.
2048×2048 입력이면 각각 1024×1024. 더 큰 입력은 절반 크기로 나눕니다.
방향과 파일 수·크기를 확인합니다.

## 실행 환경·주의사항
SplitFourViewSheet3Ho, SaveImageAdvanced, StringConcatenate 및 PrimitiveString 노드. 생성 모델 불필요, 유료 API 없음.

## 검증 상태
실제 서버에서 2048×2048 테스트 시트를 실행해 1024×1024 PNG 4장 다운로드 및 방향별 색상 일치를 확인했습니다. [검증 기록](../references/validation.md).

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" image-split-multiview-2x2.json `
  --var "Image=./input/sheet.png" --var savepath_and_partname=parts/body --out ./output/views
```
