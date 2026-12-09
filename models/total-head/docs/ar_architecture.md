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

## 4. 향후 단계 (Phase 2): Post-AR UV 심(Seam) 예측 및 언랩 로드맵

현재 학습 환경(RTX 5070 Ti 16GB / 원격 RTX 3090 24GB · 세션 12시간)에서는 AR 트랜스포머 시퀀스(`max_seq_len=6,144~8,192`) 안에 UV 좌표나 UV 심 토큰을 직접 포함하지 않습니다. UV 토큰을 AR에 섞으면 시퀀스 길이·엔트로피가 증가해 기하 정밀도와 루프 수렴이 저하되며, AR 예측 오차로 UV 삼각형 뒤집힘(flip)이나 겹침(overlap)이 발생할 수 있기 때문입니다.

대신 **2단계 분리 파이프라인**으로 안전하게 확장합니다.

1. **데이터 수집 단계 선제 확보 (현재 완료, AR 학습 비용 0):**
   - [curate_rigged_heads.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/tools/curate_rigged_heads.py)가 glTF `.glb` 임포트 직후 `remove_doubles` 이전에 웰딩될 UV 분할 경계(`boundary_pair_counts >= 2`), `e.seam`, 공유 에지 UV 점프(`> 1e-4`)를 추출해 모든 `.npz` 파일의 `uv_seam_edges` (`(E_seam, 2) int32`) 필드에 저장합니다.
2. **Phase 2 — 경량 Post-AR Edge-GNN (~1~2M params, RTX 5070 Ti ~10분 학습):**
   - `TotalHead-AR v2`가 생성한 `Skin` (`part == 0`) 쿼드 메시의 각 에지(양면 노멀 각도·곡률·정준 위치·루프 방향·경계 거리 특징)를 입력받아, 아티스트 UV 심 위치(귀 뒤, 목 아래, 정수리, 눈/입 주변) 확률을 이진 분류합니다.
   - 예측된 심을 Blender `LSCM` / `ABF++` 언랩에 전달해 **UV 겹침 0% + 아티스트와 동일한 아일랜드 분할**을 생성합니다.
3. **분리 파츠(`Eye_L`, `Eye_R`, `Brow_Lash`, `Oral`) 결정론적 UV:**
   - 눈 시트·눈썹 카드는 정준 좌표계 평면/곡면 정규 투영(`0..1` 그리드)으로 별도 학습 없이 즉시 눈동자 텍스처를 입힐 수 있게 처리합니다.
