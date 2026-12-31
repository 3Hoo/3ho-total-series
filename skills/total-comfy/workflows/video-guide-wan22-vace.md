# video-guide-wan22-vace

## 용도
단순한 3D 장면으로 구도·카메라·동작을 정하고 Wan 2.2 Fun VACE로 완성 영상을 만든다. Depth·Pose·Canny 영상과 참조 이미지 한 장을 함께 쓸 수 있다. 가이드 없이 텍스트로도 생성한다. 기본 모델은 Apache-2.0이다.

## 입력 설명
- `guide_video`: **16fps** 가이드. [`render_depth_guide.py`](../render_depth_guide.py)에 `--fps 16`을 준다. `use_guide=false`면 텍스트만 쓴다.
- `guide_strength`: 기본 1.0. 낮추면 모델이 형태를 더 자유롭게 바꾼다.
- `use_ref`, `ref_image`: 캐릭터나 화풍 참조
- `prompt`, `negative`, `seed`, `width`, `height`(16의 배수), `frames`(4n+1, 기본 81), `savepath`
- `continue`, `prev_video`, `guide_start`: 이어 만들 때 앞 구간의 무음 MP4를 준다. 마지막 17프레임을 고정하고 이어 만든다. `guide_start`는 `지금까지 만든 프레임 − 17`.
- 가속·LoRA 입력은 [video-long-wan22-svi](video-long-wan22-svi.md#입력-설명)와 같다. 모델은 T2V 계열이므로 LoRA도 T2V용을 쓴다.

## 출력 설명
겹치는 17프레임을 잘라 낸 16fps 무음 MP4.

## 실행 환경·주의사항
- 모델 그룹 `wan22-vace`(40.1 GiB, `wan22-svi`와 5.5 GiB 공유). 커스텀 노드 KJNodes.
- 이 연장은 latent가 아니라 **픽셀 겹침** 방식이다. 구간이 많아지면 색과 선명도가 변할 수 있으니 짧은 장면에 쓴다.

## 실행 예시
RTX 6000 Ada, 832×480, turbo 4스텝에서 참조 이미지와 Depth 가이드로 49 + 32프레임 두 구간을 141초(모델 읽기 포함)에 만들었다. 기둥·인물·카메라가 모형을 따랐고 이음새의 밝기와 움직임도 유지됐다. 가이드 없는 텍스트 생성은 실행하지 않았다.

```powershell
blender -b blockout.blend --python-exit-code 1 --python "$skill/render_depth_guide.py" -- --out ./input/guide.mp4 --size 832x480 --fps 16
uv run python "$skill/run_workflow.py" video-guide-wan22-vace.json --var guide_video=./input/guide.mp4 `
  --var "prompt=A knight walks through a ruined cathedral toward the camera." --var savepath=video/knight --timeout 1800 --out ./output/knight
```
