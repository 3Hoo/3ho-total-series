# video-long-minimaxh3

## 용도
MiniMax H3로 영상을 원하는 길이까지 이어서 만든다. 텍스트, 참조 이미지, 3D 가이드(Depth·Pose·Canny)를 쓸 수 있다.
앞 구간의 **영상·소리 latent 끝 39프레임을 그대로 복사해 고정**하고 뒤를 생성한다. 마지막 프레임 이미지를 다시 넣는 방식이 아니므로 움직임과 소리가 그대로 이어진다.
여러 구간을 한 번에 만들 때는 [`video_long.py`](../video_long.py)를 쓴다.

> **사용권:** MiniMax H3 커뮤니티 라이선스는 한국·미국·EU·영국을 제외하며 결과물 사용에도 적용된다. 파인튜닝 모델과 LoRA도 같다. 별도 계약 없이 본제작에 쓰지 않는다. 대안은 [Wan 2.2 연장](video-long-wan22-svi.md)이다.

## 입력 설명
- `prompt`, `seed`, `width`, `height`(32의 배수. 1344×768 근처가 원본 품질), `savepath`
- `duration`: 새로 만들 길이(초). 51프레임(2.125초) 단위로 맞춘다. 소리 latent와 길이가 정확히 맞아 여러 번 이어도 싱크가 밀리지 않는다. 한 구간은 5–10초를 권장한다.
- `continue`: 첫 구간은 `false`. 다음 구간은 `true`로 하고 앞 구간의 `prev_video_latent`, `prev_audio_latent`를 준다. 값은 실행기가 `LATENT`로 출력한 `경로 [output]`이다. 해상도는 앞 구간과 같아야 한다.
- `ref_count=0..3`, `ref1_image`~`ref3_image`: 프롬프트에서 `<Picture 1>`처럼 부른다.
- `use_guide`, `guide_video`(24fps), `guide_strength`(기본 1.0), `guide_start`: 가이드에서 읽기 시작할 프레임. 이어 만들 때는 `지금까지 만든 프레임 − 39`.
- `turbo=true`, `steps=4`: 초안용 4스텝 가속. 색이 과하고 털·피부가 뭉개진다. 완성본은 `turbo=false`, `steps=12`, `width=1344`, `height=768`을 쓴다([비교](../references/long-video.md#화질)). 참조를 더 정확히 따르게 하려면 `steps=20`.
- `use_extra_lora`, `extra_lora`(파일명), `extra_lora_strength`: 추가 LoRA 한 개.
- `unet`: 다른 H3 모델. 성인용 파인튜닝은 `unet=10Eros_Max_8stepTurbo_v1.0_ref2va_orthfix_int8.safetensors`, `turbo=false`, `steps=8`(모델 그룹 `video-h3-adult`).

## 출력 설명
- **무음 MP4**와 **소리 FLAC**을 따로 저장한다. 둘 다 앞 구간과 겹치는 39프레임을 잘라 낸 새 부분이라 순서대로 붙이면 된다.
- 다음 구간용 `*_video_*.latent`, `*_audio_*.latent`는 서버 `output`에 남는다. 이어 만들기나 [latent 업스케일](video-upscale-minimaxh3-latent.md)이 끝날 때까지 지우지 않는다.

## 실행 환경·주의사항
- 모델 그룹 `video`, `video-long`. ControlNet 파일은 `use_guide=false`여도 서버가 검사하므로 있어야 한다. 커스텀 노드는 KJNodes(Set/Get)만 쓴다.
- 쓰지 않는 영상·latent 입력은 `run_workflow.py`가 빈 파일로 채운다. ComfyUI 화면에서 처음 열 때는 실행기로 한 번 실행해 두면 같은 이름의 파일이 생긴다.
- 3D 가이드는 [`render_depth_guide.py`](../render_depth_guide.py)로 `.blend`에서 만든다.

## 실행 예시
RTX 6000 Ada 48GB, ComfyUI 0.48.0, torch 2.11 cu128, 864×480, turbo 4스텝에서 확인했다.
- 첫 구간 8초 61.7초, 이어 붙인 6.4초 61.0초(모델이 이미 올라온 상태). 다른 워크플로 뒤의 첫 실행은 모델을 다시 읽어 수 분이 더 걸릴 수 있다.
- 네 구간 22.9초에서 인물·의상·조명이 유지됐고, 이음새의 프레임 차이가 주변과 같았다.
- 참조 이미지 한 장(`ref_count=1`)으로 3.75초를 35.7초에 만들었고 대상이 유지됐다.
- Depth 가이드는 구도·인물 위치·카메라를 모형대로 따랐고, `guide_start`로 이어 만든 두 번째 구간도 같았다. Pose·Canny는 실행하지 않았다.
- 10Eros 8스텝은 일반 장면으로만 시험했다. 성인 장면의 품질은 확인하지 않았다.

```powershell
uv run python "$skill/run_workflow.py" video-long-minimaxh3.json --var "prompt=A fox trots through snow. Sound: soft steps, wind." `
  --var duration=6 --var savepath=video/fox1 --timeout 1800 --out ./output/fox
uv run python "$skill/run_workflow.py" video-long-minimaxh3.json --var "prompt=The same fox jumps over a stream. Sound: splash." `
  --var duration=6 --var continue=true --var "prev_video_latent=video/fox1_video_00001_.latent [output]" `
  --var "prev_audio_latent=video/fox1_audio_00001_.latent [output]" --var savepath=video/fox2 --timeout 1800 --out ./output/fox
```
