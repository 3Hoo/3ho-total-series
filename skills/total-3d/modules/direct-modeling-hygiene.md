# Blender Direct & Procedural Modeling Directives

상자/소품, 정밀 하드서피스(무기·메카·가동 프롭), 건축물, 그리고 Geometry Nodes/Curve 기반 절차적 에셋(나무·식생·보도블록·기와·배선망·헤어 카드)을 Blender에서 직접 생성할 때, **플레이스홀더 박스나 뭉개진 모디파이어 덩어리에서 멈추지 않고 프로덕션 품질에 도달하기 위한 7대 디렉팅 원칙**이다.

> 파츠 분할 기준, 강체↔유기체 접합선 소유권, 가동 유격 검증 및 `bpy` 크래시 방지 수칙은 **[kinematic-clearance.md](kinematic-clearance.md)**를 따른다.

---

## 1. 레퍼런스 해체, 사전 스펙 & 지오메트리 경계 (Decomposition & Authority)

1. **사전 실척·하중 경로 & Master Blockout 선행 확인**:
   - 모델링 착수 전 실척(m), **하중/지지 경로(Load Path)**, 접합 소켓 치수, 관절 타입을 확정한다. 다파츠·하이브리드 에셋은 `assembly/blockout.blend`의 기준 원점과 소켓 경계 안에서 제작한다.
2. **매스 및 깊이 계층 분해**: Primary(주 실루엣 볼륨) → Secondary(서브 어셈블리·개구부·장갑/지붕 분할) → Tertiary(하드웨어·배선·식생·표면 디테일) 계층을 먼저 구분한다.
3. **실루엣 지오메트리(`LP_export`) vs 베이크 전용(`HP_bake_only`) 이원화**:
   - 인게임 카메라 거리에서 실루엣에 영향을 주는 구조물, 벽체/장갑 두께, 창틀·문틀 리세스, 루버/그릴 슬랫, 난간, 케이블은 **실제 익스포트 지오메트리(`LP_export` 컬렉션)**로 만든다.
   - 볼트 헤드, 리벳, 용접 비드, 미세 패널 조인트 등 미세 디테일은 **`HP_bake_only` 컬렉션**으로 분리해 노멀/AO/Curvature 베이크 소스로만 사용하고 익스포트 메시의 트라이 예산을 잠식하지 않게 한다.
   - 분리 임계값은 고정 치수(예: 8mm)를 쓰지 않고 **카메라 거리 비례**로 잡는다: FPS/1인칭 클로즈업 `~2–3mm`, 3인칭 캐릭터/중거리 `~8–15mm`, 거대 메카/원경 `~30–50mm`.
   - 표면의 어두운 얼룩, 빗물 자국, 캐스트 섀도우를 깊은 지오메트리 홈(Groove)으로 파지 않는다.
4. **레퍼런스 충돌 시 우선순위**:
   - 메인 확정 컨셉과 보조 멀티뷰 시트 간 세부 형상이 어긋날 때는 **메인 컨셉의 실루엣·비례 > 정면/측면 직교 뷰 > 보조 클로즈업** 순을 따르며, 소품의 가려진 기구 구조는 2D AI 재생성에 매몰되지 말고 물리적 개연성으로 직접 구축한다([reference-pack.md](reference-pack.md)).

---

## 2. 기준 카메라 잠금 및 초기 비례 검증 (Reference Camera & Proportion Lock)

1. **기준 카메라(`Cam_Ref`) 선행 세팅**: 첫 프리미티브 배치 직후 메인 레퍼런스와 동일한 종횡비, 화각, 높이·기울기, 소실점을 갖는 기준 카메라를 먼저 고정한다.
2. **1차 블로킹 비례 잠금**: 세부 디테일이나 불리언에 들어가기 전에 단순 프리미티브만으로 전체 폭·높이·깊이·포즈·네거티브 스페이스(관절 간격, 골목 폭, 개구부 비율)를 맞추고 `Cam_Ref` 뷰에서 검증한다.
3. **투시 보상 왜곡 금지**: 잘못된 카메라 위치나 화각을 만회하려고 지오메트리 비례를 억지로 늘리거나 찌그러뜨리지 않는다.

---

## 3. 5단계 점진적 구체화 (Progressive 5-Stage Construction: Macro → Micro)

초기 블로킹 박스를 최종 결과물로 둔갑시키거나 불투명한 단일 스크립트로 한 번에 끝내지 않고, 모든 어셈블리를 아래 5단계로 점진 진화시킨다:

| 단계 | 목표 | 핵심 작업 내용 |
| :--- | :--- | :--- |
| **Stage A**<br>**Primary Blocking** | 전체 실루엣 및 비례 확정 | • 주요 볼륨, 지형/베이스, 캐릭터/메카 포즈, 건축물 매스 배치 및 `Cam_Ref` 비례 검증 |
| **Stage B**<br>**Structural Refinement** | 물리적 두께 및 구조 분할 | • **두께 없는 평면(Zero-thickness sheet) 금지**: 모든 벽체·슬래브·장갑판에 실제 물리적 두께 부여<br>• 단순 직육면체에 큰 베벨을 주어 녹은 비누처럼 만드는 대신 **다각 챔퍼/사다리꼴 단면 프로파일을 로프팅(Lofting)**하고 모서리 베벨은 날카롭게 유지<br>• 열린 장갑판에 `Solidify` 적용 시 `material_offset = 1`을 활용해 외피와 두께면/내피 재질을 자동 분리 |
| **Stage C**<br>**Functional Hardware** | 기계·건축 하중 구조물 | • **메카/소품**: 하중 프레임, 회전 베어링, 힌지, 클레비스 요크, 유압 실린더·피스톤(실제 작동 유격 확보)<br>• **건축/환경**: 창문 멀리언(Mullion)·실(Sill)·린텔(Lintel), 처마 서까래, 지지 브래킷, 계단·난간 |
| **Stage D**<br>**Conduits, Foliage & Procedural Networks** | 배선·식생·반복 모듈 생성 | • **케이블·파이프·호스**: Curve 스플라인으로 시작 소켓과 끝 포트를 연결하고 관절 굽힘 여유(Slack) 및 고정 클램프 배치 (공중 부양·메시 관통 금지)<br>• **절차적 요소(Geometry Nodes)**: 나무(줄기→가지→잔가지 분기 및 잎 클러스터), 양치식물/덩굴, 기와지붕, 보도블록/석재 축조, 헤어 카드 스트립 |
| **Stage E**<br>**Microdetails** | 밀도 완성 및 베이크 소스 | • 볼트 서클, 리벳, 용접 비드, 통풍 그릴, 모서리 칩핑/파손, 간판/데칼 배치 (카메라 거리 기준 미세 디테일은 `HP_bake_only` 컬렉션에 분리) |

- **모듈형 빌드 스크립트 운용 (선택)**: 반복 수정이 잦은 하드서피스 파츠는 파츠별 빌드 스크립트(`build_<part>.py`, `--nobake` 지원, 트라이·BBox 오차 자동 출력)로 관리할 수 있다. 단, 사람이 `.blend`를 직접 수동 보정한 뒤에는 스크립트로 덮어쓰지 않는다.

---

## 4. 구조적 개연성 및 통제된 비정형성 (Coherence & Controlled Irregularity)

1. **기계적·건축적 개연성**: 모든 파츠는 명확한 기능(하중 지지, 토크 전달, 방열, 배수, 고정)을 가져야 한다. 공중에 떠 있는 장갑판, 어디에도 연결되지 않은 피스톤 로드, 구조물을 뚫고 지나가는 파이프를 금지한다.
2. **통제된 비정형성 (Uniform Grid 배열 금지)**:
   - 보도블록, 돌담, 목재 판자, 기와, 외장 패널, 식생을 완벽히 동일한 크기와 간격의 격자(Array)로만 나열하지 않는다.
   - 반복 요소에는 **폭·길이·두께·간격·미세한 축 기울기·높이 단차·모서리 마모도의 통제된 변주(Controlled Variation)**를 부여하되, 구조적 정렬이 무너질 정도의 무작위 노이즈(Chaotic Noise)는 피한다.

---

## 5. 지오메트리 & 베벨 위생 — 즉시 수정 원칙 (Stop-and-Fix Hygiene)

1. **모디파이어 전 스케일 초기화 (`Scale = 1, 1, 1`)**: `Bevel`, `Solidify`, `Boolean`, `Geometry Nodes` 적용 전에 반드시 오브젝트 스케일을 적용(`transform_apply(scale=True)`)하여 비균일 베벨 왜곡을 막는다.
2. **재질·크기 비례 베벨 & 불리언 노멀 보호**:
   - 부품 크기와 재질에 맞춰 베벨 폭을 차등 적용하고, `clamp_overlap = True`와 `Weighted Normal`을 활성화해 좁은 면이 붕괴하지 않게 한다.
   - `Bevel(harden_normals)`이 적용된 메시에 나중에 Boolean을 뚫으면 커스텀 스플릿 노멀이 깨져 얼룩 음영이 생긴다. 모디파이어 스택에서 **`Boolean`을 `Bevel`보다 먼저 배치**하거나, 별도 심 스트립(Seam Ring)/노멀 베이킹으로 처리한다.
   - 맞닿는 닫힌 서브파츠들을 정확히 `0.0` 평면에서 접촉시키면 버텍스 병합 시 비매니폴드(Non-manifold) 엣지가 생기므로 미세하게 파고들게(Overlap) 배치한다.
3. **불량 지오메트리 즉시 수정 (Stop-and-Fix)**: 동일 평면 겹침(Coplanar faces / Z-fighting), 뒤집힌 노멀, 불리언 찌꺼기, 비가동 파츠 간 의도치 않은 관통이 발견되면 다음 Stage로 넘어가기 전에 즉시 수정한다.

---

## 6. 헤드리스 PBR 3층 스케일 머티리얼 & 맥락 기반 웨더링 (Multi-Scale Material)

Blender 내부 룩뎁이나 하이폴리 베이킹 소스 재질을 구성할 때 **단색 BSDF, `Object Info` 단색, 단순 `Noise → ColorRamp → Bump` 1단계 조합을 금지**한다.
1. **헤드리스 실전 제작 경로 (반드시 아래 중 택1 이상 조합)**:
   - **`blender-pbr-materials` / `blender-stylized-npr` 직접 로드**: `$env:AGENT_SKILLS_DIR/blender-skills/blender-pbr-materials/SKILL.md` (`scripts/build_pbr_material.py`) 및 `blender-stylized-npr/SKILL.md`를 사용해 재질별 PBR 노드를 구성한다.
   - **Poly Haven CC0 텍스처 직접 활용**: 목재·단조 철·황동·석재·콘크리트 등은 Poly Haven 공개 API(`https://api.polyhaven.com/files/<asset_id>`)로 다운로드한 타일링 PBR 맵을 원화 톤·채도·Roughness에 맞게 조정해 사용한다.
   - **Cycles 필수 베이크**: `HP_bake_only` 디테일(리벳·홈·챔퍼)과 결합해 `$env:AGENT_SKILLS_DIR/blender-skills/blender-texture-baking/scripts/bake_maps.py`로 `BaseColor`, `Normal`, `AO`, `Curvature`, `ORM`을 모두 굽는다(`AO=1.0` 고정·`Normal` 생략 금지).
2. **Macro / Medium / Micro 3층 스케일 변주**:
   - **Macro**: 고도·채광 방향·대형 매스 단위의 완만한 색조·명도 변화
   - **Medium**: 개별 패널·석재 블록·목재 판자 단위의 채도/Roughness 편차, 빗물 흘러내림(Streaking), 모서리 마모
   - **Micro**: 콘크리트 기공, 주조 금속 입자, 브러시드 헤어라인, 나뭇결, 미세 스크래치 및 범프
3. **맥락 기반(Context-Sensitive) 웨더링**:
   - 돌출부/창틀 아래의 빗물 얼룩, 노출된 볼록 모서리의 칠 벗겨짐, 가동 관절 주변의 오일/그리스 흔적, 지면 접촉부의 먼지·이끼·습기처럼 물리적 맥락에 맞는 웨더링만 배치한다.
   - 언리얼 엔진으로 넘길 에셋은 정적 텍스처에 웨더링을 과도하게 고정 베이크하지 않고, **[baking-pbr.md](baking-pbr.md)** 및 **[unreal-lookdev-and-export.md](unreal-lookdev-and-export.md)**의 인엔진 절차적 웨더링과 역할을 분담한다.

---

## 7. 씬 계층 구조화, 비교 대조 및 계획된 2차 패스 (Scene Organization & Pass 2)

1. **컬렉션 계층 및 인스턴싱**: 오브젝트를 역할별 컬렉션(`LP_export`, `HP_bake_only`, `Cutters`, `Collision`)으로 분류하고, 반복되는 하드웨어나 식생은 링크드 데이터(`Alt+D`), 컬렉션 인스턴스, Geometry Nodes 인스턴싱을 사용한다.
2. **마일스톤별 비교 대조 & 계획된 2차 패스(Planned Pass 2)**:
   - Stage A~E 완료 시 `Cam_Ref` 및 레퍼런스와 동일 방향·플랫 라이트로 렌더하고 `shared/review_sheet.py`로 나란히 비교 시트를 만든다([verification-gate.md](verification-gate.md)).
   - 1차 빌드(Pass 1)가 시트보다 밋밋한 것은 정상이므로, 비교표에서 드러난 누락 2차 기구·배선·비정형 밀도·`HP_bake_only` 디테일을 **계획된 Pass 2**로 보강하고(필요 시 결손 부위 클로즈업 시트 추가), 미완성 플레이스홀더가 하나도 남지 않을 때 완료 처리한다 (실시간 뷰포트 녹화 요청 시 [viewport-timelapse.md](viewport-timelapse.md) 참고).
