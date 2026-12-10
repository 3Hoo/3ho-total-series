# TotalHead-AR 아키텍처 명세 (Option C — 1단계: 헤드 특화 네이티브 쿼드 자기회귀 리토폴로지)

## 1. Option C 전환 배경 및 전체 3단계
기존 `TotalHead v1~v3`는 고정 템플릿(`Akane` / `ICT`)에 정점 변위 `ΔV`를 회귀하는 **Template Deformation** 구조로, 입력 이미지와 템플릿 비율이 크게 다를 때 "이미 있는 메시를 문질러 맞추는" 한계가 있었습니다. 이를 해결하기 위해 **형태 생성(Stage 1)과 토폴로지 생성(Stage 2)을 분리**하는 Option C로 전환합니다.

1. **1단계 (`TotalHead-AR`, 현재 구현):** 고밀도 Highpoly / Point Cloud(+Normal)에서 **네이티브 쿼드 토폴로지**(`Skin`, `Eye_L`, `Eye_R`, `Brow_Lash`, `Oral`)를 토큰 단위로 처음부터 직접 생성하는 헤드 전용 자기회귀 트랜스포머 학습.
2. **2단계 (오픈 Noise→3D 결합 검증):** `TRELLIS` / `TRELLIS.2` / `TripoSG` 등 오픈 Flow Matching 모델로 단일 일러스트에서 자유 형상 3D 두상을 생성하고 `TotalHead-AR`에 통과시켜 End-to-End 파이프라인 입증.
3. **3단계 (Stage 1 헤드 특화 파인튜닝):** 가려진 이마·귀·안와·측면 두상 복원 품질을 끌어올리기 위한 Stage 1 두상 전용 추가 학습.

---

## 2. 핵심 설계 선택 및 문헌 대비 비교

| 항목 | 참고 문헌 (`BPT`, `QuadGPT`, `TreeMeshGPT`, `Mesh-Silksong`) | `TotalHead-AR` 설계 |
|---|---|---|
| **좌표 이산화** | `QuadGPT`: 1024-bin / `BPT`·`Mesh-Silksong`: `128³` Block(8³)-Offset(16³) | **`128³` Block(8³)-Offset(16³)** (`vocab_size=4626`, `<SYM_HALF>` 시 `X >= 0` 반쪽 256등분 해상도 / `<SYM_FULL>` 시 전체 `[-1, 1]` 이산화) |
| **대칭성 & 밀도 제어** | 단일 고정 대칭 또는 무조건부 생성 | **프리픽스 제어 토큰 + 연속 조건화**: `[BOS, <SYM_HALF\|FULL>, <QUAD_AUTO\|LOW\|MID\|HIGH>]` + `quad_cond_mlp(log1p(target_quads), has_target)` (15% Auto 드롭아웃 + Multi-LOD 쌍 학습) |
| **면 표현** | `QuadGPT`: 면당 고정 12토큰 패딩 블록<br>`BPT`/`Mesh-Silksong`: 패치·스트립 압축 | **네이티브 Quad-Strip + Block-Offset 압축** (`STRIP_START v0 v1` 이후 4토큰/쿼드, 평균 ~4.5 토큰/쿼드, `max_seq_len=8192`) |
| **대칭성 활용** | 일반 오브젝트는 대칭 가정 불가 | **이중 모드**: 기본 **`<SYM_HALF>`** (`bisect_plane(X=0)` 무공극 반쪽 추출 + `X=0` 용접 미러링·L/R 파츠 스왑) 및 비대칭 눈썹/흉터/표정용 **`<SYM_FULL>`** |
| **파츠 구조** | 단일 메시 위주 | **`<PART_0..4>` 명시적 분리 생성** (`skin`, `eye_left`, `eye_right`, `brow_lash`, `oral`) |
| **포인트 클라우드 인코더** | `Michelangelo` / `3DShape2VecSet` | **자체 `VecSetPointEncoder`** (FPS `M=256` 쿼리 + 4,096~8,192 포인트+노멀 Cross-Attn + 4× Self-Attn + `1× quad_cond_token` → `257` 컨디션 토큰, 외부 체크포인트 비의존) |
| **디코더** | Decoder-only Causal Transformer | **12L / d=512 / 8H Pre-RMSNorm SwiGLU + 1D RoPE + Cross-Attention (~55M params)** + KV-Cache(3-토큰 prefill) + **FSM 문법 마스크(0 구문 오류)** |

---

## 3. 다중 토폴로지·스타일 분리 파츠 합법 코퍼스 (`data/ar_corpus_v2/`)
단일 토폴로지 암기를 방지하기 위해 서로 다른 **203종 고유 토폴로지**(`train=1,481 / val=190 / test=149` + `held_out_eval=3`, 총 **1,823** 샘플; `<SYM_HALF>=1,399`, `<SYM_FULL>=424`; `<QUAD_LOW>=552`, `<QUAD_MID>=1,163`, `<QUAD_HIGH>=108`)를 결합하며, 모든 계열이 `train/val/test`에 고르게 배분됩니다.
- **Objaverse 검증 리깅 다중 스타일 24종 (`CC-BY-4.0` / `CC0`)**: 애니메(9)·모비안(8)·퍼리/앤스로(4)·게임 스타일라이즈드(3) — glTF 직후 추출한 `uv_seam_edges` 보존 + 3종 비공개 토폴로지(`Kite HxH`, `Nazo`, `Dragon`) val/test 분리
- **Objaverse 분리 눈 단독 헤드 2종 (`CC-BY-4.0`)**: `F3head`(퍼리) · `Goblin`(텍스처 의존 단일 메시 제외)
- **Blender Studio Film Rigs (`CC-BY-4.0`)**: `ellie`, `jay`, `phil`, `rex`, `spring`, `victoria`, `studio_sprite` 7종 상용급 영화 토폴로지 + 변형
- **VIPE Heroes Genesis (`CC-BY-4.0`)**: VRM 삼각형을 무손실 `join_triangles`로 쿼드 복원한 애니메 두상 159종 (+ Multi-LOD·비대칭 변형)
- **CC0 애니메·휴먼 (`Akane`, `Vitruvian`, `HumanBase` 7종, `MPFB2`)**: 눈 분리 휴먼·치비 토폴로지 (`MPFB2` 비중 ~12.6% 상한 캡)
- **ICT-FaceKit Clean LOD (`MIT`)**: `bisect_plane(X=0)` 무공극 목 루프 정리 케이지 + 160개 PCA 아이덴티티(+40 비대칭)
- **엄격 분리 평가셋 (`held_out_eval`)**: `amarillo-blender-chan` (`CC0`), `rain-v4` (`CC-BY`), `snow-v2` (`CC-BY`) — `Skin`에 내향 `SOLIDIFY(0.045)` 후 `REMESH(VOXEL)` 적용해 고밀도 하이폴리 셸 누락 해결

---

## 4. Phase 2: Post-AR UV 심(Seam) 예측 및 언랩 (구현 및 로컬 학습 완료)

현재 학습 환경(RTX 5070 Ti 16GB / 원격 RTX 3090 24GB · 세션 12시간)에서는 AR 트랜스포머 시퀀스(`max_seq_len=8,192`) 안에 UV 좌표나 UV 심 토큰을 직접 포함하지 않고, **2단계 분리 파이프라인**으로 구현·검증했습니다.

1. **UV 심 학습 코퍼스 (`data/uv_seam_corpus/`, [build_uv_seam_corpus.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/tools/build_uv_seam_corpus.py)):**
   - glTF/VRM 분할 경계·`e.seam`·UV 점프(`> 1e-4`) 기반 아티스트 실제 `Skin` UV 심 **75종** 구축 (`vipe 45`, `objaverse_*_rig 22`, `blender_studio 5`, `mpfb2 1`, `human_base 1`, `held_out_eval 1`).
2. **경량 Post-AR Edge-GNN (`2,477,185` params, [edge_gnn.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/total_head/uv/edge_gnn.py), [train_uv_gnn.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/total_head/uv/train_uv_gnn.py)):**
   - 16차원 회전·비율 일관 에지 기하 특징(`mid`, `|mx|`, `len`, `|dir|`, 이면각 `cos/sin`, 경계 여부, 노멀, 정규화 높이·반경) + 6계층 잔차 Gated Message-Passing + SwiGLU FFN.
   - RTX 5070 Ti 100에폭 로컬 학습 완료 (`best_epoch=70`, `best_thresh=0.55`): `val macro F1=0.3806` (비공개 애니메 리깅 `uv_rig_bf4635e8` *Kite HxH* **`F1=0.8235`**), `held_out_eval` `F1=0.272`.
3. **Blender `LSCM` 자동 언랩 & 체커보드 감사 ([unwrap_blender.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/total_head/uv/unwrap_blender.py)):**
   - 예측 심(`Skin`) + 최소 컷 백업 → Blender `uv.unwrap(method='CONFORMAL')` + `pack_islands`, 분리 파츠(`Eye_L/R`, `Brow_Lash`, `Oral`) 결정론적 XZ 직교 UV 투영.
   - 4종 미공개 헤드 감사 결과: `heldout_amarillo` (`islands=5`, `flipped=0/1484`), `heldout_rain` (`islands=19`, `flipped=4/1306`), `heldout_snow` (`islands=14`, `flipped=1/1282`), `Kite HxH` (`islands=1`, `flipped=0/984`).

---

## 5. Option C Stage 1 브리지 & v2 검증 도구

- **Stage 1 정준 정규화 브리지 ([stage1_bridge.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/total_head/ar/stage1_bridge.py), [run_stage1_to_ar.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/tools/run_stage1_to_ar.py)):** `TRELLIS.2` / `VecShape` / `Hi3D`의 `.glb` (`+Y up, +Z front`)를 `+Z up, -Y front` 정준 좌표로 변환하고 벡터화 면적 가중 샘플링(`8,192` pts+normal)을 수행합니다 (`6.64M`-face TRELLIS.2 GLB 기준 Open3D vertex-clustering 프리뷰 포함 `7.26s`).
- **v2 8케이스·LOD 스윕 감사 ([run_ar_audit.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/tools/run_ar_audit.py)):** `held_out_eval` 3종 + 미공개 리깅 3종 + `vipe`/`mpfb2` 테스트 2종 및 `--lod-sweep` (`half q800/1400/2400` + `full q1400`) 비교 시트 생성.
