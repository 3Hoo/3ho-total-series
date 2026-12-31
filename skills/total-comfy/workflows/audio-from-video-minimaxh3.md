# audio-from-video-minimaxh3

## 용도
완성된 영상에 소리만 새로 만들어 입힌다. 영상 latent를 고정하고 소리 latent만 생성하므로 화면은 바뀌지 않는다. Wan처럼 소리가 없는 모델의 영상이나, 소리만 다시 뽑고 싶은 H3 영상에 쓴다.

> **사용권:** MiniMax H3 라이선스가 적용된다. [제한](video-long-minimaxh3.md#용도)을 먼저 확인한다. 조사한 다른 영상→소리 모델도 상용이나 한국 사용이 막혀 있다(ControlFoley·Woosh 가중치는 비상용, HunyuanVideo-Foley는 한국 제외).

## 입력 설명
- `input_video`: 로컬 경로(자동 업로드) 또는 서버의 `경로 [output]`. fps는 자유이며 최대 약 150초.
- `prompt`: 장면과 `Sound:` 뒤에 원하는 소리. 음악을 빼려면 `No music.`을 적는다.
- `seed`, `steps`(기본 8), `megapixels`(분석용 화면 크기, 기본 0.3), `savepath`

## 출력 설명
영상과 길이가 같은 **FLAC**과, 원본 화면에 새 소리를 붙인 확인용 MP4. 최종 합성에는 FLAC을 쓴다.

## 실행 환경·주의사항
모델 그룹 `video`, `video-long`(RIFE). 커스텀 노드 KJNodes와 3HoComfyCustomNodes. 약 15초가 넘으면 앞 구간의 소리를 이어받는 창으로 나눠 생성한다. 대사의 입 모양 일치는 보장하지 않는다.

## 실행 예시
RTX 6000 Ada에서 864×480·24fps·22.9초 영상을 292.6초에 처리했고 소리 길이는 22.875초로 같았다. Wan의 16fps·9.8초 영상도 114초에 처리했다. 장면과 소리가 맞는지는 사람이 들어 확인해야 한다.

```powershell
uv run python "$skill/run_workflow.py" audio-from-video-minimaxh3.json --var input_video=./output/final.mp4 `
  --var "prompt=A woman runs through rain. Sound: splashing footsteps, rain. No music." --timeout 1800 --out ./output/sound
```
