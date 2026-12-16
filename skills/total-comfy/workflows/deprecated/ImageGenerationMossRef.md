# ImageGenerationMossRef

## 용도
같은 캐릭터의 레퍼런스 1~4장과 장면 프롬프트로 새 이미지를 생성한다. 기존 장면을 직접 수정할 때는 [ImageEdit](ImageEdit.md), 참조 없이 생성할 때는 [ImageGeneration](ImageGeneration.md)을 사용한다.

## 입력
- `prompt`: 포즈·카메라·표정·장소·조명 중심. 바꿀 의상이 있으면 구체적으로 적는다.
- `ref1_image`~`ref4_image`: 같은 캐릭터의 이미지. 첫 장은 필수다. `ref_count`(기본 1)를 실제 장수로 설정하고 1번부터 순서대로 채운다. 사진마다 얼굴·전신 등 서로 보완되는 정보를 주는 편이 좋다.
- `strength`: 참조 전체 영향(0~2, 기본 1). 0이면 참조 효과를 끈다. `fidelity`: 레퍼런스 세부 유지(0~1, 기본 1). 새 의상이 반영되지 않으면 **0.75 → 0.5** 순서로 내려 보되 정체성 변화도 확인한다.
- `weight_1`~`weight_4`: 참조들 사이의 상대 비중(0~2, 기본 1); 0인 참조는 제외한다. 참조가 하나면 가중치 대신 strength를 조정한다.
- `width`, `height`: 16의 배수, 기본 1024×1024. `seed`: 기본 0. `savepath`: 결과 PNG의 경로/파일명 접두사, 기본 `gen/snapref`.
- 참조 PNG의 투명 영역 또는 ComfyUI에서 칠한 마스크는 읽지 않는다. 기본 `background=auto`에서 마스크나 투명도가 없는 이미지는 `onnxruntime`이 있으면 isnetis로 배경을 제거한다. 없으면 전체 이미지가 참조되므로 배경이 섞일 수 있다.

## 참조의 한계
MOSS PRE1에는 **화풍만 / 캐릭터만 / 의상만** 모드가 없다. 캐릭터와 참조 화풍은 함께 따라오며 의상도 따라올 수 있다. Strength/Fidelity는 이 속성들을 독립적으로 제어하지 않는다. 마스크나 크롭은 불필요한 시각 단서를 줄일 뿐이다. 다른 사람의 의상 사진을 추가하면 캐릭터 특징도 섞일 수 있으므로, 의상 전이에는 별도 ImageEdit 단계를 쓴다.

## 실행 예시
RefBoard에서 `ComfyUI` 칩으로 `ImageGenerationMossRef.json`을 고른다. `ref1_image`부터 필요한 슬롯만 이미지 카드에 연결하고 `ref_count`를 맞춘다. CLI에서는 기존 러너가 꺼진 슬롯의 누락 파일을 검증용 placeholder로 바꾼다. ComfyUI UI에서 직접 실행한다면 서버 검증을 위해 꺼진 LoadImage에도 존재하는 파일을 지정할 수 있다. 해당 이미지는 ref_count 범위 밖이면 샘플러에 전달되지 않는다.

```powershell
uv run python "$skill/run_workflow.py" ImageGenerationMossRef.json `
  --var "prompt=sitting on a bench in a night market, three-quarter view, wearing a denim jacket" `
  --var "ref1_image=./refs/character.png" --var ref_count=1 --var fidelity=0.75 `
  --var seed=42 --var width=832 --var height=1216 `
  --var savepath=gen/snapref --out ./output/gen
```

## 설치 및 호환성
- `nodes.txt`의 SnapRef Moss와 기존 KJNodes/Easy-Use, `models.txt`의 `[moss-snapref]`가 필요하다. SnapRef 어댑터는 `models/snapref_moss/`에서 전용 노드로 읽는다. 일반 LoRA 로더를 쓰지 않는다.
- 배포 예제와 동일한 **MOSS-Image Base BF16 + Qwen 3.5 9B BF16 + FLUX.2 small VAE**, 28 steps, CFG 4, Euler/simple, SLG 22를 사용한다. 기존 MOSS SFT/Turbo 및 ImageEdit의 reference latent를 조합하지 않는다. 다른 프리셋과 파일을 분리해 기존 T2I 작업에는 이 노드나 모델이 필요 없다.
- [모델 카드](https://huggingface.co/0ppxnhximxr/SnapRef-Moss-PRE1) · [업스트림 ComfyUI 워크플로](https://huggingface.co/0ppxnhximxr/SnapRef-Moss-PRE1/blob/main/workflows/snapref_moss_advanced.json)
