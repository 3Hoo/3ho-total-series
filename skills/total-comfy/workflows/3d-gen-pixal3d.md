# 3d-gen-pixal3d

## 용도
Pixal3D 단일뷰 초벌 형상

## 입력 설명
`image`: 이미지 1장. `RemoveBackground=true`는 BiRefNet, `false`는 투명 PNG 알파. `seed`: 구조·형상 샘플링 시드. `SavePath`는 저장 접두사.

## 출력 설명
`Save3DAdvanced` #4450. 모델은 입력의 카메라 원근을 추정합니다. 생성물은 형상용 GLB이며 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
Pixal3D, TRELLIS.2 shape VAE, MoGe, BiRefNet이 필요합니다.

- 기본 카메라 추정에 쓰는 [MoGe2 가중치](https://huggingface.co/microsoft/moge-2-vitl-normal)는 CC-BY-NC-SA-4.0입니다. 상용 작업에서 기본 그래프를 그대로 실행하지 마세요. CLI에서는 `--set 4402.inputs.camera_angle_x=20.0`처럼 이미지의 수평 화각(도)을 지정해 카메라 추정 연결을 끊습니다. 아래 20°는 예시이며, 실제 카메라에 맞춰야 합니다. UI에서는 같은 입력의 연결을 직접 해제합니다.
- `ComfyUI-Trellis2`의 Pixal3D 경로는 고정 버전에서 `Trellis2ImageCondGenerator`가 `Ruicheng/moge-2-vitl`을 직접 호출하므로 제외합니다. 위 화각 지정은 ComfyUI 내장 노드에만 해당합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-gen-pixal3d.json --var "image=front.png" --set 4402.inputs.camera_angle_x=20.0 --out ./output/review
```
