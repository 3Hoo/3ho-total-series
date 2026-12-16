# TotalHead 2트랙(AI × 기하 알고리즘) 구현 명세

- **상태:** `done` (`M0–M7+` 및 **`T17 / Roadmap T5` 18채널 표정 · 3모드 분리 `Hair` · 단일 CLI · Unreal Engine 5.9 라이브 검증 졸업 완료**)
- **기능 명세:** [functional-spec.md](functional-spec.md)

## 1. 아키텍처 결정 기록 (ADR)

### ADR-01: 승인 마스터 위상·코너 UV 보존 + 미분 포아송 변형·고밀도 조형 하이브리드
- **결정:** 눈과 피부가 융합된 단일 덩어리를 생성한 뒤 사후 분할·리메시(`Stage1B PartSeg + QuadriFlow/QuadWild`)하거나 자유 시퀀스 AR(`TotalHead-AR`)로 면을 생성하지 않으며, 고정 위상 피팅 후 `UVSeamEdgeGNN + CONFORMAL`로 원본 UV를 덮어쓰지 않는다. 대신 **처음부터 5슬롯과 안면 루프·코너 UV(`uv0[F, 4, 2]`)가 검증된 승인 마스터**를 선택해 중립·고밀도 조형·케이지·표정을 단일 대응 관계로 연결한다.
  1. **AI 추론(`intent`):** 단일 가림 원화로부터 명시적 카메라, 아키타입 라우팅, 6채널 마스크(`0~4` 가시 파츠 + `5` 가림 마스크), 58점 순서 곡선과 신뢰도, 그리고 고정 마스터 위상 위에서 사전 분해된 **미분 포아송(Cholesky-cached Jacobian / 차분 좌표) 저주파 정점 변위 `dv[N, 3]` + 신뢰도 `v_conf[N]` + 10채널 표정 잔차 `expr_res[10, N, 3]`**를 예측한다.
  2. **Stage-1 고밀도 조형 & Stage-2 케이지(`assembly`):** 관측 곡선과 예측 변위·국소 강성으로 마스터를 TPS + 희소 라플라시안/강체 제약 피팅한 뒤, 분할 기저(`parent_face`, `parent_uv` 보존)로 고밀도 표면(`sculpt.npz`)을 구성한다. 여기에 가림이 제외된 유효 깊이·법선(및 필요 시 동일 정준 카메라에 정합되고 2D 눈·속눈썹 잉크가 제거된 맨머리 클레이 멀티뷰 외피 볼륨 증거)만 법선 방향으로 제한 반영하며, 안와·구강 보이드 복셀 폐합이나 타 슬롯 최근접 투영은 금지한다. 이후 분할 기저를 통해 제어 케이지(`cage.npz`)로 저주파 성분을 역투영하고 고주파는 베이크로 남긴다.
  3. **코너 UV·외관·리그:** 원본 코너 UV를 유지하고 경계 변경부만 보호 영역(정면 얼굴·눈가·입술) 심 추가 없이 SLIM(`MINIMUM_STRETCH`)으로 완화한다. 가림 마스크와 깊이 검사를 통과한 순수 피부만 알베도로 역투영(원화 눈·머리카락·그림자 혼입 차단)하고 좌우 광원 스윕 Face SDF와 로컬 변형 프레임 기반 10채널 리그를 결합한다.
- **근거:** 기존 실행 실측에서 단일 쉘 분할·리메시(`runs/e2e_v2_2`)는 홀드아웃 안구·구강 탈락(`LookLeft=0`)과 UV 반전 `39`면을 냈고, 자유 AR(`TotalHead-AR v2` 40에폭 평가)은 비다양체 `30~74`개를 냈으며, 고정 마스터 피팅 후 자동 UV 재전개(`runs/c_hairdeck_pilot` 및 `UVSeamEdgeGNN` Ellie 평가)는 쿼드율 `1.0`에도 UV 반전 `14`면과 전면 텍셀 밀도 저하(`0.387~0.547`)를 유발했다.

### ADR-02: 무공유 파일 인계 계약 (`total.head.intent/1`)
- **결정:** AI 트랙과 기하 알고리즘 트랙은 Python 인메모리 객체나 Blender 세션을 공유하지 않고 UTF-8 JSON 및 `allow_pickle=False` little-endian C-연속 NPZ 파일 계약으로만 연결한다.
  - `catalog.json` + `master.npz` (기하 → AI):
    - `catalog.json`: `master_id`, `family_id`, `archetype`, `topology_sha256`, `rights_id`, `loop_names` 및 소켓·허용 접촉 정의.
    - `master.npz`: `V0:f32[N,3]`, `faces:i32[F,4]`(삼각형은 `faces[f,3] == -1`), `face_slot:u8[F]`, `uv0:f32[F,4,2]`(삼각형일 때 `uv0[f,3,:] = 0`), `delta0:f32[10,N,3]`, `bone_id:i32[N,4]`, `weight:f32[N,4]`, `loop_offsets:i32[L+1]`, `loop_vid:i32[K]`.
  - `intent.json` + `intent.npz` (AI → 기하):
    - `intent.json`: 입력/체크포인트/마스터 해시, 카메라(`camera_to_canonical[4,4]`, `projection_gl[4,4]`, `confidence`), 실척 정보(`scale_source`, `center_m`, `scale_m`; 미확정 시 `null`), 상태 및 사유.
    - `intent.npz`: `route_p:f32[2]`(`0=anime_sheet`, `1=stylized_globe`), `masks:f16[6,H,W]`(`0~4` 가시 슬롯 + `5` 가림 마스크), `mask_valid:u8[6]`, `total_head.contracts.LANDMARK_SLICES` 순서를 따르는 `lm_px:f32[58,2]`·`lm_xyz:f32[58,3]`·`lm_conf:f32[58]`, `dv:f32[N,3]`, `v_conf:f32[N]`, `expr_res:f32[10,N,3]`, `expr_valid:u8[10]`, 선택적 정준 깊이·법선 묶음(`depth:f32[H,W]`, `normal:f16[H,W,3]`, `depth_valid:u8[H,W]`).
  - `sculpt.npz` + `cage.npz` + `bindings.json` (기하 → 발행/검증):
    - `sculpt.npz`: 분할 대응 고밀도 표면(`V:f32[M,3]`, `tri:i32[T,3]`, `slot:u8[T]`, `parent_face:i32[M]`, `parent_uv:f32[M,2]`).
    - `cage.npz`: 마스터 동형 최종 케이지(`V`, `faces`, `face_slot`, `uv`, `delta`, `bone_id`, `weight`).
    - `bindings.json`: 재질·색공간·엔진 드라이버 및 소켓(`owner`, `mate`, `socket_id`, `local_to_owner_m`[실척 미확정 시 `null`], `ring_order`, `tolerance_m`) 바인딩.
  - `asset.json` + `report.json` (발행/검증 산출물): 전체 상태(`preview | review_required | rejected | verified`), `engine_status`(`pending | verified | failed`), `blind_review_status`(`AC-05` 승인 여부), 실척 메타데이터, `.blend`/`.glb` 상대 경로 및 `AC-01~05` 판정 리포트.
  - 모든 단계 산출물은 `runs/<run_id>/<stage>/<input_hash>/` 임시 경로에 기록·검증 후 원자적으로 발행한다.

### ADR-03: 2인 분업 소유권 및 단일 작성자 격리
- **결정:** 두 작업 트랙의 강점과 하드웨어 부하(GPU 학습 vs CPU/Headless Blender 기하)가 겹치지 않도록 소유 경로를 분리한다.
  - **공통 조정 & 커스텀 AI 학습 트랙 (Hub 소유):**
    - 공통 계약·오케스트레이션 단독 소유: `total_head/contracts.py`, `total_head/gpu_lease.py`, `tools/build_head.py`, `docs/dev/e2e-training/*`.
    - AI 학습 전담 소유: `tools/audit_lineage.py`(권리·패밀리·마스터·체크포인트 누수 감사), `total_head/intent/*`, `tests/test_intent_model.py`.
  - **기하 · Blender · UV · 텍스처 · 리그 · 평가기 알고리즘 트랙 (Partner/Astra 소유):**
    - 기하·외관·리그·검증 전담 소유: `tools/eval_stage1.py`, `tools/eval_rig_texture.py`, `tools/eval_m3_holdout.py`, `total_head/assembly/*`, `total_head/retopo/*`, `total_head/uv/*`, `total_head/texture/*`, `total_head/rig/*`, `total_head/export_blender.py`, `tests/test_handoff.py`, `tests/test_assembly_solve.py`, `tests/test_rig_texture.py`, `tests/test_m3_critic_sockets.py`.
  - 동일 파일을 두 작업자가 동시에 편집하지 않으며, 병렬 대규모 구현 시 Git Worktree 분리를 병행한다.

### ADR-04: 단일 RTX 5070 Ti (16GB) 자원 큐 및 VLM 보조 경계
- **결정:**
  - **GPU 단일 리스 잠금:** 단일 로컬 머신(16GB VRAM, 32GB RAM)에서 모든 CUDA/ComfyUI/Blender GPU 작업은 프로세스 간 단일 리스 잠금(PID·생성시각 검증, 하위 프로세스 트리 종료 및 VRAM 반환 확인 후 다음 작업 개시, 운영 목표 상한 **GPU `14 GiB` / 시스템 RAM `26 GiB`**)을 거친다.
  - **학습 메모리·재개 규칙:** AI 학습은 고정 인코더 특징 캐시·BF16(학습 어댑터/마스터 파라미터는 FP32 유지)·그래디언트 체크포인팅·마이크로배치 1 누적을 기본으로 하며, 12시간 세션 내 재개를 위해 모델·optimizer·RNG·샘플러 위치·manifest 해시를 함께 저장한다.
  - **VLM×Blender 루프 경계:** VLM 시각 루프는 구조화된 진단 루브릭(`region | criterion & grade | reference fact | visible 3D difference | parameterized solver edit`)으로 한 패스에 최대 1~2개 결함만 지정해 보호 영역 외 국소 솔버 재시도(최대 2회, 미개선 또는 인접 영역 퇴행 시 직전 유효 케이지(`last good cage`)로 즉시 롤백 후 `review_required`)에만 사용하며 자동 합격 판정기로 쓰지 않는다.
  - **외부 레퍼런스 기법 채택 경계 (`AtlasField` / `svg-3d-design`):**
    - `AtlasField`(`arXiv:2612.08203`)의 표면 구조 연결성 지표(`False-Connection` 비허용 융합률, `False-Disconnection` 심 단절률, `Paired Geodesic Distortion`)를 평가기 구조 검증에 반영하고, 고정 마스터 UV 공간 위의 접선 도함수(`∂_u x, ∂_v x`) 미분 감독 및 UV Hilbert 순서 정렬을 AI 학습 개선 축으로 활용한다(향후 자유 위상 `TotalCloth`/`TotalProp` 장기 모델의 Continuous Atlas 기반 후보로 기록).
    - `svg-3d-design` 워크플로우에서 알파 컷아웃 투명 픽셀 RGB 할로·내부 구멍 사전 검수(`review_alpha`)와 국소 루브릭 롤백 규율만 채택하며, LLM 직접 기본 도형 조립은 캐릭터 품질 게이트에 따라 배제한다.

### ADR-05: `M6` 2단계 맨머리 하이폴리(`Direct3D-V3 1.1` 4뷰) → 무편향 표면 슬라이딩 리토폴로지 & `QuadLoom` 적용 경계
- **결정:**
  1. **Stage-1 고밀도 맨머리 조형(`AI Track`):** 원화로부터 `P-H3-Image` 무참조 2-Pass 편집(`ref_count=0`, `do_refine_prompt=false`: Pass-1 2D 아니메 2×2 맨머리 정규화 → Pass-2 잉크선·속눈썹·홍채 제거 무외곽선 NPR 클레이 2×2 시트) → `TRELLIS.2-4B MV` → `CuMesh` 구멍 메움 + Dual-Contouring 내부 이중벽 제거(`reconstruct_mesh_dc_quad`, `res=1024`, `remove_inner_faces=True`) → ComfyUI 코어(`master ≥ e9046258e`, `comfy-kitchen 0.2.43`, `comfy-aimdo 0.6.2`) 내장 **`Direct3D-V3 1.1` 4뷰 캐스케이드(`512 → 1024 → 1536`, `int8_convrot` + `dino_v3_vit_h_bf16`)** 로 360° 단일 쉘 하이폴리를 생성한다. 이어서 정규화 표면, 안구 돔 마스크(`hp_is_eyeball_dome`), 3D 시맨틱 커브, `C²` 베지어 속눈썹·눈썹, `512²` 안구 텍스처, 4뷰 직교 알베도를 담은 `total.head.stage1_highpoly_m6/1` 패킷을 발행한다.
  2. **Stage-2 Approach A 무편향 표면 슬라이딩 리토폴로지 & 파라메트릭 파츠 조립(`Geometry Track`):** `Skin`은 동심원 안면 루프·코너 UV·`TotalBody` 16정점 목 소켓 위상 그래프만 가져오되 마스터 형상 복원 탄성을 완전히 배제하고, 추출된 3D 시맨틱 커브 하드 구속 + 이중조화 초기화 + 비안구 하이폴리 표면(`hp_is_eyeball_dome == 0`) 위 접선 슬라이딩 BVH 투영과 내향 안와/입술 리세스 커프로 조형을 Stage-1 하이폴리에 밀착시킨다. `Eye_L/R`(오목 홍채 3D 안구), `Eyebrow_Eyelash`(`C²` 스윕 올쿼드 리본), `Oral`(내부 구강 포켓·치열·혀)은 아티스트 파츠 변형 없이 패킷 스펙으로부터 직접 올쿼드로 합성한다.
  3. **동명(同名) `QuadLoom` 프로젝트 2종의 적용 경계 분리:**
     - **`CloudyTabzy/QuadLoom 0.5.0`(`GPL-3.0-or-later`, Safe Rust `QuadWild-BiMDF`):** 얼굴 단독 리토포에서 제외하고 **`TotalCloth` / `TotalProp` 비소켓 파츠 올쿼드 리메시 백엔드**로 보존한다.
     - **`AidenZhao/QuadLoom`(`arXiv:2612.09587`, MIT, VLM 에이전틱 `bmesh` 리토폴로지 스킬):** VLM이 전체 쿼드를 1개씩 수작업 조립하는 런타임은 두상 본선에 채택하지 않고, 핵심 강점인 **Stage-1 하이폴리 좌표 격자 렌더 + 원화 기반 VLM 시맨틱 3D 커브 판독(Grounding)** 계층만 채택해 결정론적 무편향 표면 슬라이딩 솔버와 결합한다.
- **근거:** 동일 `StyleB` Stage-1 하이폴리 상의 실측에서 ① `CloudyTabzy/QuadLoom` `ORGANIC` 모드는 `15.7s` 만에 `3,136` 올쿼드(`0` tris, `nm=0`, 내부 `Valence-4 = 83.90%`)를 생성했으나 열린 눈·입 개구부를 `6~8`각형으로 거칠게 양자화하고 경계 포트 수 고정이 없으며 `face_set` 경계에서 `Valence-4`가 `47.33%`로 급락했고, ② `AidenZhao/QuadLoom`은 무템플릿으로 `1,822` 올쿼드(`pole_ratio = 3.84%`) 안면 루프를 구축했으나 단일 외피에 `35m 42.5s`(`18`라운드 · `157`회 툴 호출)가 소요되고 얇은 귓바퀴 양면 스냅 붕괴(`5`쌍 자기교차)·후경부 미커버(`coverage = 93.62% < 97%`)·단일 정적 OBJ 한계가 나타났다. 반면 VLM 시맨틱 3D 커브 판독 + 무편향 표면 슬라이딩 하이브리드(`Approach A`)는 Stage-2 솔브·베이킹·검증 `~24s` 내에 동심원 안면 루프·16정점 목 소켓·전면 밀착 파츠·하이폴리 밀착(`P95/D = 0.00848`)을 동시에 달성했다.

### ADR-06: M7 통짜 마스터 연결망 폐기 — 절차적 커브 오프셋 쿼드 띠 + 포트 잠금 Rust 크로스필드 솔버 (`Port-Locked QuadWild-BiMDF`, `ADR-05` Stage-2 상위 대체)
- **결정:**
  1. **통짜 마스터 그래프(`mint_v1` 등) 완전 폐기:** `Skin` 토폴로지·UV·페이셜 리그에서 사전 제작된 베이스 메시의 면 연결 배열·UV·하드코딩 정점 인덱스 참조를 `0%`로 제거한다(`total_head/retopo_m7/*`).
  2. **절차적 커브 오프셋 띠 + 등위면(`φ = 0`) 하이폴리 클리핑:** 타겟 하이폴리 위의 3D 곡선으로부터 ① 가변 $N$개 눈(`20`포트 × 동심 3링 + 내향 안검 선반), ② 가변 $M$개 입(`24`포트 × 동심 3링 + 볼록 내향 구강 포켓), ③ `16→32` 스텝업 목 소켓 칼라, ④ 하드서피스 모서리 양측 2열 베벨 스트립을 표면 접선 오프셋으로 즉석 생성하고, 외곽 포트 곡선의 매끄러운 부호 거리장(`φ = 0`) 선형 보간 클리핑으로 하이폴리 자유 곡면을 톱니 없는 열린 경계로 분리한다.
  3. **포트 잠금 Safe Rust 크로스필드 솔버 (`port-quadloom`):** `CloudyTabzy/QuadLoom 0.5.0`(`GPL-3.0-or-later`, Safe Rust `QuadWild-BiMDF`)의 `quad/{portlock,segments,quantize,target,mod}.rs`와 `symmetry.rs`를 확장하여 열린 경계 루프별 포트 좌표열(`LockedLoop`)의 정수 분할 수 잠금(`Segment::fixed_count`)·정확한 3D 포트 정점 핀 고정(`Hold::Fixed`)·얇은 귓바퀴 영역 국소 세밀 사이징(`SizingSphere`) 및 귓바퀴 외곽 능선 매끄러운 심 정렬(`seam_edges`, 첨단 정점 핀 분할 포함)을 지원한다.
  4. **무마스터 자동 UV & 루프/측지선 좌표 기반 가변 기관 리그:** 임의 연결성 올쿼드 메시에 대해 후두부 정중선·귀 기저부·내부 커프 심 자동 추출 + Blender LSCM 언랩(`uv_auto.py`)과 절차적 루프 좌표 $(r, \theta)$ 및 측지선 감쇠 기반 페이셜 셰이프키/스킨 가중치(`rig_and_organs_m7.py`)를 결합한다.
- **근거:** 통짜 마스터 그래프는 구멍 개수(위상 종수)와 부위별 정점 밀도가 고정되어 삼안(눈 3개)·엘프귀·의상·하드서피스·유기체 프롭으로 일반화할 수 없고, 반대로 순수 VLM `bmesh` 수작업(`AidenZhao/QuadLoom`)은 단일 외피에 `~36분`(`157`회 VLM 툴 호출)이 소요되며 얇은 귀에서 자기교차가 발생한다. `quadloom-core`의 법선 반구 보호(`FACING = -0.5`) 및 `Bi-MDF` 고정 세그먼트 유량(`fixed[s]`)에 포트 잠금(`LockedLoop`)과 절차적 커브 오프셋 띠를 결합함으로써 마스터 편향 `0%`·가변 위상·정돈된 크로스필드 격자·로컬 CPU 수 초 결정론 실행을 동시에 달성한다.

### ADR-07: `T5` 18채널 하위 호환 확장 · 분리 3모드 `Hair` 슬롯 · UE 5.9 Interchange 모프 복원 파이프라인 (`arena` 2계열 비교 채택)
- **Status:** accepted
- **Context:** `TotalHead` 단독 졸업을 위해 18채널 표정·3모드 분리 `Hair`·단일 CLI·UE 5.9 라이브 검증 설계를 두 독립 계열(`OpenAI gpt-6.2-sol xhigh` via `codex.cmd` 및 `Antigravity gemini-4-carbon high` 격리 세션)에 동일 중립 브리프로 병렬 의뢰했다. 두 아키텍트는 핵심 경계에서 수렴하며 다음 4개 사각지대를 공동으로 드러냈다:
  1. `tests/test_uv_rig_m7.py`와 M0–M6 테스트가 `EXPORT_CONTROL_CHANNELS` 10개, 5슬롯 튜플, `rig_and_organs_m7.py` AST import allowlist를 강제하므로 전역 상수 직접 변경이나 `retopo_m7/` 내부 외부 라이브러리 import는 회귀를 유발한다.
  2. `HairDeck/hairdeck/cards/mesh.py:ring_faces(n)`이 모든 중간 링(`1 <= i <= n-2`)에 내부 격막 삼각형을 생성해 비다양체 엣지를 만들며, `head_frame` 기준 원점이 VRoid 전면 `"Face"` 바운딩박스(`head_proxy` 중심보다 `+0.20W` 전방)여서 전체 두개골 바운딩박스에 맞추면 가발이 후방으로 밀리고 엘프귀 돌출 시 과대 스케일된다.
  3. UE 5.9 `GLTFAsset.cpp:324-375`(`GLTF::FAsset::GenerateNames`)는 다중 glTF `meshes[]`에 동일 모프 이름(`Blink_L` 등)이 중복 등장하면 **모든 모프 이름을 지우고 `{UniqueId}_{idx}_MorphTarget`으로 일괄 재작성**하며, 기본 `UInterchangeGenericAssetsPipeline`은 `recompute_normals=True`, `MorphThresholdPosition=0.015`(cm), `TC_Default` BC1 압축을 적용해 커스텀 노멀·미세 모프·`FaceSDF_Map`을 훼손한다.
  4. `head` 본 회전 시 `neck` 가중치를 가진 목 칼라 피부는 고정되므로 정지 자세 클리어런스만으로는 긴 옆머리·뒷머리 회전 관통을 막을 수 없다.
- **Decision:**
  1. `contracts.EXPORT_CONTROL_CHANNELS`(10)는 보존하고 `EXPORT_CONTROL_CHANNELS_M7_18`과 `build_organs_and_rig_m7(..., extended=False)` 옵트인 인자를 추가해 기존 `251`개 테스트를 무수정 통과시킨다. `Viseme_A/I/U/E/O`·`Angry/Sad/Surprised`는 구강 커프 `(1-t)^2` 핀치/돌출 감쇠 및 안구 반경 외향 클램프 + `_stand_off`로 동기화한다.
  2. `Hair` 서브시스템은 `total_head/hair/hair_slot.py`(`retopo_m7/` 외부)에 격리하고, `auto_hairdeck`는 로컬 `HairDeck` Head-Frame 카드를 귀·목 제외 맨 두개골 돔에 매핑(`R(x,y,z)=(x,-z,y)`)한 뒤 중간 링 격막 캡만 제거해 정점 인덱스 재정렬 없이 `nonmanifold=0` 2-다양체 튜브와 `Hair.png`·`HairGen_*` 본 체인을 보존하며, 18표정 × 9머리 회전 포즈 엔벨로프 클리어런스를 적용한다.
  3. `tools/extract_m6_stage1_packet.py`는 `allow_meshlib=False`(프로세스 격리 Blender 정리 + `total_core.sockets.CANONICAL_NECK_SOCKET_16V`)를 기본값으로 전환하고 `tools/build_head.py`에서 단일 CLI로 체이닝한다.
  4. UE 5.9(`$env:UE_ROOT`) 검증 워커는 `head.glb` JSON `targetNames`를 읽어 팩토리 실행 전 `UInterchangePipelineBase.scripted_execute_pipeline`으로 모프 이름을 복원하고 `recompute_normals=False`, `morph_threshold_position=0.0001`, `srgb=False` + `TC_MASKS`(`FaceSDF_Map`/`ILM_Mask_Map`), 전면 한정 깊이-두께 가드(`< 6 cm`, `dot(N, V) > 0.15`) 앞머리 눈썹 투과로 D3D12 실렌더 3종 시트를 검증한다.
- **Consequences:** 기존 `251`개 테스트·AST 경계를 100% 지키면서 `TotalHead`가 18채널 표정·3모드 분리 헤어·UE 5.9 라이브 검증까지 단독 완결된다. 대신 `Hair` 슬롯은 16색 스트립 아틀라스·`sim.bind` 웨이트 무손실 보존을 위해 닫힌 2-다양체 삼각형 튜브(`[Fh, 3]`)를 유지하며 `asset.json`에 `core_quad_fraction: 1.0`과 `hair_triangles`를 분리 기록한다.

---

## 2. AI 학습 목적함수 및 단계별 커리큘럼 (`Hub` 트랙 기술 명세)

최종 가동 정점 `P(a) = (V0 + dv) + Σ_k a_k (delta0_k + expr_res_k)`에 대해 내보내기 가능한 실제 포즈를 평가한다.

- **손실 구성 (`L = Σ_g λ_g · masked_mean(ℓ_g / s_g)`):**
  - 시작 가중치(`train` 미변형 마스터 오차 척도 `s_g`로 무차원 정규화): `λ_route=1.0`, `λ_shape=1.0`, `λ_proj=1.0`, `λ_motion=2.0`, `λ_contact=1.0`, `λ_reg=0.25`. 결손 라벨은 0벡터 정답으로 채우지 않고 분모에서 마스킹한다.
  - **구조·카메라·특징(`route + proj`):** 클래스 균형 아키타입 CE, 6채널 가시/가림 마스크 Dice, 58점 곡선 및 **실제 변형된 메시에서 추출한** 눈꺼풀/입술 투영 곡선 거리(가림 영역 `masks[5]` 제외). 좌우 반전 증강 시 이미지·정점 X부호·카메라·좌우 슬롯(`Eye_L/R`, `Blink_L/R`, `Smile_L/R`, `LookLeft/Right`)을 동시 치환한다.
  - **중립 조형(`shape`):** 대응 검증 자산은 정점 Huber, 비대응 자산은 동일 슬롯 내 면적 균등 표본 양방향 점-표면 거리 + 법선 코사인(후두부 면적이 눈·입 오차를 희석하지 않도록 영역 가중 분리). 신뢰도 `v_conf`는 재투영 잔차로 교정하되 전체 불확실 선언으로 손실을 회피하지 못하게 정규화한다.
  - **가동·접촉·안전성(`motion + contact + reg`):** 단일·중간·복합 포즈 `a`에서 개구량·입꼬리/눈썹 이동·홍채 중심 Huber + 눈 감김 자유연 밀착 및 눈 뜸 개방량 동시 감독(안구 후퇴·축소 및 입 봉합 지름길 차단) + 허용 접촉쌍 부호 거리 장벽 `[-d - ε]_+^2`(globe) / 레이어 깊이 순서 hinge(sheet) + 편측 제어 시 반대쪽 누출 벌점 + 목 소켓 링 이탈 및 국소 야코비안 접힘 벌점.
- **학습 순서:** ① 평가기 원본 왕복 교정 확인(`T2`) → ② 마스크·라우터·58점·카메라 + 포아송 중립 변위 워밍업 → ③ 표정·접촉 공동 미세조정 및 `dev` 최악 하위집단 기준 체크포인트 선정.

---

## 3. 작업 분해 및 진행 상태 (Tasks)

<!-- task:T1:start -->
### T1: Total 시리즈 & TotalHead 2트랙 아키텍처 Arena (`done`)
- **담당:** 공통 조정·AI 트랙(Hub) + 기하·Blender 트랙(Partner) 독립 설계 교차 비교.
- **결과:** 로컬 아카이브(`runs/arena_total_series/{common_brief,carbon_proposal,astra_proposal}.md`) 대조를 통해 승인 마스터 코너 UV 보존 + 미분 포아송 변형 + `total.head.intent/1` 무공유 인계 계약 및 AI 학습 트랙 × 기하 알고리즘 트랙 역할 분담(`ADR-01~04`) 확정.
<!-- task:T1:end -->

<!-- task:T2:start -->
### T2: M0 기준선 — 계보·권리 감사 & `total.head.intent/1` 스키마·왕복 평가기 교정 (`done`)
- **완료 결과 및 실측 근거:**
  - **Hub(공통·AI):** `total_head/contracts.py`(`total.head.intent/1`, Unreal `MSM_Unlit` / `Curve Atlas Shadow` 바인딩 규격), `total_head/gpu_lease.py`, `tools/audit_lineage.py`(`runs/m0_lineage_audit/clean_training_manifest_v1.json` — `678`건 누수 제로 패밀리 분할) 완료.
  - **Partner/Astra(기하·평가):** `runs/masters_v1/mint_v1` 정식 마스터 발행(`Skin` `1,738Q`, 전체 `3,994Q + 256T`, `2Q+T = 8,244`, 예산 위반 `0`) 및 `tools/eval_stage1.py` 3D 왕복 교정 통과(`runs/m0_eval_calibration/{report.json,calibration.png}`, `tests/test_handoff.py` `16 passed`).
  - **교정 바닥값:** `.blend` 및 빈 씬 `.glb` 재임포트에서 5슬롯 완전 보존, `nonmanifold=0`, `FC=0.0`, `FD=0.0`(`260` 심), 코너 UV 반전/0면적 `0`, 코너 UV 최대 오차 `5.96e-8`, 62포즈 최대 오차 `5.96e-8`, 편측 `Blink` 반대 눈 누출 `0.0`, 감김 간극 비율 `0.01374`; 음성 대조(좌우 스왑 `Blink` 상대오차 `1.0`, 오답 카메라 `IoU 0.827~0.890`, 독립 `dev` `StyleC` 대비 미변형 `mint_v1` `Skin P95/D = 0.1072`, 정면 `IoU = 0.7405`) 변별 확인.
<!-- task:T2:end -->

<!-- task:T3:start -->
### T3: M1 최초 세로 통합 — AI 관측·변형 추론 × 제약 케이지·고밀도 조형 솔버 (`done`)
- **완료 결과 및 실측 근거:**
  - **Hub(AI 본 학습 완료 — `runs/intent_v1_anime_sheet/{best.pt,eval_summary.json,oof_dev_audit_sheet.png}`):** RTX 5070 Ti 피크 VRAM **`1.848 GiB`**(`593.4s`, `1,500` steps)로 `29`개 독립 `out_of_family_dev` 패밀리(`87` 뷰) 총 손실 `4.8460 → 0.4813`(`-90.1%`) 수렴 달성. 정답 카메라 미입력 조건에서 **`yaw MAE = 0.552°`**, 보정 전(`ty=0`) 타겟 마스크 기준 가림 `Dice = 0.8719`·가시 피부 `Dice = 0.7733`, 미변형 `mint_v1` 대비 5슬롯 정규화 평균 표면 거리 `all_mean/D` **`0.04231 → 0.01953`(`-53.8%`)**, `Skin P95/D` **`0.06687 → 0.05190`** 개선(`tests/test_intent_model.py` 통과).
  - **Partner/Astra(기하 제약 솔버 완료 — `total_head/assembly/{solve,evaluate}.py`, `runs/m1_assembly_eval/{report.json,comparison.png}`):**
    - **정답 관측 진단(`coloso_park_stylec`):** 미변형 `mint_v1` 대비 **`Skin P95/D: 0.1072(21.66mm) → 0.0443(8.96mm)`**(`-58.7%`), 5각도 실루엣 **`IoU`: 정면 `0.7405 → 0.8606`, `±35°` `0.8225 → 0.9006/0.9009`, `±70°` `0.7659 → 0.8770/0.8764`** 달성.
    - **실제 1,500-step AI 패킷(`runs/intent_v1_anime_sheet/eval_packets/vipe_1509_v0`) 세로 통합 왕복(`runs/m1_assembly_eval/runs/aeaac2abfcd7`):** 고밀도 분할 표면(`66,859V / 131,904T`) 및 역투영 `cage.npz` → Blender 5.2 `.blend`/`.glb` 62포즈 왕복 **`M1 pass`**(`nm=0`, `FC=0.0`, `FD=0.0`, 신규 UV 반전/0면적 `0`, 목 소켓 오차 `2.0e-15`, 62포즈 최대 오차 `5.96e-8`, 편측 누출 `0.0`, 시선 이동비 `98.6%~101.2%`, `tests/test_assembly_solve.py` `7/7 passed`).
<!-- task:T3:end -->

<!-- task:T4:start -->
### T4: M2 가동·외관 완성 — 코너 UV/SLIM · 가림 제외 알베도 & Face SDF · 10채널 리그 왕복 (`done`)
- **완료 결과 및 실측 근거:**
  - **Hub(AI 카메라 서브픽셀 보정 & 단일 진입점 — `runs/intent_v2_calibrated_anime_sheet/{best.pt,eval_summary.json,oof_dev_audit_sheet.png}`, `tools/build_head.py`):** `1.88 GiB` VRAM(`1,000` steps)에서 `29`개 `out_of_family_dev`(`87` 뷰) 수직 중심 오차 `ty MAE = 0.0047 NDC`(`<0.6px`), 가시 피부 `Dice = 0.7965`, 가림 `Dice = 0.8661`, 5파츠 평균 표면 오차 `-56.6%`(`0.04231 → 0.01835`) 달성; 투영 가용 소스 픽셀이 `v1` `52px → v2 775px`(`15×`)로 증가.
  - **Partner/Astra(UV·텍스처·NPR·리그 완성 — `runs/m2_rig_texture_eval/{report.json,sheet.png}`, `tests/test_rig_texture.py` `12/12 passed`):**
    - **조건부 SLIM & 자동 롤백(`uv/relax_blender.py`):** `StyleC`에서 `MINIMUM_STRETCH`가 유발한 `1,418`개 UV 반전을 자동 감지·무손실 롤백(`new_uv_flips = 0`)하고 `vipe_1509`에서는 변형 후 밀도비(`TD = 0.8503`) 보존.
    - **가림 제외 텍스처 & 실측 `Face SDF`(`texture/{albedo,eyes_cards,face_sdf}.py`):** `occluded_pixels_used = 0`(분홍 앞머리/헤드셋 번짐 `0`), 카드 알파 컷아웃 배경 잔존/헤일로 `0`, `55,616` 고밀도 피부 삼각형 위 Embree `±91` 방향 광원 레이캐스트 스윕 `FaceSDF_Map`(`2048×2048`, `Non-Color`, 단조성 위반 `monotonic_violations = 0`) + `ILM_Mask_Map` 생성.
    - **NPR 커스텀 노멀·아크 리그·GLB 왕복(`rig/assembly_blender.py`, `export_blender.py`, `tools/eval_rig_texture.py`):** 전면 타원체 그래디언트 `CUSTOM_NORMAL`(`normal_min_dot = 0.99994`), `Standard` 뷰 변환, `KHR_materials_unlit` GLB 62포즈 왕복 `M2 PASS`(`arc_peak = 0.0168`, `gaze_skin_lash_drag = 0`, `socket_max_motion = 3.73e-9`). glTF 미세 가중치 절삭으로 인한 다중 캐릭터 스키닝 편차 원인을 `neck_weights` `<1e-3` 데드존 절삭으로 근본 해결하여 `tools/build_head.py` 단일 명령 E2E(`vipe_1525_v0.png`) `audit_status = "pass"` 교차 검증 완료.
<!-- task:T4:end -->

<!-- task:T5:start -->
### T5: M3 홀드아웃 선정 · 고주파 투영 어텐션 v3 & 국소 진단 루프 · 소켓 조립 검증 (`done`)
- **완료 결과 및 실측 근거:**
  - **Hub(AI 고주파 투영 어텐션 v3 & Ablation — `runs/intent_v3_projective_anime_sheet/{best.pt,ablation_report.json,oof_dev_audit_sheet.png}`, `tools/build_head.py` 기본 체크포인트 적용):**
    - `1.976 GiB` 피크 VRAM(`1,000` steps)에서 `29`개 독립 `out_of_family_dev` 패밀리(`87` 뷰) 총 손실 `0.4813(v1) → 0.4634(v2) → 0.4502(v3)` 단조 개선.
    - VRM `head` 본 서브픽셀 보정 카메라 타겟으로 통일 측정한 4단계 Ablation(`87` 뷰 평균): 미변형 `mint_v1`(`all_mean/D = 0.04231`, `Skin P95/D = 0.06687`) → `Intent v1`(`0.01953`, `0.05190`, `lm_2d = 32.12px`, 보정 마스크 대비 피부 `Dice = 0.4427`) → `Intent v2`(`0.01835`, `0.05090`, `lm_2d = 12.94px`, 피부 `Dice = 0.7965`) → `Intent v3`(`0.01801` [`-57.4%`], `0.05016`, `lm_2d = 12.40px`, 피부 `Dice = 0.7977`, 가림 `Dice = 0.8722`).
  - **Partner/Astra(국소 진단 루프·4종 홀드아웃·소켓 조립 — `total_head/assembly/critic.py`, `tools/eval_m3_holdout.py`, `runs/m3_final_eval/{report.json,sheet.png}`, `tests/test_m3_critic_sockets.py` `45/45 passed`):**
    - **4종 독립 홀드아웃(`overlap_with_train_families = 0`: `vipe_2603_v0`[안대+적안], `vipe_2517_v2`[옆머리 가닥+자주빛 어두운 피부+청안], `vipe_1525_v1`[`-35°` 단발], `vipe_1509_v0`[분홍 앞머리+헤드셋]) 전원 `audit status = "pass"`:** 가림 픽셀 오염 `0`, Embree `FaceSDF_Map` 단조성 위반 `0`, 62포즈 `.glb` 왕복 `nm=0, FC=0, FD=0, new_uv_flips=0`.
    - **영역 등급 2회 제한 보정·롤백 루프:** `Panel B`(`vipe_2517_v2`) `cheek_width +0.018` 개선 수용(`jaw 4.19 → 4.03px`), 인접 영역이 `0.09px`이라도 퇴행한 경우(`regressed:jaw`) 즉시 직전 유효 케이지로 자동 롤백 검증.
    - **`TotalBody` & 아티스트 헤어 소켓 무간섭 검증:** 실제 `Mint` 상체 16정점 목 링 결합 오차 **`max_neck_mm = 3.94e-6 mm`**(`≤ 1.0mm` 기준 충족), 62포즈 `socket_max_motion = 3.73e-9`; 실제 아티스트 헤어(`76,184` tris) 장착 시 안면/안구/속눈썹/구강 침범 쌍 **`hair_forbidden_pairs = 0`**.
  - **식별된 잔여 한계:** 두상 볼륨·토폴로지·가림 제외 텍스처·`Face SDF`·소켓 조립은 기준을 충족하며, 원화 고유 눈매 재현에서는 2D 눈꺼풀 윤곽 편차(`lid_l/r ≈ 9.4~11.7px`)와 후단 솔버의 마스터 복원 탄성(`all_mean/D`: 솔버 전 `0.0180` → 솔버 후 `0.0392`)이 잔존한다.
<!-- task:T5:end -->

<!-- task:T6:start -->
### T6: M4-Hub — `SAM 3` 컨투어/인상 캐시 & 가변 슬롯·다중 화풍 3가설(`H1`·`H2`·`H3`) 병렬 GPU 학습 (`done`)
- **완료 결과 및 실측 근거:**
  - **`SAM 3` 다중 화풍·이형 캐시 (`tools/extract_sam3_identity_cache.py`, `runs/m4_sam3_cache/{summary.json,sam3_audit_sheet.png}`):** 상용 허용 SAM License 로컬 `sam3.pt`(피크 `4.97 GiB` VRAM, 홍채 내부 중복 서브마스크 `>0.80` 포함률 제거)로 `VIPE`(`anime_sheet`) + `ICT`(`globe_anatomical`) `480`개 뷰 및 이형 평가셋(`1안 외눈`, `3안 수평 삼안`, `3안 90° 세로 삼안`, `안대 1안 노출`) 전 케이스 눈 개수를 `100%` 정확히 분리하고 2D 경계 거리장·그래디언트·6대 인상 비율을 추출.
  - **라이브 추론 인코더 정합성 해결 (`total_head/intent/predict.py`):** 신규 이미지 무캐시 추론 시 학습 캐시와 동일한 `dinov2_vitl14_reg4` 인코더를 사용하도록 통일하여 비-reg4 토큰 분포 편차를 제거.
  - **VRAM 예산 세마포어 리스(`gpu_lease.py`, 합산 예약 `5.8 GiB ≤ 14.0 GiB`) 기반 3가설 동시 병렬 학습 (`total_head/intent/{compositional_net,train_m4_hypotheses}.py`, `tests/test_compositional_m4.py` 통과):**
    - **`H1` (`SAM3-DT + 6대 인상 비율 직접 손실`, `runs/m4_h1_sam3_identity_loss/{best.pt,summary.json}`, 피크 `3.24 GiB`):** `29`개 미학습 `out_of_family_dev`(`87` 뷰) 눈꼬리 각도 오차(`Canthal Tilt MAE`) **`14.61° → 4.79°`(`-67.2%`)**, `SAM 3` 비가림 경계 거리 오차 **`7.96 px → 5.05 px`(`-36.6%`)**, 6대 인상 비율 손실 `-50.0%`(`0.2704 → 0.1351`), 3D Chamfer `0.2806 → 0.2795` 달성(`tools/build_head.py` 기본 인간형 체크포인트 반영).
    - **`H2` (`DETR/Promptable 동적 슬롯 + 회전 정렬 RoI 다중 화풍 모델`, `runs/m4_h2_compositional_roi/summary.json`, 피크 `0.15 GiB`):** `v3` 백본 `59`개 텐서(`78.9%`) 승계 + 고해상도 `rgb_patch_fuse` 및 비활성 슬롯 자동 탐색 유저 프롬프트 주입으로 `147`개 미학습 뷰 화풍 서브타입(`anime_sheet` vs `globe_anatomical`) 분류 정확도 **`100.0%`**, 아니메 2D 컨투어 오차 **`9.63 px`**, 반실사 구형 안구 컨투어 오차 **`4.51 px`** 달성.
    - **`H3` (`H2 + 2단 재투영 거리장 그래디언트 리파이너`, `runs/m4_h3_dt_refiner/summary.json`, 피크 `0.20 GiB`):** 반실사 구형 안구 컨투어 오차를 **`4.17 px`**(아니메 `9.83 px`)까지 추가 단축; 이형 오픈셋 추론 시 `SAM 3` 개념 검출 프로포절(+ 유저 임의 슬롯)을 `H3` `SE(2)` RoI 3D/액션 디코더와 결합해 7종 케이스 전원의 정확한 슬롯 수·서브타입 패킷 발행(`tools/eval_m4_compositional_sheet.py`, `runs/m4_compositional_eval/{report.json,compositional_predictions_sheet.png}`).
<!-- task:T6:end -->

<!-- task:T7:start -->
### T7: M4-Astra — 비이방성 눈매 고정 솔버 & 민무늬 두개골 동적·임의 소켓 스탬핑 (`done`)
- **완료 결과 및 실측 근거 (`total_head/assembly/{contour_lock,sockets_dynamic}.py`, `tools/eval_same_face_identity.py`, `runs/m4_identity_socket_eval/{report.json,sheet.png}`, `tests/test_dynamic_sockets_identity.py` `20/20 passed`, `M0–M4` 통합 `104/104 passed`):**
  - **비이방성 컨투어 락 솔버 (`contour_lock.py`):** 두개골·목 소켓 강성과 눈꺼풀/입술 개구 컨투어 강성을 분리하고 내·외안각(`canthi`) 리샘플링 무손실 구속을 적용하여 `vipe_1509_v0`(고양이 눈매 홀드아웃)의 `SAM 3` 눈 개구 잔차를 **`M3` `10.560 px` → 동일 카메라 대조 `3.753 px` → `M4` `0.384 px`**(눈꼬리 각도 오차 `1.17e-8°`, 아치 편향 오차 `0.0049`, 종횡비 오차 `0.0030`)로 수렴.
  - **민무늬 두개골(`BlankCranium`) 동적·프롬프트 소켓 스탬핑 및 `.blend`/`.glb` 75포즈 왕복 (`sockets_dynamic.py`, `runs/m4_identity_socket_eval/sheet.png`):**
    - `BlankCranium`(포트 폐쇄 올쿼드 셸, 16정점 목 소켓 보존) 위에 `Mint`(`anime_sheet`) 및 `ICT`(`globe_anatomical` 3D 안구·치열) 부품 모듈을 임의 개수·위치·회전각으로 스탬핑·웰딩 및 인스턴스 독립 채널(`Eye_0..K-1.Blink`, `Ear_0..M-1.Flick`, `JawOpen`, `Smile_L/R`) 리깅.
    - `vipe_1509_v0`(`2안`, `0.384 px`), `nonstd_cyclops_1eye`(`1안 외눈`, `0.353 px`), `nonstd_triclops_3eye_horiz`(`3안 수평 삼안`, `0.400 px`), `nonstd_triclops_3eye_vert90`(`3안 90° 세로 이마 눈`, `0.423 px`), `ict_0000_v0`(`globe_anatomical` 3D 구형 안구, `0.231 px`), `injected` 및 `h3_injected`(유저 임의 `90°` 제3의 눈 + 상부 부속/귀 주입, `0.384 px`) 전 케이스가 빈 씬 재임포트 `.glb`에서 **`nonmanifold = 0`, `degenerate = 0`, `socket_max_motion = 0.0`, 개별 눈 깜빡임 타 눈 누출 `0.0`, 실가시 눈 경계 오차 최대 `0.8714 px`**로 통과(`1·2·3안` 검출 카운트는 `SAM 3` 관측 기반과 순수 신경망 카운트를 리포트에서 엄격히 분리 기록; 현재 동적 소켓 출고본은 진단 재질·모프 단계).
<!-- task:T7:end -->

<!-- task:T8:start -->
### T8: M5-Hub — `MoGe-2` 3D 포인트맵 + `SAM 3` 세부 파츠 외형(속눈썹 두께·홍채·눈썹 반폭) 직접 증거 발행 (`done`)
- **완료 결과 및 실측 근거 (`tools/extract_m5_constructive_packets.py`, `runs/m5_constructive_packets/{summary.json,m5_evidence_audit_sheet.png}`, `tests/test_m5_perception_contract.py` 통과):**
  - 마스터 부품 인덱스(`Mint`/`ICT`) 참조 `0%`인 `total.head.constructive_m5/1` 스키마(`mouth_enabled=False`) 확정 및 검증기 추가.
  - 로컬 `MoGe-2-ViT-L`(MIT, 피크 `6.34 GiB` VRAM [`SAM 3` 동시 상주 포함], `28.9s`) 비가림 피부 깊이 광선 역투영 + 대칭 Amodal 보완으로 캐릭터별 `4,491~10,117`개 두개골 SDF 점구름(`cranium_pts_3d`, `cranium_normals_3d`) 추출.
  - `SAM 3` + 로컬 화소 분해로 32점 상·하 안구 개구선, 32점 원화 고유 속눈썹 외곽 날개/두께 엔벨로프(`eye_lash_outer_2d`), 홍채/동공 타원·색상 팔레트·`128×128` 비가림 RGBA 데칼 크롭, 24점 눈썹 중심축·구간별 반폭(`brow_halfwidth_2d`, `vipe_2603`의 2줄 분할 눈썹 스트로크까지 개별 보존) 7개 실입력 패킷(`vipe_1509` 3모드 스윕 + `vipe_2603` + `vipe_2517` + `ict_0000` + `triclops_vert90`) 발행 완료.
<!-- task:T8:end -->

<!-- task:T9:start -->
### T9: M5-Geometry — `TotalCranium (SDF)` + 독립 직접 생성기 `TotalEye (3-Mode)` · `TotalBrow` 및 `M4 vs M5` 비교 검증 (`done`)
- **완료 결과 및 실측 근거 (`total_head/constructive/{cranium_sdf,total_eye,total_brow,assemble_m5}.py`, `tools/eval_m5_poc.py`, `runs/m5_poc_eval/{report.json,sheet.png}`, `tests/test_constructive_m5.py` `42/42 passed`):**
  - **마스터 눈·속눈썹·눈썹 메시 재사용 `0%` (`artist_part_vertices_reused = 0`, `artist_part_faces_reused = 0`):** 7개 패킷(총 `14`개 눈 인스턴스) 전원을 패킷 증거만으로 순수 올쿼드(`quad_fraction = 1.0`) 합성.
  - **정면 토폴로지 정칙성 및 셰이딩 매끄러움 (`M4` vs `M5` 7종 평균):**
    - 정면 비정칙 삼각 분할 극점(`frontal_valence3_total`): **`M4` `1,724`개(케이스당 `222~286`개) → `M5` `0`개**(`front_valence_ge7` 역시 `14 → 0`; `ellipsoid_uv_decal` 정면 `Valence-4` 비율 **`100.0%`**, 오목 O-Ring 소켓 모드 **`99.0%`**).
    - 1-링 법선 평활도 편차(`normal_laplacian_p95_deg_mean`, 해석적 $\nabla f_{\text{cranium}}$ `CUSTOM_NORMAL` 전사): **`M4` `15.91°` → `M5` `2.13°` (`-86.6%`)**.
  - **원화 고유 속눈썹·눈썹 디자인 보존력 (`1024×1024` 가시 잉크 실루엣 `IoU`, 7종 평균):**
    - 속눈썹(`lash_iou_mean`): **`M4` `0.295` → `M5` `0.798` (`+170.4%`, `vipe_1509` 2.5D/구형 `0.286 → 0.958`, `vipe_2603` `0.306 → 0.971`)**.
    - 눈썹(`brow_iou_mean`): **`M4` `0.099` → `M5` `0.802` (`8.1×`, `vipe_1509` 데칼 `0.063 → 0.947`, `vipe_2603` 2줄 분할 눈썹 `0.161 → 0.800`, `vipe_2517` 고아치 눈썹 `0.207 → 0.932`)**.
  - **Blender 5.2 `.blend` 및 빈 씬 `.glb` 재임포트 `136`포즈 왕복:** 전 케이스 `nonmanifold = 0`, `degenerate = 0`, 16정점 목 소켓 `neck_max = 0.0`, 개별 눈 깜빡임 타 눈 누출 `0.0`, 감김 시 광학부 노출 픽셀 `0`, 법선 보존 내적 `min_normal_dot ≥ 0.999999`.
<!-- task:T9:end -->

<!-- task:T10:start -->
### T10: M6-AI Track — ComfyUI 코어 `Direct3D-V3 1.1` 4뷰 풀 캐스케이드(`512→1024→1536`) 검증 & `total.head.stage1_highpoly_m6/1` 패킷 발행 (`done`)
- **완료 결과 및 실측 근거 (`total_head/contracts.py`, `tools/extract_m6_stage1_packet.py`, `tests/test_m6_stage1_contract.py`, `runs/m6_highpoly_mv_bench/direct3d_v3_1_1_native/*`, `runs/m6_stage1_packets/styleb_anime_v3/*`):**
  - **검증 환경 및 `Direct3D-V3 1.1` 네이티브 4뷰 캐스케이드:** ComfyUI `master`(`e9046258e`, PR `#18144`·`#18397` 포함) + `comfy-kitchen 0.2.43` + `comfy-aimdo 0.6.2` 환경에 `Comfy-Org/Direct3D-v3` 공식 `1.1 int8_convrot`(`512 / 1024 / 1536`, 각 `1.58 GB`) 및 `dino_v3_vit_h_bf16`(`1.68 GB`) 가중치를 연동.
  - **`StyleB` 아니메 하이폴리 4종 정제기 1:1 대조 (`direct3d_v3_1_1_full_cascade_master_sheet.png`):** 기존 `Hi3DRefine`(1뷰 전용)의 뒷목 가로 이음선 단차와 구형 `Direct3D-V3 1.0`(`1024` 단일 스테이지)의 후두부 복셀 밴드 동심원 클리핑을 **`Direct3D-V3 1.1` 내장 노드 4뷰 풀 캐스케이드(`512 → 1024 → 1536`, `LoadImage` 알파 `InvertMask` 전경 마스크 적용)** 에서 완전 제거(시각 검수 확인, `m6_anime_v3_d3v11_1536_clean.glb`: `7,679,388` 정점 / `15,362,892` 삼각형, 미세 부유물 제거 및 핀홀 봉합 완료).
  - **`QuadLoom 0.5.0` (Safe Rust) 실측 아카이브 (`runs/m6_highpoly_mv_bench/quadloom_eval/*`):** `1_organic_3500`(`15.7s`, `3,136Q`, `0T`, `nm=0`, 내부 `V4 = 83.90%`) vs `3_semantic_loops_4000`(`V4 = 47.33%`) vs `4_smooth_openings`(눈 `7~8`각형·입 `6`각형 축소) 비교 증거를 아카이브하고 `TotalCloth`/`TotalProp`용으로 분리 기록.
  - **Stage-1 → Stage-2 계약 및 `StyleB` 실입력 패킷 발행:** `total.head.stage1_highpoly_m6/1` 스키마 검증 통과 및 `runs/m6_stage1_packets/styleb_anime_v3/{meta.json,packet.npz,m6_curve_extraction_audit.png}`(안구 돔 분리 마스크 `hp_is_eyeball_dome`, 상·하안검/안와/입술/코/턱선/귀/16정점 목 3D 커브, `C²` 베지어 속눈썹·눈썹, 원화 색상 추출 `512×512` 안구 텍스처, 4뷰 직교 알베도) 발행 완료.
<!-- task:T10:end -->

<!-- task:T11:start -->
### T11: M6-Geometry Track (Approach A) — 무편향 표면 슬라이딩 올쿼드 리토폴로지 + 분리 파라메트릭 파츠(`Eye`·`Bezier Lash/Brow`·`Oral`) + 4뷰 NPR 베이킹·10채널 리그 왕복 (`done`)
- **완료 결과 및 실측 근거 (`total_head/retopo_m6/{surface_slide_skin,parametric_organs,assemble_m6}.py`, `tools/eval_m6_stage2_retopo.py`, `tests/test_retopo_m6.py`, `runs/m6_stage2_eval/{report.json,sheet.png,head.blend,head.glb}`):**
  - **`Skin` 무편향 표면 슬라이딩 재구성 (`1,738` quads, `0` tris, 마스터 형상 복원 편향 `0%`):** `mint_v1`의 동심원 안면 루프·코너 UV·16정점 목 소켓 위상만 가져온 뒤 추출된 3D 시맨틱 커브 하드 구속 + 이중조화 초기화 + 비안구(`hp_is_eyeball_dome == 0`) Stage-1 하이폴리 BVH 접선 슬라이딩 투영 및 부호 코너 야코비안 제약 평활화(`fairing`, `mouth_folded_quad_poses = 0`)를 적용.
  - **`Skin` 정밀도 실측:** 비커프 외피-하이폴리 표면 거리 **`P95 / D = 0.00850`(`1.87 mm ≤ 0.015D`)**, 좌우 대칭 오차 `9.54e-7`, 귓불 하단 정밀도 `0.409 mm`, `TotalBody` 16정점 목 소켓 최대 오차 **`1.54e-5 mm`(`.blend`) / `9.74e-6 mm`(`.glb`)** 달성.
  - **분리 파라메트릭 파츠 합성 (아티스트 파츠 메시 재사용 `0%`, 5슬롯 합계 `5,522` 올쿼드, `quad_fraction = 1.0`):** 오목 홍채 시차 구조의 올쿼드 3D 안구(`Eye_L/R` 각 `608Q`, `StyleB` `512×512` `Eye_L/R.png`), 내향 후퇴된 결막 차폐면(`±90°` 측면 외부 백색 돌출 `0 px`), 매끄러운 `C²` 3차 스플라인 스윕 올쿼드 3D 속눈썹·눈썹 리본(`Eyebrow_Eyelash` `1,536Q`), 열린 립 커프 내부 구강 포켓·상하 치열·혀(`Oral` `1,032Q`, `Oral.png`) 합성.
  - **무음영 정화 4뷰 직교 `2048²` 피부 알베도 & Embree `±91` 광원 `FaceSDF_Map`:** 클레이 음영 혼입을 제거한 균일 아니메 피부 알베도(`Skin.png`, 입술 제외 외피 휘도 편차 `< 1e-12` 균일 톤, 입술 포함 `0.0817 ≤ 0.10`), 조건부 SLIM 무손실 롤백(`new_uv_flips = 0`, `TD = 0.8552 > 0.8282`), `55,616` 분할 삼각형 위 `±91` 방향 Embree `FaceSDF_Map`(`monotonic_violations = 0`) 및 `CUSTOM_NORMAL` 보존(`min_dot ≥ 0.99995`) 완료.
  - **Blender 5.2 `.blend` 및 빈 씬 `.glb` 재임포트 각 `62`포즈 왕복:** `nonmanifold = 0`, `degenerate = 0`, 양안 감김 `-90°..+90°` 7시점 광학부 노출 `0 px`, 편측 `Blink` 반대 눈 누출 `0.0`, `Smile_LR` 7시점 치아 관통 `0 px`, 시선 강체 회전 반경 편차 `≤ 1.07e-7` 통과(`engine_status = "pending"`).
<!-- task:T11:end -->

<!-- task:T12:start -->
### T12: M6.1 — VLM 하이폴리 격자 시맨틱 커브 판독 + 안구/구강 전면 밀착 깊이 교정 (`done`)
- **완료 결과 및 실측 근거 (`tools/extract_m6_stage1_packet.py`, `total_head/retopo_m6/parametric_organs.py`, `tools/eval_m6_stage2_retopo.py`, `tests/test_retopo_m6.py`, `runs/m6_stage1_packets/styleb_anime_v3/{vlm_landmarks.json,m6_curve_extraction_audit.png}`, `runs/m6_stage2_eval/{report.json,sheet.png,closeup_3quarter_eye_and_oral_xray.png}`, `158/158` 누적 테스트 통과):**
  - **VLM 하이폴리 격자 + 원화 정합 시맨틱 커브 판독:** Stage-1 `Direct3D-V3 1.1` 하이폴리의 정규화 `(X, Z)` · `(Y, Z)` 좌표 격자 Cavity/법선 렌더와 동일 좌표계로 정렬된 Pass-1 2D 아니메 시트를 결합 판독해, 기존 법선 임계값 휴리스틱의 콧대·앞볼 침범을 제거하고 실제 아니메 안검 개구부(`X ∈ [0.168, 0.430]`, `Z ∈ [-0.106, +0.059]`), 쌍꺼풀 외곽 안와 루프, 외측 날개형 속눈썹 리본을 복원(5슬롯 합계 `5,466` 올쿼드, 외피 밀착 `P95 / D = 0.00848`).
  - **안구(`Eye_L/R`) · 구강(`Oral`) 전면 밀착 기하 교정:**
    - 3D 내·외안각 현의 수직이등분선 법선 방향으로 안구 구심을 배치하고 전면 반지름 축소 폭을 완화(`0.836 → 0.965`)하며 내안각 결막 구석을 누호 안쪽으로 수납했다. 그 결과 `-50°` `3/4` 시점의 내측 분홍색 결막 터널이 소멸하고 공막·홍채가 눈꺼풀 바로 뒤(`중앙 안검 대비 5.44 mm`, 내·외안각 공막 밀착, `±90°` 측면 눈꺼풀 전방 돌출 `0 px`)에 안착했다.
    - `Oral` 치열·혀·구강벽을 입술 커프 직후방(`입술 평균선 뒤 5.20 mm`)으로 전진 배치하면서 `.blend`/`.glb` 각 `62`포즈 전 구간 파트 간·자기 교차 `0`건, `open_gap_px = 0`, `closed_exposed_optics_px = 0`, `Smile_LR` 7시점 치아 노출 `0 px`를 달성했다.
<!-- task:T12:end -->

<!-- task:T13:start -->
### T13: M6.1 — `AidenZhao/QuadLoom`(`arXiv:2612.09587`, MIT) 순수 VLM 에이전틱 `bmesh` 리토폴로지 대조 실험 (`done`)
- **완료 결과 및 실측 근거 (`runs/m6_quadloom_vlm_agent_eval/{benchmark_summary.json,run_styleb/retopo.obj,run_styleb/result.json}`, `runs/m6_vlm_hybrid_vs_quadloom_compare/{arm1_vs_arm2_master_comparison.png,comparison_report.json}`):**
  - **순수 VLM 에이전틱 구축 결과:** 동일 Stage-1 하이폴리(`270,705`V / `545,749`T) 위에서 `18`라운드 · `157`회 `rt.py` 툴 호출(`35m 42.5s`)을 실행하여 `1,822` 순수 올쿼드(`quad_ratio = 1.0`, `non_manifold = 0`, `pole_ratio = 3.84%`, 24-에지 눈/입 동심원 루프)를 무템플릿으로 구축했다.
  - **한계 확인 및 아키텍처 결론:** 최근접 표면 스냅(`Snapper.nearest`) 한계로 얇은 귓바퀴·귓불 외곽 미포획 및 귀 영역 비인접 쿼드 자기교차 `5`쌍이 발생했고, 후경부 커버리지 부족(`coverage = 93.62% < 97%`, `Hausdorff95 = 0.01461 > 0.010`, 자체 게이트 `accepted = false`)과 단일 정적 `retopo.obj`(34-에지 목 경계, 분리 파츠·UV·텍스처·리그 없음) 한계가 확인되었다. 이에 따라 VLM 커브 판독 + 결정론적 무편향 표면 슬라이딩·파츠 조립 하이브리드(Stage-2 솔브·베이킹·검증 `~24s`)를 주력 아키텍처로 확정했다.
<!-- task:T13:end -->

<!-- task:T14:start -->
### T14: M7-Core — 포트 잠금 Safe Rust 크로스필드 솔버(`port-quadloom`) + 무마스터 절차적 커브 오프셋 띠·등위면 클리핑 엔진 (`done`)
- **완료 결과 및 실측 근거 (`vendor/port_quadloom/crates/{quadloom-core,quadloom-cli}/*`, `total_head/retopo_m7/{__init__,port_quad_bridge,procedural_skin}.py`, `tests/test_port_quad_m7.py`):**
  - **Safe Rust `port-quadloom` 빌드 및 검증 (`84/84` `quad::` Rust 단위 테스트 통과):** `quad/portlock.rs`(`LockedLoop`, `SizingSphere`), `segments.rs`(`Segment::fixed_count`, `prevent_mirror_chords`), `symmetry.rs`(내부 정점 미러 심 핀치 방지), `quadloom-cli`(`--port-spec` + 정점 순서 보존 OBJ 로더)를 구현해 열린 경계의 분할 수 잠금 및 3D 포트 정점 핀 고정(`Hold::Fixed`, `max_port_drift < 1e-9`) 달성.
  - **무마스터 절차적 스트립 및 단일 외피 클리핑 (`masters` 의존 `0`):** MeshLib 일반화 `WindingRule` 단일 외피 복원(내부 이중벽 제거) + `φ = 0` 등위면 클리핑 + $N$개 눈(`20`포트 동심 띠)·$M$개 입(`24`포트 동심 띠 + 볼록 구강 포켓)·`16→32` 스텝업 목 소켓 칼라·귓바퀴 외곽 능선 분리 심(첨단 정점 핀 분할 포함)·하드서피스 2열 베벨 스트립(`build_crease_bevel_strips`) 및 2가 정점 이중 쿼드 정칙화를 구현.
<!-- task:T14:end -->

<!-- task:T15:start -->
### T15: M7-Assembly — 무마스터 자동 코너 UV 언랩 + 가변 $N$-안구 파라메트릭 파츠 & 루프/측지선 페이셜 리그 (`done`)
- **완료 결과 및 실측 근거 (`total_head/retopo_m7/{uv_auto,rig_and_organs_m7}.py`, `tests/test_uv_rig_m7.py`):**
  - **무마스터 자동 심 코너 UV 언랩 (`unwrap_procedural_skin_uv`):** 임의 연결성 올쿼드 `Skin`에서 후두부 정중선 최단 경로·귀 기저부·내부 커프 경계를 자동 절개하고 Blender 5.2 `CONFORMAL` / `MINIMUM_STRETCH` 언랩 및 전면 히어로 차트 `1.4×` 패킹을 수행(`new_uv_flips = 0`, `overlaps = 0`, `TD_front > TD_back`).
  - **가변 $N$-안구 파라메트릭 파츠 및 측지선 10채널 리그 (`build_organs_and_rig_m7`):** $N = 1, 2, 3+$ 가변 눈(중앙/추가 안구의 독립 구심 강체 시선 회전 및 `max(Blink_L, Blink_R)` 연동 `CenterBlink_Fix` 포함), `C²` 스플라인 `Eyebrow_Eyelash`, 볼록 커프 보간 `Oral` 및 쿼드 그래프 표면 측지선 감쇠 기반 10채널 셰이프키·`Neck`/`Head` 스킨 가중치를 마스터 인덱스 없이 합성.
<!-- task:T15:end -->

<!-- task:T16:start -->
### T16: M7-E2E 통합 검증 — 표준 2눈 아니메(`StyleB`) + 비정형 3눈·엘프귀(`StyleB-Triclops-Elf`) 실측 검수 (`done`)
- **완료 결과 및 실측 근거 (`total_head/retopo_m7/assemble_m7.py`, `tools/eval_m7_procedural_retopo.py`, `runs/m7_procedural_eval/{m7_zero_master_proof_sheet.png,summary_report.json,styleb_2eye/*,styleb_triclops_elf/*}`, `248/248` 누적 테스트 통과):**
  - **표준 2눈 아니메 (`styleb_2eye`, `passed = true`):** `Skin` `2,316Q` / 전 파츠 합계 `5,580Q` (`100%` 올쿼드, `nonmanifold = 0`, `degenerate = 0`), 외피 표면 거리 `mean = 0.284 mm`, `P95 = 0.782 mm`(`P95 / D = 0.00355`), 귓바퀴 외곽 능선 오차 `mean = 0.142 mm`, `max = 0.359 mm`, `FaceSDF_Map` `monotonic_violations = 0`, `.blend`/`.glb` 각 `62`포즈 충돌 `0`건(`contacts = {}`), `TotalBody` 16정점 목 소켓 오차 `6.27e-5 mm`.
  - **비정형 3눈 + 뾰족한 엘프귀 (`styleb_triclops_elf`, `passed = true`):** 동일 무마스터 파이프라인으로 눈 3개(이마 중앙 제3안 포함) + 0-콧구멍 코 + 뾰족한 엘프귀(`Skin` `2,525Q` / 전 파츠 합계 `6,909Q`, 외피 `P95 = 0.859 mm` [`P95 / D = 0.00391`], 엘프귀 외곽 능선 오차 `mean = 0.073 mm`, `max = 0.252 mm`, `.blend`/`.glb` 각 `62`포즈 충돌 `0`건) 완주 및 시각 증명 시트 발행 완료(`engine_status = "pending"`).
<!-- task:T16:end -->

<!-- task:T17:start -->
### T17 (Roadmap T5): `TotalHead` 졸업 마감 — 18채널 표정 · 3모드 분리 `Hair` · 단일 CLI · Unreal Engine 5.9 라이브 검증 (`done`)
- **완료 결과 및 실측 근거 (`packages/total-core/total_core/sockets.py`, `total_head/retopo_m7/rig_and_organs_m7.py`, `total_head/hair/hair_slot.py`, `total_head/{comfy_stage1,pipeline_m7,ue59_verify}.py`, `tools/{build_head,ue59_verify_worker,eval_m7_procedural_retopo}.py`, `showcase/*`, 통합 `pytest` `274/274` · `cargo test` `391/391` 통과):**
  - 18채널 절차적 표정(`Viseme_A/I/U/E/O` + `Angry/Sad/Surprised`, `extended=False` 10채널 계약 보존), `scalp` 분리 3모드 `Hair`(`auto_hairdeck` / `external_glb` `--hair-license` 명시 게이트 / `none`), `allow_meshlib=False` 단일 CLI(`tools/build_head.py`), `SOCKET_Neck`/`SOCKET_Scalp` GLB 정합 `0.0000 mm` 달성.
  - 실 Unreal Engine 5.9 (`5.9.0-61469031`, D3D12 RTX 5070 Ti + 표준 MCP `tools/list`) 4종 케이스(`styleb_2eye`, `styleb_2eye_ext_hair`, `styleb_triclops_elf`, `styleb_holdout2_hairdeck`) 전원 13/13 게이트 통과(`engine_status="verified"`, `verified_engine="UnrealEngine-5.9.0"`).
  - **상세 기록:** [docs/dev/total-series-roadmap/tasks/T5.md](../../../../../docs/dev/total-series-roadmap/tasks/T5.md)
<!-- task:T17:end -->
