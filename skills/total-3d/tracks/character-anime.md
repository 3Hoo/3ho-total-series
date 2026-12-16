# Track: Anime / Stylized NPR Character (`character-anime`)

젠레스 존 제로(ZZZ)·호요버스급 스타일라이즈드 애니메 캐릭터(인간형 및 퍼리/수인 포함) 제작 전용 완결 플레이북이다.
- **자율성 정책**: **엄격한 HITL 협업 기본** — ZZZ급 품질은 1~2mm 단위의 3/4 얼굴 실루엣, SDF 그림자 곡선, 앞머리 리듬, 의상 레이어 경계에서 결정된다.
  - **필수 HITL 체크포인트 4회**: ① Step 0 파츠-트랙 분해표 & 베이스 템플릿 선택 → ② 헤드·헤어·의상 분리 실루엣(정면·3/4·측면) 승인 → ③ 360° 라이트 Face SDF + ILM/Ramp/Outline 룩뎁 승인 → ④ 표정·앞머리 스텐실·스커트/헤어/꼬리 2차 물리 검증.
  - *(유저가 명시적으로 벤치마크/프로토타입 자율 완주를 요청한 경우에만 체크포인트를 자체 시각 비평으로 대체해 끝까지 완주한다.)*
- **Pre-VLM Sanity 프로파일**: `--profile char-anime` (BaseColor 필수, Normal·AO·ORM 선택 — 얼굴 Custom Normal+SDF 오탐 방지; `--ilm`, `--sdf` 선택 검증 지원).
- **필수 모듈**: [shading-npr-anime.md](../modules/shading-npr-anime.md), [reference-pack.md](../modules/reference-pack.md), [retopology.md](../modules/retopology.md), [rigging-and-uaf.md](../modules/rigging-and-uaf.md), [verification-gate.md](../modules/verification-gate.md), [unreal-lookdev-and-export.md](../modules/unreal-lookdev-and-export.md).

---

## 1. ZZZ급 아니메·퍼리 핵심 불변식 (PBR 캐릭터와 완전히 다른 5가지)

1. **베이스 헤드/바디 템플릿 우선 (0에서 AI 1샷 생성 금지)**:
   - `samples/INDEX.md`에 등록된 검증 베이스 메시(인간형 아니메 / 퍼리·케모노 주둥이·역관절 템플릿)가 있으면 **반드시 재사용·변형**해 눈·입 동심원 루프, 턱선, Face SDF UV, 커스텀 노멀 프록시를 보존한다.
   - 베이스 템플릿이 없는 프로토타입에서만 AI 3D를 **클린 이너 바디 가이드**로 사용하되, 얼굴·헤어·의상 오픈 쉘은 반드시 분리/재구축한다.
2. **파츠 분할 기준 (통바지 통합 vs 치마·외투 필수 분리)**:
   - **이너 바디 통합 가능 (숨김 면 삭제)**: 통바지·스타킹·레깅스·부츠·밀착 탑처럼 *안쪽 피부가 절대 노출되지 않고 사지 본을 그대로 따라 움직이는 고정 코스튬*은 가려진 바디 면을 삭제하고 대체한다.
   - **필수 분리 오픈 쉘 (`Solidify` 두께 + 독립 본/콜라이더)**: **플리츠/플레어 스커트, 오프숄더 카디건·오픈 재킷 자락, 망토, 리본**은 반드시 별도 메시로 분리한다. 절대 바디와 1샷 융합하지 않는다(팔·다리 가동 시 카디건이 치마를 끌어올리고 스커트가 찢어지는 치명적 결함 방지).
   - **독립 파츠 (6뷰 바디 시트에서 제외)**: **꼬리, 포니테일/트윈테일, 날개, 안경(투명 렌즈), 이마 보석, 무기/메카 의수**는 바디 시트에서 빼고 독립 제작한다(측면 꼬리가 정면 BBox 폭을 넓혀 투영 정렬이 틀어지는 문제 차단; 기계 의수·무기는 `mecha-vehicle.md`/`prop-item.md`로 위임).
3. **헤어 청크 리본 구조**: 찰흙 덩어리 대신 가닥별 테이퍼드 리본/튜브 메시 + 세로 루프 + 끝단 외향 노멀 + 엔젤링 직선 UV로 구성한다.
4. **셰이더·UV 도메인 분리 (`Face / Hair / Body / Cloth / Glass`)**:
   - 전신 단일 아틀라스 대신 최소 **Face(고밀도 대칭 UV + SDF) / Hair(직선 스트립 UV) / Body+Cloth(체크·망사 직사각 UV)**로 슬롯을 분리한다.
   - **물리 PBR 강제 금지**: 얼굴은 노멀맵·AO 대신 **타원체 프록시 `Custom Normal Transfer` + `Face SDF Shadow Map`**을 사용하고, 의상·헤어는 **`ILM Lightmap` + `1D Shadow Ramp LUT` + `Standard` 뷰 변환 + `NPR_OutlineNormal` 부위별 두께 제어**를 적용한다([shading-npr-anime.md](../modules/shading-npr-anime.md)).
5. **Lineless 디라이팅 시트 필수**: AI 멀티뷰·투영을 쓸 때는 반드시 **검은 2D 만화 외곽선 제거(`lineless flat albedo, no black ink outlines`)**를 명시해 귀 뿌리·턱·목에 잉크선 투영 오염(Projection Bleed)이 박히지 않게 한다.

---

## 2. Phase 1 → 4 선형 체크리스트

### Phase 1. Step 0 파츠-트랙 분해표 & Lineless 레퍼런스 (**HITL Checkpoint 1**)
1. 파츠 분해표 작성: ① 베이스(인간형/퍼리) 선택, ② 통합·숨김 면 삭제 부위(통바지·부츠 등), ③ 분리 오픈 쉘(스커트·오프숄더 카디건·망토), ④ 독립/위임 파츠(꼬리·포니테일·안경→`prop-item`, 메카 팔→`mecha-vehicle`), ⑤ 머티리얼 슬롯(`Face`, `Hair`, `Body_Cloth`, `Glass/Gem`).
2. 중립 A-포즈(팔 35~45° 하향, 꼬리·안경·음료컵·말풍선 제거) + **Lineless Flat Albedo** 직교 뷰 준비.
3. *(HITL 1)* 파츠 분해표 및 시트 승인.

### Phase 2. 조형, 파츠 분리 리토포 & UV (**HITL Checkpoint 2**)
1. **헤드 & 바디**: 템플릿 변형 또는 클린 이너 바디(`3d-gen-trellis2-mv` 또는 `3d-gen-pixal3d-mv` 시 내부 잔여 시트/뒤집힌 법선 정리 필수) → 눈·입 동심원 루프 및 3/4 앵글 코·볼·턱 실루엣 정밀 정리.
2. **의상 오픈 쉘 & 헤어 리본**:
   - 구조형 의상(플리츠 스커트·벨트·리본)은 이너 바디 기준으로 직접 모델링 + `Solidify` + **직사각 UV**(체크무늬·스트라이프 100% 선명).
   - 복잡한 드레이프 외투(오프숄더 카디건·후드)는 직접 드레이핑 또는 의상 착용 AI 가이드에서 쉘만 추출·내부 뚫기·이너 바디 유격 정리.
   - 인간형 아니메 헤어는 [HairDeck](../../total-comfy/workflows/3d-hair-hairdeck.md)(선택 설치)이 있으면 첫 초벌에 사용한다. 얼굴이 보이는 정면에서 정적 카드와 보조 본이 있는 헤어 전용 GLB를 생성한다. 두상에 피팅하고 정면·측면·후면에서 두피 노출과 간섭을 확인한 뒤, 카드 내부 단면을 정리하고 UV·웨이트를 보존한다. 카드를 통짜 리메시하지 않는다. 가닥의 실루엣이 맞지 않으면 직접 리본·튜브로 교정하거나 제작한다. 퍼리 꼬리·털과 비인간형 헤드에는 이 경로를 기본으로 적용하지 않는다.
3. **UV 전략**: `Face` 대칭 고밀도, `Hair` 수직 직선화, `Cloth` 체크/망사 직사각 전개, AI 파츠는 `smart_project` 금지 → **`xatlas`** 사용.
4. *(HITL 2)* 정면·3/4·측면 클레이 + 와이어 실루엣 및 파츠 분리 경계 확인.

### Phase 3. NPR 셰이딩, 룩뎁 & 시각 비평 (**HITL Checkpoint 3**)
1. [shading-npr-anime.md](../modules/shading-npr-anime.md) 및 `blender-stylized-npr/scripts/toon_setup.py` 적용:
   - 얼굴 `Data Transfer` 타원체 `Custom Normal` + `Face SDF` 맵(또는 2-band 클린 섀도우).
   - `BaseColor` + `ILM` + `1D Shadow Ramp` + **뷰 변환 `Standard`** (`AgX`/`Filmic` 회피).
   - `--smooth-normals`(`NPR_OutlineNormal`) + 버텍스 컬러/그룹으로 **입·눈 안쪽 아웃라인 0, 외곽 2~5mm** 제어.
   - 세부 눈·볼터치·명암 리터칭은 `blender-ucupaint-texturing` 협업 레이어 활용.
2. **Pre-VLM Sanity**:
   ```powershell
   uv run --no-project --with pillow --with numpy python "skills/shared/review_sheet.py" `
     --check-pbr-maps --profile char-anime --basecolor textures/T_Char_BC.png [--ilm textures/T_Char_ILM.png] [--sdf textures/T_Face_SDF.png]
   ```
3. **시각 비평 루프 (`Pass 1 → Pass 2`)**:
   - `[Ref | Model]` 3Q + Front + **Face Close-up** + **360° 라이트 회전 스트립**(얼굴 SDF 그림자 전이 검증) 시트 생성(`--grayscale --grid`).
   - *(HITL 3)* 3/4 얼굴 가독성, 360° 얼굴 그림자, 아웃라인 끊김/과두께, 체크·망사 선명도 승인.
   - `L4` QA: `qa_check.py --profile game` + `mesh_stats.py` (≤ 35k~50k tris, 슬롯 ≤ 5).

### Phase 4. 리깅, 표정·2차 물리, 익스포트 (**HITL Checkpoint 4**)
1. **스켈레톤**: 단일 `root` + 휴머노이드(`rig_check.py --profile unreal`) + **스커트 4~8본 링**, 카디건/자락·헤어·포니테일·귀·꼬리 보조 본 체인 + 허벅지/골반 충돌 캡슐.
2. **표정 & 스텐실**: 눈/입 2D 스타일 표정 블렌드셰이프(깜빡임·미소·놀람·>< 눈 등) + 앞머리 너머 눈썹 Stencil Mask 확인.
3. **인씬 Stress Pose & 루프 검증**: 팔 올리기(`arms_up`)·다리 들기(`leg_lift`)·목 회전 렌더로 **카디건↔치마 끌림 0, 허벅지↔스커트 관통 0** 확인 *(HITL 4)* → `clash_check.py` 전 프레임 `0` → `bake_action.py` + `loop_check.py`.
4. **2단 라운드트립**: `export_asset.py --preset unreal_skeletal` (+ `gltf`) → Blender 빈 씬 재임포트(Custom Normal·`NPR_OutlineNormal` 보존, 단일 `root`, 스케일 1.0) → UE `Substrate Toon` / Ramp / `KawaiiPhysics`·`AnimDynamics` 연결.

---

## DO / DO NOT 불변식
- **DO**: 스커트·오프숄더 카디건·꼬리·안경은 반드시 분리 파츠로 설계하고, 6뷰 시트에서 꼬리/비대칭 돌출물과 2D 검은 외곽선을 제거한다.
- **DO**: `Standard` 뷰 변환에서 룩뎁을 검증하고, `--profile char-anime`로 Sanity 체크를 실행한다.
- **DO NOT**: 얼굴에 일반 탄젠트 노멀맵/강한 AO 베이크를 씌워 코·볼에 지저분한 3D 음영을 만들지 않는다.
- **DO NOT**: `qa_check.py`의 비일관 노멀(winding)·부유 아일랜드 에러를 남긴 채 익스포트하지 않는다.
