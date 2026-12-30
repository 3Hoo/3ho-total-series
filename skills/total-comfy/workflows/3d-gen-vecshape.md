# 3d-gen-vecshape

## 용도
빠른 단일뷰 형태 탐색용입니다. 본제작 생성 초벌의 기본은 [TRELLIS.2 visualbruno SV](3d-gen-trellis2-visualbruno.md)입니다.

## 입력 설명
`image`: 이미지 1장. `RemoveBackground`는 기본값 `true`에서 BiRefNet으로 마스크를 만들고, `false`에서 입력 이미지의 알파 채널을 마스크로 사용합니다. CLI에서는 `--var "RemoveBackground=false"`로 지정합니다. 시드는 `VecShapeSampler`에서 지정합니다. `SavePath`는 저장 접두사.

## 출력 설명
`Save3DAdvanced` #11. VecShape 디코더의 메시를 별도 복구 없이 저장합니다. 생성물은 형상용 GLB이며 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
[설치 안내](../install.md)에 따라 `install_nodes.ps1 -Only ComfyUI-VecShape`와 `install_models.ps1 -Only vecshape`를 실행하면 [VecShape 커스텀 노드](https://github.com/Mstafa-awad/VecShape-ComfyUI-nodes), 완성된 INT8 가중치(`VecShape_int8`), DINOv2-L(`facebook/dinov2-large`), BiRefNet을 설치하고 `-ModelsDir` 분리 시 링크까지 연결합니다. 원본 다운로드나 로컬 변환은 필요하지 않습니다.

번들 `VecShapeModelLoader` #7은 `VecShape_int8`과 `decoder_attention=sage`를 선택합니다. SageAttention이 없으면 SDPA로 실행합니다. 샘플러와 디코더의 `keep_on_gpu`는 Windows INT8 CPU 오프로딩 충돌을 피하기 위해 켜져 있으므로, VRAM을 많이 쓰는 작업과 동시에 돌리지 않습니다.

참조에 없던 부위가 초벌에 붙거나 자세가 어긋나면 시드를 바꾸기 전에 `VecShapeSampler` #8의 `condition_image` 출력(전처리 후 모델에 전달되는 이미지)을 `Preview Image`에 연결해 확인합니다. 자동 마스크가 배경을 남겼다면 실제 투명 배경이 있는 RGBA 입력과 `RemoveBackground=false`를 사용합니다. RGBA라는 파일 형식만으로 배경이 투명하다는 뜻은 아닙니다. Direct3D-V3에 넘기기 전에는 초벌을 수평 정면에서 참조 이미지와 비교합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-gen-vecshape.json --var "image=front.png" --out ./output/review

uv run python "$skill/run_workflow.py" 3d-gen-vecshape.json --var "image=front-cutout.png" `
  --var "RemoveBackground=false" --var seed=177 --out ./output/review
```
