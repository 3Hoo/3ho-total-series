# 긴 영상 만들기

구간별 워크플로를 [`video_long.py`](../video_long.py)로 이어 실행한다. 대본 파일 하나로 전체를 만들고, 마음에 안 드는 구간부터 다시 만들 수 있다.

## 경로 선택

| 조건 | 엔진 | 워크플로 |
|---|---|---|
| 소리까지 함께, 화질과 움직임 우선. **MiniMax 라이선스 해결 필요** | `h3` | [video-long-minimaxh3](../workflows/video-long-minimaxh3.md) |
| 시작 이미지에서 길게, 사용권 우선 | `svi` | [video-long-wan22-svi](../workflows/video-long-wan22-svi.md) |
| 3D 가이드로 구도·카메라 고정, 사용권 우선 | `vace` | [video-guide-wan22-vace](../workflows/video-guide-wan22-vace.md) |

## 대본과 실행

```json
{
  "engine": "h3",
  "name": "fox",
  "vars": {"width": 864, "height": 480},
  "parts": [
    {"prompt": "A small orange fox trots through snow. Sound: soft paw steps, wind.", "duration": 4},
    {"prompt": "The same fox jumps over a frozen stream. Sound: quick steps, a splash of snow.", "duration": 4}
  ]
}
```

- `vars`는 모든 구간에 적용하고, `parts`의 같은 이름이 우선한다. 이름은 각 워크플로의 입력과 같다. `seed`를 빼면 구간 번호를 쓴다.
- 다음 구간에도 인물과 장소를 다시 적는다("The same fox ..."). 고정되는 것은 앞 구간의 마지막 몇 프레임뿐이다.
- 가이드는 전체 길이의 영상 하나를 `vars.guide_video`로 준다. 읽을 위치는 자동으로 계산한다.

```powershell
uv run python "$skill/video_long.py" fox.json --out ./output/fox            # 전체 생성
uv run python "$skill/video_long.py" fox.json --out ./output/fox --from 2   # 2번 구간부터 다시
```

결과는 `<name>_silent.mp4`(무음), `<name>_sound.flac`(소리), `<name>_preview.mp4`(확인용)이다. Wan은 무음 영상만 나온다. 중단된 작업은 같은 명령으로 이어서 실행한다. 로컬에 `ffmpeg`가 필요하다.

## 마무리 순서

1. 480p로 전체를 만들어 내용을 확정한다.
2. 소리를 바꾸거나 새로 입힌다: [audio-from-video-minimaxh3](../workflows/audio-from-video-minimaxh3.md)
3. 고해상도로 바꾼다: H3 latent가 있으면 [latent 업스케일](../workflows/video-upscale-minimaxh3-latent.md), 그 외에는 [영상 후처리](../workflows/video-postprocess.md)
4. 편집 도구에서 무음 영상과 FLAC을 합친다.

## 속도

- 같은 모델을 연달아 실행한다. 다른 워크플로가 끼면 약 35 GB를 다시 읽는다.
- cu128 서버는 `setup_once.sh`로 INT8 가속을 켠다. `--disable-comfy-compiler`는 Direct3D 1536 작업에만 쓴다.

RTX 6000 Ada, 864×480, H3 turbo에서 세 구간 12.25초를 만드는 데 109초가 걸렸다(모델이 올라온 상태, 합치기 포함).
