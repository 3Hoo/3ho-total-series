# image-edit-qwen

## 용도
[P-H3](image-edit-ph3.md) 대신 Qwen을 지정했거나 P-H3 실행 제약·특징 보존 문제로 대안이 필요한 경우에 사용합니다.

## 입력 설명
`input`, `prompt`, `ref_count=0..6`, `ref1_image`~`ref6_image`, `seed`, `width`, `height`, `do_refine_prompt`, `autosave`, `savepath`. 크기 0은 원본의 해당 변 길이입니다.

## 출력 설명
`SaveImage` #4082. `autosave=false`는 미리보기만 표시합니다.

## 실행 환경·주의사항
`do_refine_prompt=true`(기본)는 원본 한 장만 보고 프롬프트를 다시 씁니다. RTX 3090에서 약 5~10분이 더 걸리므로, 지시가 분명하거나 참조를 쓰면 `false`로 둡니다. `<image1>`은 원본, `<image2>`부터 참조입니다. 모델 내부는 `Image Edit (Qwen Image 2.1)` 서브그래프입니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" image-edit-qwen.json --var "input=input.png" --var "prompt=Change the background to white" --out ./output/review
```
