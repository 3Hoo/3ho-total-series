# Track: Prop & Item (`prop-item`)

정적 소품, 아이템·무기, 단순 가동 기믹(보물상자·문·레버·장신구·플로팅 오브젝트) 제작 전용 완결 플레이북이다.
- **자율성 정책**: **자율 완주 기본** (러프 아이디어일 때만 초기 컨셉 1회 확인; 확정 컨셉이 있으면 최종 익스포트·라운드트립까지 중간 중단 없이 완주).
- **Pre-VLM Sanity 프로파일**: `--profile pbr-prop` (Normal + AO + Roughness + BaseColor 필수).
- **필수 모듈**: [direct-modeling-hygiene.md](../modules/direct-modeling-hygiene.md), [baking-pbr.md](../modules/baking-pbr.md), [verification-gate.md](../modules/verification-gate.md), [unreal-lookdev-and-export.md](../modules/unreal-lookdev-and-export.md) *(가동 프롭만 [kinematic-clearance.md](../modules/kinematic-clearance.md), [rigging-and-uaf.md](../modules/rigging-and-uaf.md) 추가)*.

---

## 1. 프리셋 분기 & 기본 예산

| 프리셋 | 대상 | 메시 / 리그 | 핵심 규약 |
| :--- | :--- | :--- | :--- |
| **`static_prop`** | 가구, 장식물, 환경 소품 | `StaticMesh` (`SM_`), 리깅 없음 | `UBX_`/`UCP_`/`USP_`/`UCX_` 볼록 충돌체, 10~20 px/cm |
| **`item_weapon`** | 검, 총기, 도구, 장착 악세서리, 플로팅 오브젝트 | `SM_` 또는 가동 시 `SK_` | 부착 소켓(`SOCKET_Grip`, `SOCKET_Muzzle`, `SOCKET_VFX_*`) 필수, 1인칭 20~40 px/cm, 인벤토리 3/4 아이콘 뷰 확인 |
| **`moving_prop`** | 보물상자, 문, 레버, 힌지 기믹 | `SkeletalMesh` (`SK_`), 단일 `root` + 피벗별 `100% Rigid` 본 | 피벗을 물리 회전 중심에 배치, 개방 순서(걸쇠 선개방→뚜껑 개방)로 관통 회피, `clash_check.py` 전 프레임 0 |

---

## 2. Phase 1 → 4 선형 체크리스트

### Phase 1. Fast-Track 스펙 고정 (2D 클로즈업 수렁 금지)
1. 확정 컨셉 1장(필요 시 보조 직교 뷰 1장)에서 즉시 실척(`m`, `-Y` 전방, `+Z` 상단, `Z=0` 접지), 트라이·머티리얼 슬롯 예산, 가동 축/클립을 확정한다.
2. **2D AI 기계 단면 클로즈업 생성을 강제하지 않는다.** 가려진 경첩·걸쇠·뒷면은 Blender 3D 블록아웃에서 물리 개연성으로 직접 해결한다([reference-pack.md](../modules/reference-pack.md)).

### Phase 2. 모델링, 헤드리스 PBR 베이크 & 시각 비평 루프
1. **지오메트리 (`LP_export` / `HP_bake_only` 분리)**:
   - `Cam_Ref` 비례 잠금 → Stage A~E 점진 구체화([direct-modeling-hygiene.md](../modules/direct-modeling-hygiene.md)).
   - 볼트·리벳·판자 홈·미세 챔퍼는 `HP_bake_only` 컬렉션으로 분리해 트라이 예산을 보존한다.
   - 자유곡면 조각품·장식 부위만 선택적으로 ComfyUI `3d-gen-trellis2` 또는 `3d-gen-pixal3d` + `xatlas`/`retopology`를 사용하고 하드서피스 본체와 결합한다.
2. **UV & Cycles 2K PBR 베이크**:
   - 비중첩 `[0, 1]` `UV0` 패킹(모디파이어 Apply 후 언랩, `materials.clear()` 호출 금지).
   - `blender-pbr-materials` (`scripts/build_pbr_material.py`) 또는 Poly Haven CC0 기반 3층 스케일(Macro/Medium/Micro) 소스 재질 → `blender-texture-baking/scripts/bake_maps.py`로 로컬 원점 베이크(`BaseColor`, `Normal`, `AO`, `Curvature`, `ORM`, `Non-Color` `image.save()` 보호).
3. **시각 비평 루프 (순서 엄수 — [verification-gate.md](../modules/verification-gate.md))**:
   - ① `shared/review_sheet.py --check-pbr-maps --profile pbr-prop --normal ... --orm ... --basecolor ...` (PASS 필수)
   - ② `shared/review_sheet.py --pair ... --grayscale --grid --max-width 1024 --out review/compare_pass1.png`
   - ③ `L1~L3` 결함 최소 3건 Delta Tuple 작성 → **Pass 2 일괄 배치 수정** → `compare_pass2.png` 검증(Blocker 잔존 시에만 Pass 3, Pass 4 금지).
   - ④ `L4` 수치 QA: `qa_check.py --profile game` + `mesh_stats.py` + `scale == (1,1,1)` 확인.

### Phase 3. 리깅 & 애니메이션 (`moving_prop` / 가동 `item_weapon` 한정)
1. 원점 `(0,0,0)` 무웨이트 단일 `root` 본 하위 피벗 본에 `100% Rigid` 바인딩.
2. `animation-12-law` 척추(예비동작→가속→오버슈트→여운)로 키잉하고 **원본 `.blend` 인씬 ROM** 및 5~6프레임 모션 스트립(`--strip`) 확인.
3. `scripts/clash_check.py --armature <RIG> --step 1`로 전 프레임 타 본 신규 교차 `0` 확인 후 `bake_action.py` 실행(루프 모션이면 `loop_check.py` 병행).

### Phase 4. 충돌체, 익스포트 & 2단 라운드트립
1. `SM_`: `UBX_`/`UCP_`/`USP_`/`UCX_` 충돌 메시 동반 익스포트. `SK_`: `SOCKET_*` 및 UE `PHYS_` 규약.
2. `export_asset.py --preset unreal` (또는 `unreal_skeletal`) + `gltf` 병행 익스포트 → **1단 Blender 빈 씬 재임포트**(치수·스케일 1.0·트라이·단일 `root`·액션 길이) → UE 연결 시 **2단 실임포트**(`Non-Color` `sRGB=False`, `Substrate` 절차적 웨더링 연결).

---

## DO / DO NOT 불변식
- **DO**: `HP_bake_only` + Cycles 베이크로 Normal/AO/Curvature/ORM 전부 생성 후 `--profile pbr-prop` 통과.
- **DO**: 복합 캐릭터의 부착 아이템/무기일 경우 원점 피벗을 그립/장착 소켓 기준에 맞추고 캐릭터 트랙의 룩뎁 톤(PBR vs NPR)에 맞춘다.
- **DO NOT**: 단색 BSDF, `Object Info` 단색, `AO=1.0` 고정, `Normal` 생략, 단순 1단계 `Noise→ColorRamp` 금지.
- **DO NOT**: 단순 힌지·걸쇠에서 1~2mm 미세 스침을 없애려 궤적 탐색 스크립트 루프에 빠지지 않는다(피벗 오프셋과 개방 순서로 해결).
