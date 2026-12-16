# image-edit-ph3

## 용도
P-H3 Image 이미지 편집

## 입력 설명
`input`, `prompt`, `ref_count=0..6`, `ref1_image`~`ref6_image`, `seed`, `width`, `height`, `do_refine_prompt`, `autosave`, `savepath`. 크기 0은 원본의 해당 변 길이입니다.

## 출력 설명
`SaveImage` #4082. `autosave=false`는 미리보기만 표시합니다.

## 실행 환경·주의사항
`Request:`와 `<Picture 1>`(원본), `<Picture 2>` 이후(참조)를 씁니다. 내부 4 MP 이상 보호 후 요청 크기로 저장합니다. 추가 참조를 쓰면 업샘플러는 끄는 편이 좋습니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" image-edit-ph3.json --var "input=input.png" --var "prompt=Change the background to white" --out ./output/review
```
