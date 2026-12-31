# video-long-wan22-svi

## 용도
시작 이미지에서 출발해 Wan 2.2 I2V + SVI 2 Pro로 영상을 계속 이어 만든다. 앞 구간의 마지막 latent가 움직임을 넘겨주고, 기준 이미지가 인물과 색을 유지한다. 3D 가이드가 필요한 장면은 [video-guide-wan22-vace](video-guide-wan22-vace.md)를 쓴다.
기본 모델은 Apache-2.0이다. 추가 LoRA나 성인용 모델은 파일마다 사용권을 확인한다.

## 입력 설명
- `anchor_image`: 시작 이미지. 모든 구간에서 같은 이미지를 준다. 같은 비율로 준비하며, 다르면 가운데를 자른다.
- `prompt`, `negative`, `width`, `height`(16의 배수), `frames`(4n+1, 기본 81 = 약 5초), `savepath`
- `seed`: **구간마다 다르게** 준다. 같으면 움직임이 반복된다.
- `continue`, `prev_latent`: 두 번째 구간부터 `true`로 하고 앞 구간의 `LATENT` 값을 준다.
- `turbo=true`, `steps=4`, `split_step=2`: 4스텝 가속. **느린 동작처럼 보이면** `turbo_high_strength`를 1.3–1.5로 올리거나 `turbo=false steps=20 split_step=10 cfg_high=3.5 cfg_low=3.5`를 쓴다.
- `use_extra_lora`, `extra_lora_high`, `extra_lora_low`, `extra_lora_strength`: 추가 LoRA(high·low 한 쌍)
- `unet_high`, `unet_low`: 다른 Wan 2.2 I2V 모델 한 쌍

## 출력 설명
겹치는 5프레임을 잘라 낸 16fps 무음 MP4와 다음 구간용 `.latent`. 소리는 [audio-from-video-minimaxh3](audio-from-video-minimaxh3.md)로 따로 만들고, 24fps 이상과 고해상도는 [영상 후처리](video-postprocess.md)로 바꾼다.

## 실행 환경·주의사항
모델 그룹 `wan22-svi`(36.7 GiB). 커스텀 노드 KJNodes. **모델을 설치하기 전이라 실제로 실행하지 않았다.** 서버 검증에서 빠진 것은 모델 파일뿐이었다.

## 실행 예시
미실행 예시:
```powershell
uv run python "$skill/run_workflow.py" video-long-wan22-svi.json --var anchor_image=./input/start.png `
  --var "prompt=The woman runs fast toward the camera, camera tracking backwards." --var savepath=video/run1 --timeout 1800 --out ./output/run
```
