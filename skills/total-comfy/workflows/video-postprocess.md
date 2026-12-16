# video-postprocess

## 용도
완성된 영상(예: `video-gen-minimaxh3`의 MP4)을 마무리할 때 사용한다. 순서는 **fps 변환 → 업스케일 → MP4 저장**이고, 오디오는 원본 트랙을 그대로 붙인다.
저해상도로 여러 번 생성해 고른 최종 영상에만 돌리는 용도다. 생성 모델과 따로 돌므로 실행 전에 [메모리 정리](system-clear-memory.md)으로 이전 워크플로의 모델을 내리는 것을 권장한다.

## 입력 설명
- `input_video` (또는 `video`): 원본 영상. 로컬 경로를 주면 자동 업로드된다.
- `target_fps`: 목표 fps(정수 권장, 최대 120). 기본 `0` = 원본 유지. 길이는 항상 유지된다.
  - 올릴 때: RIFE(`rife_v4.26`)로 `m`배 보간한 뒤 목표 시점의 프레임만 남긴다. `m`은 `m × 원본 fps`가 목표 fps의 배수가 되는 최솟값이다(24→48: 2, 24→30/60/120: 5). 16을 넘으면(24→25/50 등) 올림 배수로 보간하고 가장 가까운 프레임을 고르므로 미세한 타이밍 오차가 생긴다.
  - 내릴 때: 보간 없이 가장 가까운 프레임만 남긴다(24→12: 2프레임마다 1장).
- `tier`: 짧은 변 기준 목표 해상도. `off`(기본, 업스케일 안 함) / `1080` / `1440` / `2160`. 긴 변은 원본 비율을 따른다(864×480 → 1440이면 2592×1440).
- `upscaler`: `tier`가 `off`가 아닐 때만 쓴다.
  - `seedvr2`(기본): lanczos로 목표 크기까지 키운 뒤 SeedVR2 3B int8로 1-step 확산 복원한다. 디테일과 시간축 일관성이 좋지만 느리다. 480p급 AI 영상에서는 디테일을 과하게 만들어 낼 수 있다(공식 한계).
  - `rtx`: NVIDIA RTX Video Super Resolution(`ULTRA`, KJNodes `ImageResizeKJv2`의 `nvidia_rtx_vsr`). 프레임 단위라 빠르다. SDK 한계로 최대 4배까지만 키우고, 남은 배율은 lanczos로 처리한다(480p → 2160은 4배 후 lanczos). 현재 Linux 서버(드라이버 570.133)에서는 쓸 수 없다(아래 참고).
- `savepath`: `{ComfyUIRoot}/output` 하위 저장 경로. 기본 `video/postprocess`.

## 출력 설명
`SaveVideo`(format/codec `auto` = H.264 MP4)로 저장하고 `--out`으로 다운로드한다. 다음을 확인할 것.
- 해상도: 짧은 변 = `tier`
- fps = `target_fps`, 길이는 원본과 같을 것(±1프레임)
- 오디오 트랙 존재와 싱크

## 실행 환경·주의사항
- 모델: `models.txt`의 `[video-postprocess]` 섹션(약 3.7 GiB). RIFE와 SeedVR2 모델은 선택하지 않은 분기에서도 서버 검증을 받으므로 둘 다 설치되어 있어야 한다.
- 커스텀 노드: `FrameRateConvert3Ho`(3HoComfyCustomNodes), `ImageResizeKJv2`·Set/GetNode(KJNodes), `easy anythingIndexSwitch`(Easy-Use).
- `upscaler=rtx`는 `nvidia-vfx` 패키지가 필요하다. KJNodes가 실행 시점에만 import하므로 없어도 그래프 검증은 통과하고, `seedvr2`는 영향을 받지 않는다. Windows는 `nodes.txt`의 Comfy-Org/ComfyUI_Nvidia_VFX_Nodes 줄이 설치한다. `nvidia-vfx`는 CUDA 12.9 런타임을 내장해 torch cu128과 같이 쓸 수 있지만, NVIDIA 드라이버 Linux 570.190+(또는 580.82+) / Windows 570.65+와 Tensor Core GPU(RTX 20 이상)가 필요하다. 현재 Linux 서버는 570.133이라 설치하지 않는다.
- 실행 분기는 lazy다. `tier=off`면 두 업스케일러 모두 실행되지 않고, fps를 올리지 않으면 RIFE 모델을 로드하지 않는다.
- SeedVR2는 `SeedVR2TemporalChunk`(`auto`)로 남은 VRAM에 맞춰 시간축을 나누고, VAE는 tiled로 처리한다. 색 보정은 `lab`이다(노드 `SeedVR2PostProcessing`).
- RAM: 모든 프레임이 float32 텐서로 메모리에 올라간다. 8초 기준 2160p는 24fps에서 약 19 GB, 60fps에서 약 48 GB다. 2160p + 60fps는 서버 RAM(64 GB)의 한계에 가깝다.

## 실행 예시
Linux 서버(RTX 3090 24GB, 드라이버 570.133)에서 864×480·24fps·3초(72프레임)·AAC 테스트 클립으로 실행했다.
- `target_fps=30 tier=1080 upscaler=seedvr2`: 1944×1080·30fps·90프레임·3.0초, 오디오 3.0초 유지. 353초 소요(RIFE 5배 보간 약 6초, SeedVR2 청크 37프레임 단위). 8초 영상이면 대략 그 2.5배 이상을 예상한다.
- `target_fps=12 tier=off`: 864×480·12fps, 모델 로드 없이 1.5초.
- `upscaler=rtx`는 `nvidia-vfx`가 없는 이 서버에서 실행하지 않았다.

`$skill`은 SKILL.md의 스킬 경로다.

60fps + 1440p(SeedVR2):
```powershell
uv run python "$skill/run_workflow.py" video-postprocess.json `
  --var "input_video=./output/video/hero_00001_.mp4" `
  --var target_fps=60 --var tier=1440 --var upscaler=seedvr2 `
  --var savepath=video/hero_final --out ./output/video
```

빠른 2160p(RTX VSR, `nvidia-vfx`가 설치된 환경), fps 유지:
```powershell
uv run python "$skill/run_workflow.py" video-postprocess.json `
  --var "input_video=./output/video/hero_00001_.mp4" `
  --var tier=2160 --var upscaler=rtx --var savepath=video/hero_4k --out ./output/video
```
