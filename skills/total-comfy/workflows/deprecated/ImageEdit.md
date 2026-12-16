# ImageEdit

## 용도
`input`으로 주어진 image editing을 할 때 사용한다.  

## 입력 설명
- `savepath`: `{ComfyUIRoot}/output` 하위의 저장 경로. 기본값은 empty string.
- `model`: edit에 사용할 모델 종류. `qwen`, `moss`, `p-h3`(p-h3-image).
- `prompt`: edit에 사용할 prompt.
- `seed`: 시드값. 기본값은 랜덤.
- `autosave`: 결과 자동저장 여부. 기본값은 true.
- `input`: edit할 image input.
- `do_refine_prompt`: 주어진 프롬프트를 로컬 llm으로 보강할지 여부. 기본값은 false. PH3도 이 값으로 직접 prompt와 upsampler 출력을 선택한다. 현재 PH3 upsampler 입력 연결에는 제약이 있으므로 아래 주의사항을 확인하고 참조 편집에서는 false를 권장한다.
- `ref_count`: base `input`을 제외한 추가 reference image 개수(0~6). 앞에서부터 `ref1`~`ref6`을 활성화한다.
  - 각 ref image input용 LoadImage 노드 id 매핑은 `ref1=4040`, `ref2=4050`, `ref3=4055`, `ref4=4060`, `ref5=4078`, `ref6=4068` 이다.
  - 로컬 참조 파일은 `--var "4040=./input/style.png"`로 지정해 업로드한다. `--set 4040.inputs.image=style.png`는 **이미 서버에 있는 파일명**을 지정할 때만 쓴다. 활성 참조 노드에 `PLACEHOLDER`가 출력되면 해당 이미지는 모델에 전달되지 않은 것이므로 그 결과를 참조 편집으로 검수하지 않는다.
- `width`: 최종 이미지의 가로길이. 0이면 입력 기반 크기.
- `height`: 최종 이미지의 세로길이. 0이면 입력 기반 크기. 

## 출력 설명
선택된 결과를 PNG 저장하고 `--out`으로 바로 다운로드. 기대 파일의 존재·크기·편집 의도 충족을 확인할 것.

## 실행 환경·주의사항
### model == 'qwen'일 때
prompt 작성시 `input`으로 주어진 이미지는 `<image1>`, 그 다음으로 reference image들은 주어진 순서대로 `<image2>`, `<image3>`... 으로 호칭할 것.  
최대 `ref_count`은 6.

### model == 'p-h3'일 때
- 최종 출력 크기와 내부 작업 크기가 분리됨. 저해상도 원본은 Lanczos로 약 4MP 이상까지 비율 유지 확대하고 32픽셀 단위로 정렬. 이미 큰 참조 이미지를 고정 4MP로 축소하지는 않음.
- 생성 캔버스는 최종 `width`/`height` 비율을 유지하면서 최소 4,194,304픽셀 이상이 되도록 확대하고, 각 변을 32의 배수로 올림. 예: 128×128 또는 1024×1024 출력 요청 → 내부 생성 2048×2048.
- Lanczos로 요청한 최종 크기에 다시 맞춤. 각 축의 0은 기존 동작대로 해당 원본 길이를 사용. 한쪽만 0이어도 자동 비율 계산은 하지 않음. UI 크기 입력은 노드 `4083`(width), `4086`(height)이며 API에서는 `--set 4083.inputs.value=1024 --set 4086.inputs.value=1024`로 지정할 수 있음.
- 원본과 다른 출력 비율은 다른 생성 캔버스를 요청하는 작업. 참조 원본을 강제로 늘이거나 자르지는 않으며, 구도 보존은 보장하지 않음.
- 확대/축소에는 기본 Lanczos를 사용하나 픽셀아트에 필요한 경우 참조 리사이즈 `4197`과 최종 리사이즈 `4235`의 보간을 `nearest-exact`로 바꿀 수 있음.
- [공식 PH3 ComfyUI 모델 카드](https://huggingface.co/PrunaAI/P-H3-Image-Comfy)는 편집에 4MP 또는 8MP를 권장한다. 이 보호 처리는 작은 latent에서의 직접 생성을 막는 것이며, 정확한 픽셀·색상 보존을 보장하지 않음. 4MP 생성은 1MP보다 메모리·시간이 더 필요하며, 매우 크거나 극단적인 비율의 출력은 별도 자원 검증이 필요.
- 프롬프트 보강기는 원본만 보며 추가 참조는 보지 못하므로, 참조 편집에서는 `do_refine_prompt=false`를 유지를 추천.
- 요청은 `Request: ~`로 작성. 
- `<Picture 1>`은 편집 대상 `input`, `<Picture 2>`는 `ref1`, …, `<Picture 7>`은 `ref6`이다. `ref_count=0`이면 base만 사용하며, 최대 6개 추가 참조를 사용할 수 있다.
  - 예: `Request: Edit <Picture 1> to wear the jacket from <Picture 2>, preserving the face and pose of <Picture 1>.`
- 비율을 프롬프트에도 적는다면 `Aspect ratio: 4:3`처럼 작성. 현재는 `width`/`height`로 지정 가능하므로 비율 문구는 선택 사항이다. 함께 제공하면 서로 일치시킬 것.

## 실행 예시
 `$skill`은 SKILL.md의 스킬 경로입니다.
```powershell
uv run python "$skill/run_workflow.py" ImageEdit.json `
  --var "input=./input/source.png" --var "prompt=Make the background of <image1> white" `
  --var model=qwen --var ref_count=0 --var width=0 --var height=0 `
  --var savepath=edits/result --var autosave=true --out ./output/edits `
  --set 4040.inputs.image=source.png --set 4050.inputs.image=source.png --set 4055.inputs.image=source.png `
  --set 4060.inputs.image=source.png --set 4068.inputs.image=source.png --set 4078.inputs.image=source.png
```