# TotalHead 원격 Linux RTX 3090 (24GB) 학습 & Google Drive 연동 가이드

로컬 Windows 환경(RTX 5070 Ti 16GB)과 격리된 원격 **Linux RTX 3090 (24GB VRAM, 32GB RAM, 12시간 세션 제한)** 서버 간에 데이터·코드·체크포인트를 안전하게 주고받기 위한 절차입니다.

---

## 1. Windows 로컬에서 전송 번들 생성

단위 테스트 및 데이터셋 검증이 끝난 상태에서 아래를 실행합니다. (`data/raw/`, `renders/`, `.blend`, `.vrm`, 개인 진단 이미지는 자동으로 제외됩니다.)

```powershell
& "D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install/python_embeded/python.exe" `
  D:\AIProjects\3ho-my-ai-models\models\total-head\scripts\package_for_linux.py `
  --tag v3 `
  --include-ckpt D:\AIProjects\3ho-my-ai-models\models\total-head\runs\totalhead-base-v3\best.pt
```

생성 결과물 (`models/total-head/transfer/`):
- `totalhead-code-v3.tar.gz` — `total_head/`, `tools/`, `tests/`, `scripts/`, `docs/`
- `totalhead-data-v3.tar.gz` — 아키타입 `.npz` + ICT/VIPE/Warped/Eval `samples/` + `tokens/` + `tokens_aug/`
- `totalhead-ckpt-v3.tar.gz` — 선택적으로 포함한 `.pt` 체크포인트 (`checkpoints/`)
- `manifest-v3.sha256` — 무결성 검증용 SHA-256 해시 목록
- `gdrive_manifest-v3.json` — 파일별 Drive ID 기입용 템플릿

---

## 2. Google Drive 업로드 (택 1)

- **방법 A (브라우저 업로드):** Google Drive에 새 폴더(예: `totalhead-v3`)를 만들고 `transfer/` 안의 `.tar.gz` + `manifest-v3.sha256` 파일을 올린 뒤 폴더를 **"링크가 있는 모든 사용자 - 뷰어"**로 공유하고 폴더 URL의 ID를 복사합니다.
- **방법 B (`rclone`):** 로컬에 `rclone`이 설정되어 있으면 아래 한 줄로 업로드합니다.
  ```bash
  rclone copy models/total-head/transfer gdrive:totalhead-v3 --progress
  ```

---

## 3. Linux RTX 3090 서버에서 다운로드 → 환경 구성 → 학습 (3단계)

```bash
# 1) Google Drive에서 다운로드 + SHA-256 검증 + 압축 해제
# (방법 A: 폴더 ID 사용)
bash download_from_gdrive.sh --folder-id <GDRIVE_FOLDER_ID> --dest ./total-head-work
# (방법 B: rclone 사용 시)
# bash download_from_gdrive.sh --rclone-remote gdrive:totalhead-v3 --dest ./total-head-work

# 2) 환경 구성 + CUDA BF16 + 유닛 테스트 확인
cd total-head-work
bash scripts/linux_bootstrap.sh
# (RunPod/Docker 등 시스템 PyTorch가 이미 깔려 있다면 --use-system-torch 추가)
# bash scripts/linux_bootstrap.sh --use-system-torch

# 3) RTX 3090 학습 실행 (12시간 제한 대비 11.2시간 자동 안전 종료 + 결과 패키징)
bash scripts/train_linux_3090.sh totalhead-base-v3-3090
```

---

## 3-B. Option C `TotalHead-AR v2` (55M 네이티브 쿼드 리토포 · 이중 대칭/쿼드수 제어) 원격 학습

1. **Windows에서 AR v2 전용 전송 번들 생성 (`--mode ar`):**
   ```powershell
   & "D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install/python_embeded/python.exe" `
     D:\AIProjects\3ho-my-ai-models\models\total-head\scripts\package_for_linux.py `
     --tag ar-v2 --mode ar
   ```
2. **Linux RTX 3090 서버에서 다운로드 → 환경 구성 → Full AR v2(55M) 120 에폭 학습:**
   ```bash
   bash download_from_gdrive.sh --folder-id <GDRIVE_FOLDER_ID> --dest ./total-head-ar-v2
   cd total-head-ar-v2
   bash scripts/linux_bootstrap.sh
   bash scripts/train_ar_linux_3090.sh totalhead-ar-v2-3090
   ```
   - `train_ar_linux_3090.sh`는 `d_model=512, n_layers=12, n_heads=8, max_seq_len=8192, batch_size=2, grad_accum=8, --grad-ckpt` 구성으로 24GB VRAM 내에서 안정적으로 학습하고, `11.2시간` 도달 시 자동 저장·압축 후 종료합니다.
   - 학습 중 매 20에폭(`PREVIEW_EVERY=20`)마다 `runs/<RUN_NAME>/previews/epXXX_half.obj` 및 `epXXX_full.obj`(+`.npz`)가 자동 저장되며, [pack_results.sh](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/scripts/pack_results.sh)가 결과 아카이브에 함께 묶어 줍니다.

---

## 3-C. Hugging Face Private Dataset (`3Ho/totalhead-ar-v2`) 연동 워크플로우 (권장)

Google Drive OAuth 브라우저 인증 없이 Hugging Face Private Dataset을 통해 번들 다운로드 및 결과 자동 업로드를 수행합니다.

```bash
export HF_TOKEN="<YOUR_HF_WRITE_TOKEN>"

# 1) 부트스트랩 스크립트만 먼저 받고 실행 (다운로드 + SHA-256 검증 + 압축 해제)
curl -fL -H "Authorization: Bearer ${HF_TOKEN}" \
  -o download_from_hf.sh \
  "https://huggingface.co/datasets/3Ho/totalhead-ar-v2/resolve/main/download_from_hf.sh"
bash download_from_hf.sh --repo 3Ho/totalhead-ar-v2 --tag ar-v2 --dest ./total-head-ar-v2

# 2) 환경 구성 + Full AR v2 (55M) 학습 + 완료 시 results/ 자동 업로드
cd total-head-ar-v2
bash scripts/linux_bootstrap.sh
HF_RESULTS_REPO="3Ho/totalhead-ar-v2" bash scripts/train_ar_linux_3090.sh totalhead-ar-v2-3090
```
   - 추론 예시:
     - 대칭 반쪽 + 목표 1,400쿼드: `python total_head/ar/infer_ar.py best.pt input.glb out.npz --sym half --target-quads 1400`
     - 비대칭 전체 생성: `python total_head/ar/infer_ar.py best.pt input.glb out.npz --sym full --target-quads 1600`

---

## 4. 12시간 세션 이어 학습 (`--resume`) & 결과 회수

1. `train_linux_3090.sh`는 `--max-hours 11.2`에 도달하면 검증을 수행하고 `latest.pt` / `best.pt`를 저장한 뒤 **정상 종료(exit 0)** 하고 `scripts/pack_results.sh`로 `transfer/totalhead-results-<RUN_NAME>-<TS>.tar.gz`를 자동 생성합니다.
2. 새 12시간 세션을 열었을 때 같은 디렉터리에서 아래를 그대로 다시 실행하면 `runs/<RUN_NAME>/latest.pt`를 자동 감지하여 이어서 학습합니다.
   ```bash
   cd total-head-work
   EPOCHS=120 bash scripts/train_linux_3090.sh totalhead-base-v3-3090
   ```
3. `RCLONE_DEST="gdrive:totalhead-v3/results"` 환경변수를 지정하고 실행하면 종료 시 결과 아카이브가 Google Drive로 자동 업로드됩니다.
4. Windows 로컬로 돌아온 뒤 `tar -xzf totalhead-results-*.tar.gz -C D:\AIProjects\3ho-my-ai-models\models\total-head` 후 `tools/run_audit_suite.py`로 Blender/ZZZ 품질 게이트를 재검증합니다.
