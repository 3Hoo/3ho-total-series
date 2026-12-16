# ImageGeneration

## 용도
텍스트 프롬프트로 새 이미지를 생성할 때 사용한다. 같은 캐릭터의 참조 이미지를 사용하려면 별도 생성 프리셋인 [ImageGenerationMossRef](ImageGenerationMossRef.md)를 선택한다. 기존 컷 자체를 수정하려면 [ImageEdit](ImageEdit.md)를 사용한다.

## 입력 설명
- `savepath`: `{ComfyUIRoot}/output` 하위의 저장 경로. 기본값은 empty string.
- `model`: 생성 모델. `moss`(기본), `qwen`, `p-h3`(p-h3-image), `krea2`.
- `prompt`: 생성할 이미지 설명. MOSS에서 박스를 쓰면 이 값은 전체 이미지 caption(`summary.caption`)이 된다.
- `seed`: 시드값.
- `width`, `height`: 출력 크기. 기본 1024×1024. MOSS는 16의 배수, Qwen과 p-h3-image는 32의 배수 권장. MOSS 박스는 이 크기의 픽셀 좌표로 해석된다.
- `do_refine_prompt`: 프롬프트를 로컬 LLM으로 다시 쓸지 여부. 기본값은 false.
- `autosave`: 결과 자동저장 여부. 기본값은 true.

## 출력 설명
선택된 모델의 결과를 PNG로 저장하고 `--out`으로 바로 다운로드. 파일의 존재·크기와 프롬프트 충족 여부를 확인할 것. 네 모델 분기가 모두 그래프에 있으므로, 결과가 `model`로 고른 쪽에서 나왔는지도 확인할 것.

## 실행 환경·주의사항
### model != 'moss' 일 때
- 레이아웃(bounding box) 입력은 없다. 노드 68(`CreateBoundingBoxes`)은 다른 모델일 때도 그래프에 남아 서버 검증을 받지만, 저장된 빈 박스 목록을 `run_workflow.py`가 `{"__value__": []}`로 감싸 보내므로 따로 설정할 것은 없다.
  
### model == 'p-h3'일 때
- 요청은 `Request: ~` 형식으로 작성. 예: `Request: A red fox in a snowy forest, soft morning light`.
- 워크플로 원본 노트와 예시의 비율 표기는 `Aspect ratio: ~`이다. 예: `Aspect ratio: 4:3`. 현재는 `width`/`height`로 출력 크기를 직접 제공할 수 있으므로 비율 문구는 선택 사항이며, 함께 쓸 때는 두 값이 일치하도록.

### model == 'qwen'일 때
- **투명 배경 이미지**가 필요하면 프롬프트를 아래 형태로 감싸고 가운데에 피사체 설명을 넣는다. 반드시 PNG로 저장해야 알파가 유지된다.
  ```
  This is an RGBA format image with transparency. `[your description]`. The image has an alpha channel and a transparent background.
  ```
- 그래프의 negative prompt는 cfg가 1인 동안 쓰이지 않는다. cfg는 1로 두고, negative를 쓰려면 cfg를 올린다.
- 2K(2048×2048) 직출력이 가능하다. 필요할 때만 `width=2048 height=2048`로 준다.

### model == 'krea2'일 때
- **모델 자동 전환 (`realistic`)**: 기본 모델은 애니메 특화 Turbo 모델(`krea2\krea2_turbo_anime_int8_convrot.safetensors`)이다. **`prompt`에 `realistic`이 포함되면(대소문자 구분 없음) 자동으로 일반(실사/범용) 모델(`krea2\krea2_turbo_int8_convrot.safetensors`)로 전환된다.**
  - 실사/일반 스타일을 원할 때는 프롬프트에 `realistic`을 포함하고, 애니메/일러스트 스타일을 유지하려면 프롬프트에 `realistic` 단어를 넣지 말 것.
- Turbo 8-step 설정(`steps=8`, `cfg=1`, `euler`/`simple`)으로 빠르게 생성되며, `do_refine_prompt=true` 시 Qwen3-VL 4B로 프롬프트를 보강한다.

### model == 'moss'일 때
- 총 픽셀은 1M, 1.5M, 2M 권장. 0.25M~4M까지 외삽된다. `width`/`height`는 16의 배수여야 한다.

#### Bounding box(레이아웃) 지정
`CreateBoundingBoxes`(노드 68)의 `editor_state`가 레이아웃이다. 변수 이름이 없으므로 `--set`으로 지정한다. `--set`은 API 값을 그대로 쓰므로 **배열은 반드시 `{"__value__": [...]}`로 감싸야 한다.** 감싸지 않으면 서버가 리스트를 노드 링크로 해석해 노드 68 검증이 실패하고, 이미지 생성 없이 "no downloadable outputs"로 끝난다(종료 코드 0). `--set`을 주지 않은 값(`last_incoming` 등)은 `run_workflow.py`가 감싸 보낸다.

- **박스가 있으면** `MOSSImageLayoutPrompt`가 `prompt`와 박스를 JSON 레이아웃 프롬프트로 합쳐 모델에 넘긴다. `prompt`는 전체 이미지 설명이 되고, 각 박스의 `desc`가 그 영역의 설명이 된다.
- **박스가 없으면(`{"__value__":[]}`)** `prompt`가 그대로 전달된다. 즉 일반 텍스트 생성이다.
- 파일에 저장된 박스 목록은 비어 있다. 박스를 지정하지 않고 `model=moss`로 실행하면 일반 텍스트 생성이다.

`editor_state`는 박스 객체의 배열이다. 배열 순서는 **배경 요소가 먼저, 전경이 마지막**이다.

| 키 | 의미 |
|---|---|
| `x`, `y` | 박스 왼쪽 위 모서리. `width`/`height` 변수 크기의 픽셀 좌표 |
| `width`, `height` | 박스 크기(픽셀) |
| `metadata.type` | `obj`(사물/인물) 또는 `text`(화면에 렌더링할 글자) |
| `metadata.text` | `type=text`일 때 화면에 그려질 글자. `obj`는 빈 문자열 |
| `metadata.desc` | 그 영역에 대한 설명(영문 권장). text 박스는 글자의 서체·색·위치 설명 |
| `metadata.palette` | 선택. hex 색상 배열(최대 5개) |

- 박스 좌표는 `width`/`height`에 대한 픽셀 값이다. 출력 크기를 바꾸면 좌표도 같은 비율로 다시 계산해서 줄 것.
- 사물 박스를 "인물(character)"로 표시하려면 `--set 70.inputs.character_boxes="1, 3"`처럼 박스 번호(1부터)를 준다. **기본값이 `"1"`이라 1번 박스가 인물로 표시된다.** 인물이 없으면 `--set 70.inputs.character_boxes=""`로 비운다.
- 글자 렌더링은 영어/중국어에 강하다. 줄바꿈이 필요하면 `text`에 `
`을 넣는다.

#### PE(`do_refine_prompt`)는 박스를 쓸 때 반드시 끈다
- PE가 켜지면 레이아웃 JSON 전체를 다시 쓰기 때문에 박스 좌표와 글자가 사라지거나 바뀐다. 박스를 지정했다면 PE는 꺼야 한다. 그래프 기본값은 꺼짐이다.
- PE를 쓰고 싶다면 박스 없이 짧은 프롬프트만 준다. 이 경우의 PE 켜기 방법은 검증하지 않았다.

## 실행 예시
MOSS 박스 예시는 `model=moss`, seed 1, 박스 3개로 실제 실행해 박스 위치대로 결과가 나오는 것을 확인했다(배경·병·"POTION" 글자). Qwen 예시는 이 문서 기준으로 실행하지 않았다.

`$skill`은 SKILL.md의 스킬 경로입니다.

Qwen(일반 생성):
```powershell
uv run python "$skill/run_workflow.py" ImageGeneration.json `
  --var model=qwen --var "prompt=A red fox sitting in a snowy forest, soft morning light" `
  --var width=1024 --var height=1024 --var do_refine_prompt=false `
  --var savepath=gen/fox --var autosave=true --out ./output/gen
```

Qwen(투명 배경):
```powershell
uv run python "$skill/run_workflow.py" ImageGeneration.json `
  --var model=qwen `
  --var "prompt=This is an RGBA format image with transparency. A glass potion bottle with a cork stopper. The image has an alpha channel and a transparent background." `
  --var savepath=gen/potion --var autosave=true --out ./output/gen
```

MOSS(박스 레이아웃, PE 끔):
```powershell
$boxes = @'
{"__value__": [
  {"x":0,"y":0,"width":1024,"height":1024,"metadata":{"type":"obj","text":"","desc":"Dark olive gradient studio background","palette":[]}},
  {"x":300,"y":200,"width":420,"height":520,"metadata":{"type":"obj","text":"","desc":"A glass potion bottle with a cork stopper","palette":[]}},
  {"x":300,"y":780,"width":420,"height":120,"metadata":{"type":"text","text":"POTION","desc":"Bold white sans-serif title text, centered","palette":[]}}
]}
'@
uv run python "$skill/run_workflow.py" ImageGeneration.json `
  --var model=moss --var "prompt=Product poster of a potion bottle on a dark olive background" `
  --var width=1024 --var height=1024 `
  --set "68.inputs.editor_state=$boxes" `
  --set 70.inputs.character_boxes= `
  --var savepath=gen/potion_poster --var autosave=true --out ./output/gen
```

MOSS(박스 없이 일반 생성):
```powershell
uv run python "$skill/run_workflow.py" ImageGeneration.json `
  --var model=moss --var "prompt=A watercolor landscape with a lighthouse at dusk" `
  --var autosave=true --out ./output/gen
```

Krea2(애니메 기본 / `realistic` 포함 시 일반 모델 전환):
```powershell
# 애니메 기본 모델 (krea2_turbo_anime_int8_convrot)
uv run python "$skill/run_workflow.py" ImageGeneration.json `
  --var model=krea2 --var "prompt=1girl, silver hair, sunset rooftop, anime illustration" `
  --var width=1024 --var height=1024 --var do_refine_prompt=false `
  --var savepath=gen/krea_anime --var autosave=true --out ./output/gen

# 'realistic' 포함 -> 일반 모델로 자동 전환 (krea2_turbo_int8_convrot)
uv run python "$skill/run_workflow.py" ImageGeneration.json `
  --var model=krea2 --var "prompt=realistic portrait of a woman in soft morning window light" `
  --var width=1024 --var height=1024 --var do_refine_prompt=false `
  --var savepath=gen/krea_real --var autosave=true --out ./output/gen
```
