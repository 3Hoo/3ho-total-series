# Track: Mecha & Vehicle (`mecha-vehicle`)

대형 다파츠 메카, 로봇, 차량, 유압/다관절 기계 조립체(및 캐릭터의 기계 의수/외골격 파츠) 제작 전용 완결 플레이북이다.
- **자율성 정책**: **Blockout 1회 HITL 후 자율 완주** — `assembly/blockout.blend`의 전체 비례·접합 소켓·유압 ROM 극단 검증 확인 후 파츠별 제작·베이킹·리깅·익스포트까지 자율 완주. *(단독 파츠/자율 지시 시 생략 가능.)*
- **Pre-VLM Sanity 프로파일**: `--profile pbr-prop` (Normal + AO + Roughness + BaseColor 필수).
- **필수 모듈**: [reference-pack.md](../modules/reference-pack.md), [direct-modeling-hygiene.md](../modules/direct-modeling-hygiene.md), [kinematic-clearance.md](../modules/kinematic-clearance.md), [baking-pbr.md](../modules/baking-pbr.md), [rigging-and-uaf.md](../modules/rigging-and-uaf.md), [verification-gate.md](../modules/verification-gate.md), [unreal-lookdev-and-export.md](../modules/unreal-lookdev-and-export.md).

---

## 1. 메카·비클 핵심 원칙
1. **Master Blockout 잠금 필수**: 파츠별 디테일링 전에 `assembly/blockout.blend`로 전체 실척, 하중 전달 경로(Load Path), 관절 피벗, 접합 소켓 직경(`owner`/`mate`)을 먼저 잠근다.
2. **기계 계층 분리 & 대칭 인스턴싱**: 몸통·상완·전완·허벅지·정강이·장갑판·바퀴/서스펜션을 기계 계층별로 분리하고, 반복 사지는 마스터 1개만 제작해 인스턴싱한다.
3. **유압 피스톤 ROM 스트로크 불변식**: 피스톤·링키지가 가로지르는 관절은 블록아웃 단계에서 극단 ROM 그리드 전 구간을 코드로 선검증한다(`min_dist >= barrel_len`, `max_dist <= barrel_len + usable_rod_len`, 특이점 회피 — [kinematic-clearance.md](../modules/kinematic-clearance.md)).
4. **관절 빈틈 차폐**: 회전축 사이 내부 스트럿(Internal Strut), 원통형 관절 허브+엔드캡, 클레비스 요크(Clevis Yoke), 동축 드럼으로 가동 시 텅 빈 틈이 보이지 않게 마감한다.

---

## 2. Phase 1 → 4 선형 체크리스트

### Phase 1. 레퍼런스 & Master Blockout (**HITL Checkpoint 1**)
1. 대형 메카/차량은 6뷰 턴어라운드 + 핵심 기구(고관절·무릎 피스톤·서스펜션) 스튜디오 그레이 클로즈업으로 구조를 해석한다(2D AI가 같은 기구에서 2회 이상 오류를 내면 즉시 Blender 3D 블록아웃에서 물리 개연성으로 직접 해결).
2. `assembly/blockout.blend` 구축 + 유압 ROM 불변식 코드 검증 + `Cam_Ref` 비례 렌더.
3. *(HITL 1)* 전체 비례·기구 구조·파츠 분할표 확인.

### Phase 2. 파츠별 하드서피스 모델링, 로컬 원점 베이크 & 시각 비평 (자율)
1. **거리 비례 `LP_export` / `HP_bake_only` 분리**: 거대 메카 기준 `30~50mm` 미만 볼트·리벳·용접 비드·패널 그루브는 `HP_bake_only`에 분리해 트라이 예산을 실루엣·두께·클레비스에 집중한다.
2. **`Boolean → Bevel` 위생**: 모디파이어 전 `scale=(1,1,1)`, `Boolean`을 `Bevel`보다 먼저 배치, `Solidify(material_offset=1)`로 외장 도장/내부 프레임 재질 분리.
3. **로컬 원점 `(0,0,0)` 개별 베이킹**: 조립 상태에서 베이크하면 인접 장갑 간 케이지 크로스토크가 생기므로 반드시 파츠별 로컬 원점에서 `bake_maps.py` 실행(`BaseColor`, `Normal`, `AO`, `Curvature`, `ORM` + 도장용 `ClearCoat`).
4. **시각 비평 루프**:
   - `review_sheet.py --check-pbr-maps --profile pbr-prop` 통과 → `compare_pass1.png` (`--grayscale --grid`)로 `L1~L3` 결함 ≥ 3건 도출 → Pass 2 일괄 배치 수정 → `qa_check.py --profile game` + `mesh_stats.py` (예: 45k~80k tris).

### Phase 3. 강체 리깅, 인씬 ROM & 전 프레임 Clash 검증
1. 단일 `root` 본 하위 기계 계층별 `100% Rigid` 바인딩 + 유압 피스톤 양방향 `DAMPED_TRACK`(`_aim` 헬퍼 본) + 유연 호스/케이블만 스무스스텝 웨이트.
2. **원본 `.blend` 인씬 ROM 검증**(`crouch`, `leg_lift`, `arms_max`, 서스펜션 압축/신장)으로 장갑 왜곡·피스톤 이탈 없음 확인.
3. 비인간형/거대 메카 보행 모션은 필요 시 `video-gen-minimaxh3` `"Read, not Tracked"` 리듬 독해 → `animation-12-law` 키잉 → **`scripts/clash_check.py` 전 프레임 타 본 신규 교차 `0`** 통과 → `bake_action.py`.

### Phase 4. UE 익스포트, 라운드트립 & 절차적 웨더링
1. `export_asset.py --preset unreal_skeletal` (+ `gltf`) → Blender 빈 씬 재임포트(단일 `root`, 스케일 1.0, 액션·트라이·UV0 일치).
2. UE 임포트: `Substrate` Vertical Layering(`ClearCoat` 도장 + `Curvature`/`AO`/`PixelNormalWS.z` 절차적 3D 웨더링), `Modular Control Rig`(`Aim` 피스톤 솔버 + Foot IK), `PHYS_` 충돌체 구성.

---

## DO / DO NOT 불변식
- **DO**: 유압 피스톤은 반드시 블록아웃에서 ROM 스트로크 불변식을 코드로 검증하고, 익스포트 전 `clash_check.py` 0건을 통과한다.
- **DO**: 캐릭터의 기계 의수/장비 파츠라면 접합 커프스를 `owner`로 두고 캐릭터 트랙과 동일 스켈레톤·룩뎁 톤을 맞춘다.
- **DO NOT**: 조립 상태에서 한꺼번에 노멀/AO를 베이크하지 않는다(로컬 원점 개별 베이크 필수).
- **DO NOT**: `Bevel(harden_normals)` 뒤에 `Boolean`을 적용해 스플릿 노멀 음영을 깨뜨리지 않는다.
