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

## 4. Phase 2: Post-AR UV 심(Seam) 예측 및 아티스트 기준 언랩 (v3 고도화 완료)

현재 학습 환경(RTX 5070 Ti 16GB / 원격 RTX 3090 24GB · 세션 12시간)에서는 AR 트랜스포머 시퀀스(`max_seq_len=8,192`) 안에 UV 좌표나 UV 심 토큰을 직접 포함하지 않고, **2단계 분리 파이프라인**으로 구현·검증했습니다.

1. **상용 게임·애니메 헤드 좋은 UV 기준 연구 (`SeamGPT`, `ArtUV`, `PartUV`, `SeamCrafter`, `MeshTailor`, `SeamFlow`):**
   - 단순 Conformal Stretch 최소화만으로는 아티스트 UV에 못 미침. 실무 4대 핵심 기준은 **(a) 전면부 가시성 무결점** (코/볼/이마 위 절단 금지, 뒤통수 정중선·귀 뒤·목·두피 경계로 숨김), **(b) 닫힌 심 루프 & 적은 아일랜드 파편화** (`deg-1` 끊긴 스퍼 억제), **(c) X=0 좌우 대칭 일관성**, **(d) 정립(Upright) 히어로 페이스 아일랜드 + 텍셀 밀도 우선 배분**입니다.
2. **UV 심 학습 코퍼스 v3 (`data/uv_seam_corpus/`, [build_uv_seam_corpus.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/tools/build_uv_seam_corpus.py)):**
   - `DECIMATE(UNSUBDIV)` 전 `e.seam` 명시 마킹·추출 버그 수정으로 누락됐던 `human_base` 7종, `blender_studio` 6종(`rex`/`spring` 복구), `held_out_eval` 3종(`rain`/`snow` 복구)을 복원하고 `objaverse_cc`(30종), `ict_facekit`(1종), `vipe`(120종)를 추가해 총 **190종** (`train=178, val=6, test=3, held_out_eval=3`)을 구축했습니다.
3. **UVSeamEdgeGNN v3 하이브리드 아키텍처 (`2,240,033` params, [edge_gnn.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/total_head/uv/edge_gnn.py), [train_uv_gnn.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/total_head/uv/train_uv_gnn.py)):**
   - **22차원** 에지 기하·아티스트 단서 특징 + 6계층 Gated Edge Message-Passing + **전역 Multi-Head Self-Attention 2계층**(`global_attn_every=3, n_heads=4`)으로 6-hop 시야 한계를 넘어 전역 관상·귀 루프·정중선 대칭을 직접 학습합니다.
   - **과적합 방지 정규화:** 6x 3D 형태·기울기 증강 + 온라인 연속 특징 노이즈 + 50% X-Mirror 반전 + DropEdge(`0.10`) + BCE label smoothing(`0.03`) + Weight Decay(`0.05`) + EMA(`0.985`) + `bf16` 혼합 정밀도 + 과밀(flooding) 방지 임계값 캘리브레이션(`--eval-only` 지원).
   - RTX 5070 Ti 100에폭 로컬 학습 (`best_epoch=55`, `best_thresh=0.625`): `val_loss`가 `1.0649 → 0.9531`로 안정 수렴(`v2` `1.3252` 과적합 해소), `val macro F1=0.3619` (`artist_score=0.6040`), `held_out_eval`: `amarillo F1=0.3576 (front=0.0074)`, `rain F1=0.2656`, `snow F1=0.2354`.
4. **그래프 후처리 & Blender LSCM 히어로 페이스 언랩 ([unwrap_blender.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/total_head/uv/unwrap_blender.py), [compare_artist_vs_pred_uv.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/tools/compare_artist_vs_pred_uv.py)):**
   - 양측 대칭 확률 블렌딩(`0.65/0.35`) → 스퍼 제거 & Dijkstra 브리징 → 과포장 셸 대칭 관상 Dinic 최소 컷 → `< 5` faces 파편 병합 → 닫힌 3D 컴포넌트 심 보장 → Blender 5.2 `LSCM` → `average_islands_scale()` → 히어로 페이스 `+Z → +V` 정립 회전 + `1.45x` 부스트 → `pack_islands(rotate=False)`.
   - **미공개 4종 헤드 v1 → v2 → v3 비교 ([artist_vs_pred_uv_summary.json](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/runs/uv-seam-gnn/artist_vs_pred_uv_summary.json)):**
     - `Amarillo` (Held-out): `F1` `0.2812 → 0.3563 → 0.3223`, `front_seam` `0.0714 → 0.1079 → 0.0000`, `area_std` `1.2682 → 1.3634 → 0.5163` (Artist LSCM `0.6348`보다 낮음), `stretch` `1.0916 → 1.0639 → 1.0488`, `coverage=0.5433`, `flipped=0`.
     - `Kite HxH` (Val): `F1` `0.8187 → 0.8354 → 0.9875` (`precision=1.0, recall=0.9753`), `seam_chamfer` `0.1021 → 0.0508 → 0.0012`, `front_seam=0.0`, `pred_sym=1.0`, `islands=8`, `flipped=0`.
     - `Victoria` (Test): `front_seam` `0.1014 → 0.0543 → 0.0128`, `area_std` `1.8632 → 0.9017 → 0.6301`, `face_texel_ratio=2.1685`, `islands=12`, `flipped=0`, 정립 대칭 얼굴 마스크 분리 달성.
     - `Dragon` (Test): `flipped` `99 → 9 → 13`, `zero_faces` `- → 12 → 0`, `islands=35` (Artist LSCM `47`), `pred_sym=0.7436`.

---

## 5. Option C Stage 1 브리지 & v2 검증 도구

- **Stage 1 정준 정규화 브리지 ([stage1_bridge.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/total_head/ar/stage1_bridge.py), [run_stage1_to_ar.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/tools/run_stage1_to_ar.py)):** `TRELLIS.2` / `VecShape` / `Hi3D`의 `.glb` (`+Y up, +Z front`)를 `+Z up, -Y front` 정준 좌표로 변환하고 벡터화 면적 가중 샘플링(`8,192` pts+normal)을 수행합니다 (`6.64M`-face TRELLIS.2 GLB 기준 Open3D vertex-clustering 프리뷰 포함 `7.26s`).
- **v2 8케이스·LOD 스윕 감사 ([run_ar_audit.py](file:///D:/AIProjects/3ho-my-ai-models/models/total-head/tools/run_ar_audit.py)):** `held_out_eval` 3종 + 미공개 리깅 3종 + `vipe`/`mpfb2` 테스트 2종 및 `--lod-sweep` (`half q800/1400/2400` + `full q1400`) 비교 시트 생성.
