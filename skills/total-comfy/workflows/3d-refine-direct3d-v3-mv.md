# 3d-refine-direct3d-v3-mv

## 용도
Direct3D-V3 1.1 4뷰 풀 캐스케이드(`512 → 1024 → 1536`) 형상 정제

## 입력 설명
- `MeshPath`: 네 참조 이미지와 방향·자세가 일치하는 초벌 GLB (+Z 정면, +Y 위).
- `front`, `back`, `left`, `right`: 메시와 정렬된 4뷰(좌우는 캐릭터 기준 `left=+X`, `right=-X`; 무외곽선 클레이·노멀 또는 플랫 셰이딩 권장).
- `RemoveBackground`: `true`면 BiRefNet으로 배경 제거, `false`면 네 투명 PNG 알파 채널 사용(내부 `InvertMask`로 전경=1 변환).
- `seed`: 샘플링 시드(기본 `42`).
- `SavePath`: 출력 저장 접두사.

로컬 메시는 자동 업로드되지 않습니다. UI에서는 서버 `ComfyUI/input/3d/`의 GLB를 선택하고(100 MB 초과 파일은 업로드 버튼 대신 직접 복사 후 새로고침해 `3d/파일명.glb` 선택), CLI에서는 `3d/파일명.glb` 또는 같은 서버 출력인 `3d/파일명.glb [output]`처럼 지정합니다.

## 출력 설명
`Save3DAdvanced` #23. ComfyUI 코어 내장 `Direct3DV3Conditioning`(`512`, 4뷰 동시 입력) → `Direct3DV3UpsampleStage`(`1024` → `1536`) → `Direct3DV3Decode` 캐스케이드가 지오메트리만 정제·저장합니다. 생성물은 형상용 GLB이며 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
- **요구사항·모델:** ComfyUI 코어 `master ≥ 6e6edc661`(PR `#18144`·`#18397`, `comfy-kitchen ≥ 0.2.43`) 내장 노드와 `install_models` `[direct3d-v3]`(`Comfy-Org/Direct3D-v3`의 `direct3d_v3_1.1_{512,1024,1536}_int8_convrot.safetensors`, `dino_v3_vit_h_bf16.safetensors`, `birefnet.safetensors`; `HF_TOKEN` 불필요)를 사용합니다.
- **기본값:** `512`(`12` steps) → `1024`(`12` steps) → `1536`(`10` steps), `euler`/`simple`, `cfg=4.0`. `512`부터 시작하는 풀 캐스케이드로 단일 스테이지(`1024`) 후두부 복셀 밴드 클리핑과 1뷰 정제의 뒷목 이음선 단차를 방지합니다.
- **전처리·메모리:** 초벌 메시(`TRELLIS.2 MV` 등)에 내부 이중벽이나 구멍이 있으면 `CuMesh` 구멍 메움 및 Dual-Contouring 내부 쉘 제거 후 투입하세요. 16 GB VRAM / 32 GB RAM Windows 환경에서는 `--disable-fast-disk --cache-none` 실행을 권장합니다.
- **Linux 서버 중단 위험:** ComfyUI 0.49.0·RTX 3090에서 4뷰 작업이 `1536` 단계 시작 때 `CUDA error: invalid argument`로 서버 프로세스를 종료시켰습니다. 다른 작업이 도는 서버에서는 실행하지 않습니다. `--disable-comfy-compiler`로 켠 서버에서는 다른 메시로 4뷰 작업이 약 40분 만에 끝났고, 단일 뷰 작업은 `1536` 단계에서 GPU 메모리 부족으로 실패했습니다(서버는 유지). torch가 cu130 미만이면 INT8 가속이 꺼져 느린 경로로 돕니다([검증 기록](../references/validation.md)).

### 1024에서 먼저 저장하기

내장 4뷰 그래프에 `--set '175.inputs.samples=["171",0]'`를 추가하면 디코더가 1024 샘플을 받습니다. `--dump-api`로 연결을 확인하고, 1536은 이 옵션을 빼고 다른 저장 접두사로 실행하세요. [권장 확장 경로](3d-refine-direct3d-v3-visualbruno-mv.md)는 `--var resolution=1024`를 사용합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-refine-direct3d-v3-mv.json --var "front=front.png" --var "back=back.png" --var "left=left.png" --var "right=right.png" --var "MeshPath=3d/asset.glb [output]" --out ./output/review
```
