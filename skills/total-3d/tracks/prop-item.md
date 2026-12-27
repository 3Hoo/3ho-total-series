# Track: Prop & Item (`prop-item`)

정적 소품, 아이템·무기, 단순 가동 기믹(보물상자·문·레버·장신구·플로팅 오브젝트) 제작 전용 완결 플레이북이다.
- **[Artist Controls](../../COMMON.md#artist-controls)**: 원화에서 알 수 없는 깊이·결합 형태는 조립 시안으로, 새길지 덧댈지 미정인 장식은 대표 부위로 먼저 본다. 승인된 범위와 쉽게 복원할 수 있는 조정은 자율 진행한다.
- **Pre-VLM Sanity 프로파일**: `--profile pbr-prop` (Normal + AO + Roughness + BaseColor 필수).
- **작업 선택**: 아래에서 현재 공정의 레시피만 읽는다. 게임용 메시가 있으면 피벗·형상·UV를 확인한 후 필요한 부분부터 수정한다.

---

## 1. 프리셋 분기 & 기본 예산

| 프리셋 | 대상 | 메시 / 리그 | 핵심 규약 |
| :--- | :--- | :--- | :--- |
| **`static_prop`** | 가구, 장식물, 환경 소품 | `StaticMesh` (`SM_`), 리깅 없음 | `UBX_`/`UCP_`/`USP_`/`UCX_` 볼록 충돌체, 10~20 px/cm |
| **`item_weapon`** | 검, 총기, 도구, 장착 악세서리, 플로팅 오브젝트 | `SM_` 또는 가동 시 `SK_` | 부착 소켓(`SOCKET_Grip`, `SOCKET_Muzzle`, `SOCKET_VFX_*`) 필수, 1인칭 20~40 px/cm, 인벤토리 3/4 아이콘 뷰 확인 |
| **`moving_prop`** | 보물상자, 문, 레버, 힌지 기믹 | 피벗별 독립 메시 또는 `SK_` 강체 본 | 로컬 회전 중심·개방 순서·복귀, [구동 방식별 전 프레임 검사](../modules/kinematic-clearance.md) |

---

## 2. 보유 자료에 맞춰 진입

### Phase 1. Fast-Track 스펙 고정 (2D 클로즈업 수렁 금지)
1. 확정 원화 또는 프로젝트의 아트 기준에 맞춰 직접 만든 시안에서 즉시 실척(`m`, `-Y` 전방, `+Z` 상단, `Z=0` 접지), 트라이·머티리얼 슬롯 예산, 가동 축/클립을 확정한다.
2. **2D AI 기계 단면 클로즈업 생성을 강제하지 않는다.** 가려진 경첩·걸쇠·뒷면은 Blender 3D 블록아웃에서 물리 개연성으로 직접 해결한다([reference-pack.md](../modules/reference-pack.md)).

### Phase 2. 모델링, 표면 제작과 시각 점검
1. **지오메트리**:
   - `Cam_Ref` 비례 잠금 → Stage A~E 점진 구체화([direct-modeling-hygiene.md](../modules/direct-modeling-hygiene.md)).
   - 실루엣·접촉에 필요한 돌출은 메시로 남긴다. 얕은 홈은 [트림·수식 맵·베이크](../modules/baking-pbr.md)를 게임 크기와 사선에서 비교한다.
   - 자유곡면 장식은 [단일·4뷰 초벌 또는 Blender 직접 조형 → 선택 정제](../../total-comfy/samples.md#3d-형상-경로)로 제작한다. 소켓·나사산·가동면은 생성·정제에서 제외하고 원본 치수로 조립한다.
2. **UV와 표면**: 고유 베이크를 선택했다면 다음을 적용한다. 반복 트림에는 의도한 UV 공유와 축소 시 번짐을 별도로 확인한다.
   - 비중첩 `[0, 1]` `UV0` 패킹(모디파이어 Apply 후 언랩, `materials.clear()` 호출 금지).
   - [표면 레시피](../../../recipes/3d/surface-pbr.md)에서 재료를 구분하고 [개별 베이크](../modules/baking-pbr.md)에서 투영과 데이터 맵 색공간을 확인한다.
3. **시각 점검 루프 (권장 — [verification-gate.md](../modules/verification-gate.md))**:
   - ① 선택 맵 Sanity: `shared/review_sheet.py --check-pbr-maps --profile pbr-prop --normal ... --orm ... --basecolor ...`
   - ② 비교 시트: `shared/review_sheet.py --pair ... --grayscale --grid --max-width 1024 --out review/compare_pass1.png`
   - ③ 눈에 띄는 `L1~L3` 이슈를 묶어 일괄 수정하고 재비교합니다(같은 결함 2회 정체 시 상위 레이어로 승격).
   - ④ `L4` 수치 QA: `qa_check.py --profile game` + `mesh_stats.py` + `scale == (1,1,1)` 확인.

### Phase 3. 리깅 & 애니메이션 (`moving_prop` / 가동 `item_weapon` 한정)
1. 강체는 피벗별 독립 메시의 로컬 변환을 키잉할 수 있다. 스켈레탈 납품이면 무웨이트 단일 `root` 본 하위 피벗 본에 `100% Rigid` 바인딩한다.
2. `animation-12-law` 척추(예비동작→가속→오버슈트→여운)로 키잉하고 **원본 `.blend` 인씬 ROM** 및 5~6프레임 모션 스트립(`--strip`) 확인.
3. [구동 방식별 간섭 검사](../modules/kinematic-clearance.md)로 원본과 재임포트본의 전 프레임을 확인한다. 독립 피벗과 변형 파츠는 `clash_check.py --timeline`에서 검사할 그룹을 직접 정한다. 리그의 동작별 검사는 `--armature`를 쓰고 레스트 교차로 제외된 쌍을 검토한다.

### Phase 4. 충돌체, 익스포트 & 2단 라운드트립
1. `SM_`: `UBX_`/`UCP_`/`USP_`/`UCX_` 충돌 메시 동반 익스포트. `SK_`: `SOCKET_*` 및 UE `PHYS_` 규약.
2. 교환용 GLB와 엔진용 파일을 [2단 라운드트립](../modules/verification-gate.md#5-2단-익스포트-라운드트립-검증-export-round-trip)으로 검증한다. Blender에서 피벗과 파츠 분리를, UE에서 실제 재질·가동과 교체 범위를 대조한다.

---

## DO / DO NOT 불변식
- **DO**: PBR은 제작법과 관계없이 필요한 맵과 색공간을 확인한다. 하이폴리를 썼다면 베이크 전용 원본과 게임 메시를 분리한다.
- **DO**: 복합 캐릭터의 부착 아이템/무기일 경우 원점 피벗을 그립/장착 소켓 기준에 맞추고 캐릭터 트랙의 룩뎁 톤(PBR vs NPR)에 맞춘다.
- **DO NOT**: 단색 BSDF, `Object Info` 단색, `AO=1.0` 고정, `Normal` 생략, 단순 1단계 `Noise→ColorRamp` 금지.
- **DO NOT**: 단순 힌지·걸쇠에서 1~2mm 미세 스침을 없애려 궤적 탐색 스크립트 루프에 빠지지 않는다(피벗 오프셋과 개방 순서로 해결).
