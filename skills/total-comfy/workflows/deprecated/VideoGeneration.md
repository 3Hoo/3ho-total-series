# VideoGeneration

## 용도
텍스트와 참조 이미지(0~9장)로 소리가 포함된 짧은 영상(24fps, MP4)을 만들 때 사용한다. MiniMax H3 ref2va(reference-to-video)를 쓴다.
참조 이미지로 캐릭터 identity, 스타일, 소품을 고정할 수 있다. 참조 영상과 참조 오디오 입력은 이 그래프에 연결하지 않았다.

## 입력 설명
- `savepath`: `{ComfyUIRoot}/output` 하위의 저장 경로. 기본값은 empty string.
- `prompt`: 장면·동작·카메라·소리 설명. 참조 이미지는 `ref1`~`ref9` 순서대로 `<Picture 1>`~`<Picture 9>`로 부른다.
  - 예: `Use <Picture 1> as the main character and <Picture 2> as the background. ...`
- `seed`: 시드값.
- `width`, `height`: 출력 크기. 32의 배수. 기본 864×480(16:9, 0.4MP). 공식 768p는 1344×768. 초기 컨셉은 저해상도로 빠르게, 컨셉/구도 등 완료되면 시드 고정 후 고해상도로.
- `duration`: 길이(초). 기본 8s. 24fps 기준 17k+5 프레임으로 맞춰진다(8s → 192프레임). 학습 범위는 약 5~15s.
- `turbo`: true(기본)면 ref2v 4-step turbo LoRA로 4 step. false면 LoRA 없이 20 step.
- `ref_count`: 사용할 참조 이미지 수(0~9). 기본 1. 0이면 텍스트만으로 생성한다.
- `ref1_image`~`ref9_image`: 참조 이미지 LoadImage 노드 제목(UI의 Input 그룹 안). 로컬 파일 경로를 주면 자동 업로드된다. `ref_count` 개수만큼 앞에서부터 채울 것.

## 출력 설명
영상+오디오를 MP4로 저장하고(`SaveVideo`, format/codec `auto`), `--out`으로 바로 다운로드한다. 다음을 확인할 것.
- 파일 존재·크기
- 길이(duration)와 해상도
- 오디오 트랙 존재
- 참조 이미지 반영 여부

RefBoard에서 검토하려면 `--out`에 내려받은 MP4를 열린 보드에 드래그 앤 드롭하거나 `refboard` 도구의 `add`로 추가한다. 보드에서 재생·탐색하고 영상 카드에 메모와 Pick을 남길 수 있다.

## 실행 환경·주의사항
- 모델: `models.txt`의 `[video]` 섹션, 총 약 39 GiB. 텍스트 인코더는 nvfp4다(RTX 50 이전 GPU에서의 속도·호환성은 미확인). 대안은 `qwen3vl_32b_minimax_h3_int8_convrot`이고, 이 경우 CLIPLoader를 교체한다.
- 커스텀 노드: 참조 게이팅에 `easy compare`(Easy-Use)와 Set/GetNode(KJNodes)를 쓴다. 모델 노드는 ComfyUI 코어(`MiniMaxH3ReferenceToVideo`)다.
- 참조 게이팅은 ImageEdit과 같은 방식이다. `ref_count`보다 뒤의 ref는 None으로 넘어가 노드가 건너뛴다. 꺼진 LoadImage도 서버 검증을 받지만, `run_workflow.py`가 서버에 없는 파일을 가리키는 꺼진 슬롯을 업로드한 1×1 placeholder로 바꿔 주므로(`PLACEHOLDER <id>` 출력) 더미 파일을 따로 지정할 필요가 없다.
- 참조 이미지 크기: `MiniMaxH3ReferenceToVideo`(노드 `97`)의 `ref_image_size`.
  - `match`: 생성 해상도로 축소한다. identity가 약해질 수 있으나 속도를 올릴 수 있다. 빠른 컨셉 잡기시 사용하면 됨. 예: `--set 97.inputs.ref_image_size=match`
  - `max`(기본): 짧은 변 2048까지 유지해 identity가 강하지만 몇 배 느리다.
- 공식 템플릿(`video_minimax_h3_r2v`)을 기반으로 했다: res_multistep, simple 스케줄, 별도 sigma shift 없음.

## 실행 예시
아래 예시는 생성까지 실행하지 않았다. 로컬 서버에서 참조 2장 업로드 + 나머지 슬롯 placeholder 처리 후 프롬프트 검증까지 했고, 모델 파일 부재 외의 오류는 없었다.

`$skill`은 SKILL.md의 스킬 경로입니다.

참조 2장:
```powershell
uv run python "$skill/run_workflow.py" VideoGeneration.json `
  --var "prompt=Use <Picture 1> as the main character standing on <Picture 2>. The camera slowly orbits as the wind blows her cape; distant thunder and wind sound." `
  --var ref_count=2 --var "ref1_image=./input/hero.png" --var "ref2_image=./input/rooftop.png" `
  --var width=864 --var height=480 --var duration=5 --var turbo=true `
  --var savepath=video/hero --out ./output/video
```

텍스트만:
```powershell
uv run python "$skill/run_workflow.py" VideoGeneration.json `
  --var "prompt=A paper boat drifting down a rain-soaked street gutter at night, neon reflections, rain and distant traffic sounds." `
  --var ref_count=0 --var savepath=video/boat --out ./output/video
```
