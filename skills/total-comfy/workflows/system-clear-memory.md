# system-clear-memory

## 용도
현재 RAM/VRAM을 clean한다.  
보통 A 워크플로우 작업 완료 후 (다른 모델을 사용하는) B 워크플로우 실행 전 ram/vram 자원 확보를 위해 사용한다.

## 입력 설명
-

## 출력 설명
ram/vram 용량만 확인할 것.

## 실행 환경·주의사항
-

## 검증 상태
-

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" system-clear-memory.json
```
