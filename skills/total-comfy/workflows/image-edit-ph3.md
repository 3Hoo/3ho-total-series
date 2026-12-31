# image-edit-ph3

## 용도
기존 이미지 편집의 기본 경로입니다. 원본을 `input`에 넣고 시점·자세·세부 등 바꿀 부분과 보존할 특징을 지정합니다.

## 입력 설명
`input`, `prompt`, `ref_count=0..6`, `ref1_image`~`ref6_image`, `seed`, `width`, `height`, `do_refine_prompt`, `autosave`, `savepath`. 크기 0은 원본의 해당 변 길이입니다.

## 출력 설명
`SaveImage` #4082. `autosave=false`는 미리보기만 표시합니다.

## 실행 환경·주의사항
`Request:`와 `<Picture 1>`(원본), `<Picture 2>` 이후(참조)를 씁니다. 내부 4 MP 이상 보호 후 요청 크기로 저장합니다. 추가 참조를 쓰면 업샘플러는 끄는 편이 좋습니다.

**속도:** `do_refine_prompt=true`(기본)는 별도 6.3 GiB 언어 모델로 최대 1,536토큰을 먼저 생성합니다. 빠른 반복 편집에는 `false`로 두고 프롬프트를 구체적으로 쓰세요. 첫 실행은 모델을 읽는 시간이 포함되므로 두 번째 실행으로 비교합니다.

## 실행 예시
```powershell
uv run --no-project --python 3.13 "$skill/run_workflow.py" image-edit-ph3.json --var "input=input.png" --var "prompt=Request: Edit <Picture 1>. Change only the background to white." `
  --var ref_count=0 --var do_refine_prompt=false --var autosave=true --out ./output/review
```
