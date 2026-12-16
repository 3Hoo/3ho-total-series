# 3d-hair-hairdeck

## 용도

얼굴이 보이는 인간형 아니메 캐릭터 정면 한 장에서 가닥별 컬러 헤어카드와 보조 본 체인을 초벌로 생성한다. 전신 메시, 얼굴 없는 가발이나 비인간형 캐릭터는 이 경로의 대상이 아니다.

## 입력 설명

- `image`: `LoadImage` #1. 얼굴·앞머리·정수리·머리 끝이 모두 보이도록 자른 정면 이미지. 기본 그래프는 별도 마스크 없이 HairDeck의 전처리를 사용한다.
- `3.inputs.seed`: 가닥 형상과 체인의 생성 시드. 기본값 `0`. `3.inputs.steps`와 `3.inputs.cfg`는 각각 `50`과 `2.0`이다.

## 출력 설명

- `HairDeckSaveGLB` #4: 두상 프록시를 제외한 정적 헤어카드 GLB. UV와 꼭짓점 색을 저장한다.
- `HairDeckRiggedGLB` #5: 헤어만 들어 있는 스키닝 GLB. HairDeck의 기본 아바타 두상 프레임에 배치되며 아바타 본체는 내보내지 않는다. 생성된 체인이 있으면 `Head` 아래에 배치한다. GLB에는 자동 스프링 물리가 없고 시드에 따라 체인이 없을 수 있다.
- ComfyUI 서버 `output/hairdeck/`: 번호가 붙은 두 GLB와 `generation_*` 하위의 전처리 이미지, 카드·체인 JSON, `info.json`. CLI `--out`은 두 GLB를 내려받는다.

## 실행 환경·주의사항

`install_nodes`(`ComfyUI-HairDeck`)와 `install_models`(`[hairdeck]`, gated `facebook/sam3`·`facebook/dinov3-vitl16-pretrain-lvd1689m`용 `HF_TOKEN` 또는 `hf auth login` 필요)로 Windows·Linux 모두 자동 설치되며, 별도 `-ModelsDir` 사용 시 `<ComfyUI>/models/hairdeck` 링크가 자동 생성됩니다. `HairDeckRiggedGLB`의 `executable` 백엔드는 Blender 5.2(`PATH` 또는 Windows `Program Files\Blender Foundation`, Linux `setup_once.sh` 기본 포함)를 사용합니다. 그래프 실행 중에는 모델을 다운로드하지 않습니다(`auto_download=false`).

결과는 피팅 전 초벌이다. 두상과의 간섭, 정면·측면·후면의 카드 겹침, 색상과 두피 노출을 확인한다. 원본 내보내기가 만든 카드 내부 단면은 비매니폴드 엣지를 유발할 수 있으므로, 내부 면을 정리한 뒤 UV·웨이트를 다시 확인한다. 카드 전체를 통짜로 리메시하지 않는다. 스프링과 Unreal 동작은 별도 검증이다.

## 실행 예시

```powershell
uv run python "$skill/run_workflow.py" 3d-hair-hairdeck.json `
  --url http://127.0.0.1:8188 --var "image=./refs/portrait.png" `
  --set "3.inputs.seed=0" --out ./output/hairdeck
```

URL은 HairDeck 노드가 로드된 ComfyUI 주소다. UI에서는 `Character portrait`에 이미지를 선택하고 실행한다.
