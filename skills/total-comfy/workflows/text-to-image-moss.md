# text-to-image-moss

## 용도
MOSS 신규 이미지 생성

## 입력 설명
`prompt`, `seed`, `width`, `height`, `savepath`, `autosave`, `do_refine_prompt`. 가로·세로는 16의 배수. 박스는 `CreateBoundingBoxes` #68에서 지정합니다.

## 출력 설명
`SaveImage` #527. `autosave=false`는 미리보기만 표시합니다.

## 실행 환경·주의사항
박스를 사용하면 `do_refine_prompt=false`를 유지합니다. 프롬프트 보강이 레이아웃 JSON을 다시 써 좌표나 글자를 바꿀 수 있습니다.

- `CreateBoundingBoxes` #68의 `editor_state`에 배경부터 전경 순서로 박스를 추가합니다. `x`, `y`는 왼쪽 위, `width`, `height`는 크기이며 모두 생성 캔버스 픽셀 기준입니다.
- 각 박스의 `metadata`에는 `type`(`obj` 또는 `text`), `desc`(영역 설명), `text`(그릴 글자 또는 빈 문자열), 선택 `palette`(최대 5색)를 넣습니다. CLI에서는 `--set '68.inputs.editor_state={"__value__":[…]}'` 형태로 배열을 감쌉니다.
- `70.inputs.character_boxes`에는 1부터 시작하는 인물 박스 번호를 쉼표로 나열합니다(기본 `1`, 인물이 없으면 빈 문자열). 박스가 없으면 일반 텍스트 생성입니다.

### MossYume
`models.txt`의 `[moss]` 섹션을 사용하며, 기본 모델로 **MossYume v0.2**(`moss/MossYume_v02.safetensors`, MOSS-Image-Base 파인튜닝 체크포인트)를 사용합니다.

- `UNETLoader` #516: `moss/MossYume_v02.safetensors`
- `CLIPLoader` #539: `qwen/qwen3.5_9b_bf16.safetensors` (`type=moss_image`)
- `VAELoader` #540: `flux2-vae.safetensors` (small이 아닌 전체형)
- `KSampler` #544: 기본 **30 steps, CFG 4** (권장 3–5), `er_sde` / `simple`

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" text-to-image-moss.json --var "prompt=A lantern in the snow" --out ./output/review
```
