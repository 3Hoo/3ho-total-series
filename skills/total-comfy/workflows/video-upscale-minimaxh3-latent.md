# video-upscale-minimaxh3-latent

## 용도
[video-long-minimaxh3](video-long-minimaxh3.md)가 남긴 latent를 디코딩하지 않고 키운 뒤 짧게 다시 샘플링한다. MP4만 있거나 1080p 이상으로 키울 때는 [영상 후처리](video-postprocess.md)를 쓴다.

> **사용권:** MiniMax H3 라이선스가 적용된다. [제한](video-long-minimaxh3.md#용도) 참고.

## 입력 설명
- `video_latent`, `audio_latent`: 키울 구간의 `경로 [output]`
- `prompt`: 그 구간을 만들 때 쓴 프롬프트
- `width`, `height`: 32의 배수이며 원본과 같은 비율(예: 864×480 → 1344×736)
- `sigmas`: 다시 그리는 강도. 기본 `0.63, 0.35, 0`. 첫 값을 낮출수록 원본에 가깝다.
- `continue`, `prev_up_latent`: 두 번째 구간부터 `true`로 하고, 앞 구간의 **업스케일된** latent(`*_up_*.latent`)를 준다.
- `seed`, `savepath`

## 출력 설명
겹치는 부분을 잘라 낸 무음 MP4와 다음 구간용 `*_up_*.latent`. 소리는 바뀌지 않으므로 원래 FLAC을 그대로 쓴다.

## 실행 환경·주의사항
모델 그룹 `video`, `video-long`. 기본 `sigmas`는 공개 사례의 값이며 다른 값과 비교하지 않았다.

## 실행 예시
RTX 6000 Ada에서 864×480 두 구간을 1344×736으로 키웠다. 8초 171초(모델 읽기 포함), 이어지는 6.4초 119초. 윤곽과 건물 디테일이 선명해졌고 이음새는 끊기지 않았다.

```powershell
uv run python "$skill/run_workflow.py" video-upscale-minimaxh3-latent.json --var "video_latent=video/fox1_video_00001_.latent [output]" `
  --var "audio_latent=video/fox1_audio_00001_.latent [output]" --var "prompt=A fox trots through snow." `
  --var width=1344 --var height=736 --var savepath=video/fox1_hd --timeout 3600 --out ./output/fox
```
