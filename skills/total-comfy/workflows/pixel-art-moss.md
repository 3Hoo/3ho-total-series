# pixel-art-moss

## 용도
텍스트 프롬프트로 게임용 픽셀아트(스프라이트·타일·아이콘)를 실제 픽셀 해상도로 만들 때 사용한다.
MOSS-Image SFT에 [moss-pixelart v0.3](https://civitai.com/models/3024672) LoRA를 얹어, 출력 8×8px이 픽셀 1개가 되도록 그린다. 그다음 후처리 노드가 격자를 맞추고 1/8 크기로 줄인다.
이미지 편집이나 애니메이션 프레임 생성은 하지 않는다.

## 입력 설명
- `savepath`: `{ComfyUIRoot}/output` 하위의 저장 경로. 기본값은 empty string.
- `prompt`: 생성할 이미지 설명. **반드시 `pxl8x`로 시작**해야 LoRA 스타일이 켜진다. 글자는 1~2단어 블록체로 짧게 쓴다.
- `raw_input`/`only_postprocess`: 두 옵션을 함께 쓴다. 이미지 생성 없이 `raw_input` 이미지의 픽셀 정리만 수행한다. 원본 크기를 유지하기 위해 **입력 시 `raw_input`이 ×8 nearest-exact로 스케일되므로 주의한다**.
  - 만들어진 픽셀아트를 이미지 편집이나 Aseprite 등으로 직접 수정한 뒤 다시 픽셀 정리가 필요할 때 사용한다.
- `seed`: 시드값.
- `width`, `height`: 생성 크기. 기본 1024×1024. 16의 배수여야 하고 64의 배수를 권장한다. 결과 픽셀아트는 약 width/8 × height/8이다(1024² → 128², 512² → 64²).
- `postprocess`: 픽셀 정리 방식. `spritefusion`(기본) 또는 `unfaker`. 고른 쪽만 실행된다.
- `colors`: 팔레트 최대 색 수. 두 후처리에 공통으로 쓰인다. 기본 64.
- `turbo`: true면 8-step DMD LoRA를 덧붙여 8 step·CFG 1로 생성한다. false(기본)면 LoRA 제작자 기본값인 50 step·CFG 3이다.
- `autosave`: 결과 자동저장 여부. 기본값은 true.

## 출력 설명
후처리된 실제 해상도 픽셀아트(RGB PNG)를 저장하고 `--out`으로 다운로드한다. 미리보기와 저장을 모두 켜면 같은 이미지가 preview(temp)와 output으로 2개 받아질 수 있다. 1024² 생성 시 기대 크기는 약 128×128이다.
- `unfaker`: 격자 오프셋을 뺀 크기를 8로 나눈 값이라 width/8 또는 1px 작다.
- `spritefusion`: uniform 격자의 가장자리 셀 때문에 1~2px 다를 수 있다.

1024px 원본은 저장하지 않는다. 결과를 키워 보려면 nearest-neighbor로 확대할 것.

## 실행 환경·주의사항
- 모델: `models.txt`의 `[pixel-art]` 섹션. `moss_image_sft_bf16.safetensors` · `qwen3.5_9b_w4a8_gptq.safetensors` · `flux2-vae.safetensors`(small이 아닌 전체형)와 픽셀아트 LoRA(`moss-pixelart-v0.3.safetensors`), turbo용 8-step DMD LoRA(`moss_sft_8step_dmd_lora.safetensors`)를 사용한다.
- 커스텀 노드: `nodes.txt`의 SpriteFusion PixelSnapper(Rust 바이너리를 `install.py`가 받음)와 PixelArt-Unfaker. **선택하지 않은 쪽도 서버 검증을 받으므로 둘 다 설치돼 있어야 한다.**
- 분기 방식: `postprocess` CustomCombo의 INDEX가 `easy anythingIndexSwitch`(lazy)를 고른다. 출력 노드는 스위치 뒤에만 있다.
- SLG: layer 22를 uncond 쪽에서 0.01~1.0 구간 skip한다(LoRA가 `layers.22`를 빼고 학습됨). `turbo=true`(CFG 1)에서는 사실상 효과가 없다.
- 후처리 고급 설정은 `--set`으로 바꾼다. 노드 ID: SpriteFusion=`52`, Unfaker=`53`.
  - 투명 배경: `--set 52.inputs.transparency=connected_chroma_key` / `--set 53.inputs.remove_background=true`
  - 노이즈가 많을 때(Unfaker): `--set 53.inputs.downscale_method=dominant`
  - 고정 팔레트(SpriteFusion): `--set "52.inputs.custom_palette=#0D2B45,#FFECD6,#29ADFF"`

## 실행 예시
`512²` 기준 `spritefusion`(`turbo=false`) 실생성을 검증했고, `unfaker`와 `only_postprocess` 예시는 실행하지 않았다.

`$skill`은 `SKILL.md`의 스킬 경로다.

SpriteFusion(기본):
```powershell
uv run python "$skill/run_workflow.py" pixel-art-moss.json `
  --var "prompt=pxl8x a classic 16-bit boss sprite of a mechanical dragon breathing plasma fire, dark volcanic cavern background" `
  --var width=1024 --var height=1024 --var postprocess=spritefusion --var colors=64 `
  --var savepath=pixel/dragon --var autosave=true --out ./output/pixel
```

Unfaker + turbo + 투명 배경:
```powershell
uv run python "$skill/run_workflow.py" pixel-art-moss.json `
  --var "prompt=pxl8x a single glowing health potion item icon, centered, plain flat white background" `
  --var width=512 --var height=512 --var postprocess=unfaker --var colors=32 --var turbo=true `
  --set 53.inputs.remove_background=true `
  --var savepath=pixel/potion --var autosave=true --out ./output/pixel
```

postprocess만:
```powershell
uv run python "$skill/run_workflow.py" pixel-art-moss.json `
  --var postprocess=spritefusion --var colors=64 `
  --var "raw_input=./input/hero.png" --var only_postprocess=true `
  --var savepath=pixel/dragon --var autosave=true --out ./output/pixel
```


