# text-to-image-krea2

## 용도
Krea2 신규 이미지 생성

## 입력 설명
`prompt`, `seed`, `width`, `height`, `savepath`, `autosave`, `do_refine_prompt`. `general_style=false`(기본)는 애니메, `true`는 범용 체크포인트입니다.

## 출력 설명
`SaveImage` #527. `autosave=false`는 미리보기만 표시합니다.

## 실행 환경·주의사항
새 그래프는 문자열 `realistic` 감지 대신 명시적 스타일 스위치를 사용합니다. 두 Krea2 체크포인트는 같은 그래프를 공유합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" text-to-image-krea2.json --var "prompt=A lantern in the snow" --out ./output/review
```
