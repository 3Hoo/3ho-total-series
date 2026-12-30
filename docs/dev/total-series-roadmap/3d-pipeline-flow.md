# Total 3D · 컨셉에서 게임 적용까지

> **정본(SSOT) 안내**: 3D 파이프라인 Mermaid 정본과 단계별 교체 가능 모듈 목록은 **[skills/total-3d/README.md](../../../skills/total-3d/README.md)**입니다. 이 문서는 개발 로드맵의 검증 현황, 모션 상세 흐름, 단계별 실행 카드를 함께 관리합니다. 최상위 흐름 Mermaid의 단계 ID는 `skills/total-3d/README.md`와 항상 싱크합니다.

[전체 마일스톤](handoff.md) · [수용 기준](functional-spec.md) · [구현 범위](implementation-spec.md) · [Mermaid 정본](../../../skills/total-3d/README.md) · [통합 제작](../../../skills/total/SKILL.md) · [Canvas 보드(선택)](../../../skills/total-board/SKILL.md)

캐릭터·프롭은 신규·외부 에셋 모두 [진행 지도](../../../skills/total/templates/handoff.md)와 [사용자 확인 범위](../../../skills/total/SKILL.md#캐릭터와-프롭의-필수-사용자-확인)를 대조합니다. ① 계획 합의, ② 중립 제작용 원화 전 세트 승인, ③ 각 파츠 승인에서 실제 응답을 기다립니다. 연출은 별도 요청 시에만 중립본 검수 후 사본에 적용합니다.

**권장 작업 화면**: 에이전트 채팅에서 목표와 수정 범위를 정한다. 메인 도구는 작업에 맞춰 Blender·Unreal Editor·Kimodo UI로 바꾼다. 게임 리포의 `ART.md`와 에셋별 `.game-asset/<이름>/handoff.md`에서 재개하고, 요청이나 기존 보드 재개 시 Unreal Canvas를 선택적으로 활용한다.

## 1. 전체 흐름

실선은 제작·분기, 점선은 원인 단계로 돌아가는 국소 수정 경로입니다. 단계 ID와 분기(가동 시 `Rig → Motion`, 엔진 적용 요청 시 `Engine`)는 [skills/total-3d/README.md](../../../skills/total-3d/README.md)와 동일합니다.

[Artist Controls](../../../skills/total/SKILL.md#artist-controls)는 미감 결정과 편집성 확인 단계다. 도식의 형상·표면·인계 지점 외에도 수정 비용이 크게 늘기 전에 반복한다. 가동 에셋은 전체 클립 제작 전에 대표 동작을 정속으로 대조한다. 검수 1~5의 기술 판정이나 Canvas 설정은 ①~③을 대신하지 않는다.

```mermaid
flowchart TB
  ART["ART · 프로젝트 기준과 Handoff 확인"] --> Concept["Concept · 텍스트 컨셉과 참고 자료"]
  Concept --> ArtistControls["Artist Controls · 조절과 보호 범위"]
  ArtistControls --> Split["Split · 파츠·부품·소켓·슬롯·UV 경계와 전략"]
  Split --> Map["Handoff · 모든 파츠의 마일스톤·의존성 기록"]
  Map --> Plan{"① 사용자와 컨셉·분리·생성 계획 합의?"}
  Plan -->|수정| Split
  Plan -->|합의| PartArt["전체 → 모든 파츠·부품의 각도별 중립 제작용 원화"]
  PartArt --> Parts{"② 전 세트 정합 및 사용자 디자인 승인?"}
  Parts -->|누락·수정| PartArt
  Parts -.->|분해 변경| Split
  Parts -->|승인| Current["현재 파츠 하나"]
  Current --> S1["S1 · Stage 1 · 형상 (Shape)<br/>직접 조형 · 생성 초벌 · 베이스 피팅 → 세부 완성"]
  Current -.-> ExtHigh["기준 확인 · 외부 하이폴리"] -.-> ShapeChoice
  Current -.-> ExtGLB["기준 확인 · 외부 게임용 GLB"] -.-> SurfaceChoice
  Neutral -.->|가동 요청| ExtRig["기준 확인 · 기존 리그 · 클립"] -.-> Rig
  S1 --> ShapeChoice["형상 검증 · 윤곽·비례 오차 측정<br/>미결 비례·깊이를 정밀 작업 전에 선택"]
  ShapeChoice --> S2["S2 · Stage 2 · 위상 · UV (Retopo & UV)<br/>total-retopo · Blender · xatlas/LSCM"]
  ShapeChoice -->|게임 메시 직출 · UV와 슬롯 확인 완료| SurfaceChoice
  S2 --> SurfaceChoice["대표 부위 시험 적용·검증<br/>원화 → 작화·제약 → 적용 결과"]
  SurfaceChoice -.->|작화·입력 누락| Concept
  SurfaceChoice -->|현재 파츠 안에서 확장| S3["S3 · Stage 3 · 텍스처 · 표면 (Texture)<br/>total-texture · Cycles 베이크 · 페인팅"]
  SurfaceChoice -->|기존 맵 또는 무텍스처 확인| S4
  S3 --> S4["S4 · Stage 4 · 재질 · 프리뷰 (Material)<br/>total-material · 경량 프리뷰 · 레시피"]
  ShapeChoice -->|하이폴리만 요청| Single
  S4 --> Single["단독 원화 대조 · 정량·미감 검수 · 수정과 재측정"]
  Single --> Confirm{"③ 현재 파츠 사용자 승인?"}
  Confirm -->|수정| Current
  Confirm -->|승인 · 다음 파츠| Current
  Confirm -->|전부 승인| Assemble["Assemble · Stage 5 · 중립 조립 · 절차 배치 (Assemble / PCG)<br/>소켓 조립 · GN/PCG · 룩 보정"]
  Assemble --> Neutral["중립 조립본 검수 · 원본 보존"]
  Neutral -->|정적 · 엔진 요청| Engine["Engine · Stage 6 · 엔진 임포트 (Engine Import)<br/>UE 메시 · 재질 · 충돌체 · 소켓"]
  Engine --> Handoff["전체·파츠 재측정 및 미감 검수<br/>조절과 복원 검증"]
  Handoff --> Done["Done · 납품 & handoff.md 갱신<br/>요청 범위 검증 · 채택본 기록"]
  Neutral -->|정적 · 파일만| Handoff
  Neutral -->|가동 요청| Rig["Rig · Stage 7 · 리깅 (Rigging · 가동 시)<br/>기존 리그 · 직접 리깅 · 초벌 AI 리그"]
  Rig --> TimingChoice["동작 검증 · 대표 구간 궤적·타이밍 측정"]
  TimingChoice --> Motion["Motion · Stage 8 · 모션 · 게임 조합 (Motion · 가동 시)<br/>재사용 · 직접 키잉 · total-motion · UAF/Chooser"]
  Motion -->|파일만| Handoff
  Motion -->|엔진 요청| Engine
  ShapeChoice -.->|방향 수정| S1
  S4 -.->|형상/위상/표면 국소 수정| S1
  Neutral -.->|파츠 룩/접합 수정| Current
  Engine -.->|재질/충돌 설정 수정| Assemble
  Motion -.->|변형/웨이트 수정| Rig
  Handoff -.->|오차·주석에 따라 형상 수정| Current
  Handoff -.->|가동 구간 수정| Motion
```

### 보유한 자료에 따라 시작점 선택

| 어떤 입력이 있나? | 어디서 시작하나? | 무엇을 확인하나? |
|---|---|---|
| 아이디어·컨셉 시트 | 텍스트 컨셉 → [파츠별 제작표](../../../skills/total/SKILL.md#파츠별-제작표) → 계획 합의 → 제작용 원화 승인 | 카메라 거리, 실척, 스타일, 삼각형·슬롯 예산 |
| 외부 하이폴리 | Stage 2 | 분리할 파츠, 변형 부위, 베이크용 원본 |
| 게임용 GLB와 UV | Stage 3 또는 맵이 있으면 Stage 4 | 노드·슬롯·표면·맵별 UV, 가림과 재질 경계 |
| 채택한 파츠·조립본 | 조립 또는 UE 임포트 | 채택한 버전과 배치·레시피의 일치 |
| 기존 리그·클립 | 리그 검증 또는 검증된 리그의 동작 제작 | 기준 자세·스케일·본 대응·이동 루트·동작 사용권 |

**중간 진입은 재제작을 생략하는 것**이다. 입력 적합성과 해당 납품 범위의 필수 검사는 생략하지 않는다. 게임 적용 시 정적 에셋은 검수 1~3, 가동 에셋은 검수 1~5가 기준이다. 기존 승인본은 입력과 사용 조건이 일치하는 범위에서 재사용한다. 원본은 보존하고 입력 해시와 재현 설정은 자동 기록한다. 용도에 맞는 권리가 없으면 해당 분기를 열지 않는다.

**검수 1~5에 공통으로 적용한다.** Canvas를 선택했다면 자동 검수와 사람 검수를 독립 설정한다. 둘 다 켜면 자동 검수 후 사람이 해당 버전을 승인한다. Canvas의 자동 수정 설정은 에이전트의 제작·검수 반복 횟수를 정하지 않는다. 필수 기술 검사 실패나 승인 대기를 통과로 기록하지 않는다. 실패한 결과는 마지막 정상본을 대체하지 않는다. Canvas 실행 토글과 관계없이 에이전트는 [정량 대조와 재검증](../../../skills/total/SKILL.md#정량-검증과-수정-루프)을 수행한다.

텍스트와 주석본을 버전·뷰·프레임에 연결한다. 원본과 주석을 분리하고 같은 조건에서 변경 부위·보호 영역·전체를 다시 측정한다. 이전 승인을 새 버전에 승계하지 않는다.

## 2. 파츠 제작과 검수 1

```mermaid
flowchart TB
  concept["텍스트 컨셉 · 참고 자료"] --> split["Step 0 · 분리와 생성 계획 합의"]
  split --> art["전체·각 파츠·부품의 각도별 중립 제작용 원화 승인"]
  art --> current["현재 파츠 하나"]
  current --> s1["Stage 1 · 형상<br/>직접 조형 · 생성 초벌 · 베이스 피팅 → 세부 완성"]
  s1 --> s2["Stage 2 · TotalRetopo<br/>변형 · 얇은 셸 · 기계 · 유기체 · 정적 LOD"]
  current --> ext["외부 하이폴리 · 입력 검사"] --> s2
  current --> gameMesh["외부 게임용 GLB · 입력 검사"] --> mesh
  s2 --> mesh["Stage 2 마감 · 게임 메시<br/>UV 전개·패킹 · 슬롯과 소켓 확인"]
  s1 -->|게임 메시 직출| mesh
  mesh --> proof["대표 부위 시험 적용·검증"]
  proof -->|직접 작화·전사 확장| s3["Stage 3 · TotalTexture<br/>정렬 뷰 전사·복원 / 그래디언트 / 데칼"]
  high["베이크용 하이폴리"] --> maps["게임 메시에 노멀 · AO 베이크"]
  proof -->|현재 파츠 베이크| maps
  maps --> s3
  proof -->|기존 맵 또는 무텍스처| s4["Stage 4 · TotalMaterial<br/>재질 정의 · 프리뷰 · 레시피"]
  s3 -->|선택 표면 · textures.json| s4
  s4 --> check["검수 1 · 단독 제작용 원화와 파츠의 정량·미감 대조"]
  s1 -->|하이폴리만 요청| check
  check -->|사용자 승인 · 다음 파츠| current
  check -->|전부 사용자 승인| next["중립 조립과 검수"]
  check -.->|수정| revise["형상 1 / 위상·UV 2 / 표면 3 / 재질 4<br/>해당 공정부터 영향받는 결과만 갱신"]
  classDef gate fill:#d6f6ee,stroke:#167462,color:#10493e
  classDef fix fill:#fff0dc,stroke:#ac6420,color:#733b10
  revise -.->|영향받은 결과 재검수| check
  class check gate
  class revise fix
```

- **교환 기준**: 단계 간에는 표준 GLB, 편집 원본은 `.blend`로 보존한다. 부위 이름이나 특정 생산자의 부속 문서를 요구하지 않는다. GLB만으로 소실된 쿼드·심 연결은 추정하지 않는다.
- **도구 경계**: 사람·에이전트가 Canvas에서 Stage 1~4를 각각 독립 노드로 다룬다. Python API·CLI는 공정을 조합하고, 공용 GLB 로더·기하 연산은 TotalCore, 전문 연산은 해당 도구가 맡는다. Blender·OpenClare는 별도 프로세스로 실행한다.

## 3. 조립에서 리그까지 · 검수 2~4

```mermaid
flowchart TB
  parts["전 파츠 사용자 승인본 · 파츠별 material.json"] --> assembly["일반 조립<br/>소켓 · 접합부 · 간섭"]
  parts --> repeat["반복 배치<br/>Geometry Nodes / Unreal PCG"]
  assembly --> look["TotalMaterial calibrate<br/>원본 유지 · 배치별 색과 거칠기 보정"]
  repeat --> look
  look --> g2["검수 2 · 조립 시트와 배치 확인"]
  g2 -.->|불일치| tune["접합·배치 또는 룩 수정"]
  tune --> look
  g2 -->|handoff.json + recipe.json| engine["UEImport · 메시 · 재질 · 충돌 · 소켓"]
  engine --> g3["검수 3 · UE 실렌더와 채택본 대조"]
  g3 -.->|엔진 설정 오류| engine
  g3 -->|정적| done["게임 내 배치 확인 → 납품"]
  g3 -->|가동| rig["기존 리그 우선 · 없으면 직접 제작 또는 초벌"]
  rig --> g4["검수 4 · 가동 범위 · 웨이트 · 표정 · 리타겟"]
  g4 -.->|변형 결함| rig
  g4 -->|통과| next["동작 제작용 타깃 리그"]
  classDef gate fill:#d6f6ee,stroke:#167462,color:#10493e
  classDef fix fill:#fff0dc,stroke:#ac6420,color:#733b10
  classDef pending fill:#e1ebff,stroke:#3866aa,color:#163964
  class tune fix
  class engine pending
  class g2,g3,g4 gate
```

## 4. TotalMotion · 무엇을 만들고 무엇을 재사용할까?

한 클립 전체에 한 가지 방법을 강제하지 않는다. 예를 들어 **보행은 재사용하고, 상체와 손가락은 직접 키잉하고, 경사면 접지는 게임에서 계산**한다.

```mermaid
flowchart TB
  intent["구간·본 영역별 계획<br/>루트 이동 주체 · 접촉 · 이벤트 · 가변 목표"]
  intent --> base["기존 클립 우선<br/>재사용 · 리타겟"]
  intent --> draft["인간형 초안<br/>Kimodo · 문장과 경로"]
  intent --> keys["키포즈·참고 영상·실사<br/>직접 제작 또는 추출"]
  keys --> clip["클립 후보 · 구간과 레이어 결합"]
  base --> clip
  draft --> clip
  clip --> fit["타깃 리그에 적용<br/>원본 리듬 보존 · 접지와 관통 국소 보정"]
  fit --> qa["검수 5 · 클립 확인<br/>실제 스킨 · 장비 · 루프 · 이벤트 · 연출"]
  qa -.->|실패 구간만 수정| fit
  qa -->|승인 클립| game["UE 게임 조합 → 검수 5 실플레이"]
  intent -->|클립과 독립| rule["실시간 규칙<br/>지형 · 시선 · 반동"]
  rule --> game
  classDef gate fill:#d6f6ee,stroke:#167462,color:#10493e
  classDef pending fill:#e1ebff,stroke:#3866aa,color:#163964
  class qa gate
  class game pending
```

### 직접 키잉과 영상 활용

```mermaid
flowchart TB
  idea["동작 의도 · 키포즈 · 타이밍"] -->|영상 없이| key["사람 또는 에이전트 직접 키잉<br/>Blender · Sequencer"]
  idea -->|목표 영상 제작| gen["VideoGen · 허용된 모델 또는 승인 API"]
  gen --> ref["목표·참고 영상<br/>실루엣 · 무게중심 · 리듬 · 궤적"]
  video["촬영·보유 영상 · 권리 확인"] -->|참고| ref
  ref -->|추출 없이| key
  video -->|실사 추출 승인 시| rgb["RGBMoCap<br/>상용 경로 승인 대기"]
  key -->|크리처·과격 동작| creature["VLM 키잉 → Control Rig<br/>접지 · 제약 · 반동 시뮬레이션"]
  key -->|포즈 사이 연결| bridge["MotionBricks<br/>길이와 이벤트 시각 재확인"]
  key -->|정밀 동작| clip["클립 후보 → 타깃 리그 적용"]
  creature --> clip
  bridge --> clip
  rgb --> clip
  classDef pending fill:#e1ebff,stroke:#3866aa,color:#163964
  class rgb,gen pending
```

목표 영상은 지정한 시점의 스트립과 대조하고, 참고 영상은 채택한 연출 요소만 비교한다. 실사 추출은 촬영·출연·추출 권리와 백엔드 승인이 모두 필요하다. [크리처 영상 추출 실증](../total-motion/tasks/T12.md)에서 탈락한 MoCapAnything은 제외한다. [MotionBricks 포즈 연결](../total-motion/tasks/T6.md)은 현재 고정 루트 등 입력 조건을 만족하는 구간에만 쓴다.

### Kimodo · 직접 편집과 일괄 생성

```mermaid
flowchart TB
  board["Canvas · 동작 요청<br/>속도 · 경로 · 시점 · 고정할 접촉"]
  board -->|아티스트| ui["공식 로컬 웹 UI · 편집 실증<br/>구간 프롬프트 · FK 키포즈 · 손발 · 경로"]
  board -->|에이전트| batch["Python 일괄 생성 · 실험 검증<br/>동작 유형 × 조건 × 시드"]
  ui --> save["작업본 보존<br/>모션 NPZ · 제약 JSON · 설정"]
  batch --> save
  save -.->|선택 후보 다시 편집| ui
  save --> source["SOMA 원본 확인<br/>리듬 · 실루엣 · 동선 · 예측 접촉"]
  source --> target["TotalMotion · 변환과 타깃 스킨 검사<br/>루트 분리 · 체형 차이 · 손발과 장비"]
  target --> compare["Canvas · 같은 시점과 속도로 비교<br/>원본 / 리타겟 직후 / 국소 보정본"]
  compare -.->|연출 수정| ui
  compare -.->|변환·접촉 오류| target
  compare -->|기술 검사와 연출 승인| accepted["승인 클립 → UE 인계"]
  classDef pending fill:#e1ebff,stroke:#3866aa,color:#163964
  classDef gate fill:#d6f6ee,stroke:#167462,color:#10493e
  class accepted pending
  class compare gate
```

- **편집**: [공식 UI](https://research.nvidia.com/labs/sil/projects/kimodo/docs/interactive_demo/index.html)에서 제약을 바꾸고 다시 생성한다. [Save Example](https://research.nvidia.com/labs/sil/projects/kimodo/docs/interactive_demo/export_results.html)으로 모션·제약·설정을 묶는다. 방향·손끝 제약은 원본과 따로 대조한다. 바깥 구간까지 그대로 보존해야 하면 Blender·Sequencer에서 필요한 키만 수정하고 전후를 대조한다.
- **변환**: Kimodo의 NPZ는 편집용이지 UE나 공통 클립에 그대로 넣는 형식이 아니다. 좌표·기준 자세·시간축·루트·발 접촉을 확인하고 변환한다. 타깃에서 손이 몸을 뚫으면 체형과 본 대응부터 점검한다. 양팔을 일괄적으로 벌리지 않는다.
- **사용 범위**: [가중치 사용 예외](../total-motion/functional-spec.md)는 공식 MotionBricks SOMA, Kimodo-SOMA-RP-v1.2와 지정 Llama 3 인코더의 로컬 추론에 한정한다. 학습·가중치 재배포·BONES 평가 샘플 및 파생 동작은 제외한다. 게임에는 생성 모델을 넣지 않는다.

## 5. 게임 조합과 검수 5

```mermaid
flowchart TB
  clips["승인 클립 · 접촉 · 이벤트 · 워프 구간"] --> direct["지정 클립 재생<br/>연기 · 공격 · 상호작용"]
  clips --> db["이동 후보 → Pose Search DB<br/>출발 · 정지 · 회전 · 속도 전환"]
  db --> search["Motion Matching<br/>현재 포즈와 목표 궤적으로 검색"]
  direct --> mix["UAF · Chooser<br/>상황별 선택 · 본 마스크 · 가중치"]
  search --> mix
  mix --> root["이동 주체는 구간당 하나<br/>Mover 또는 클립 루트 · 필요 구간만 워핑"]
  proc["실시간 규칙 · 지형과 대상"] --> finalPose["최종 포즈<br/>필요한 IK · Control Rig · 물리만 적용"]
  root --> finalPose
  finalPose --> g5["검수 5 · 실플레이<br/>전환 · 접지 · 관통 · 이벤트 · 비용 · 리듬"]
  g5 -.->|실패| fix["원인별 수정<br/>클립 / 검색·레이어 / 이동·워프 / 리그"]
  g5 -->|통과| ship["에셋·설정 패키징<br/>Canvas에 UE 사용 지점과 검증 근거 연결"]
  classDef gate fill:#d6f6ee,stroke:#167462,color:#10493e
  classDef fixup fill:#fff0dc,stroke:#ac6420,color:#733b10
  fix -.->|수정 반영 후 재실행| g5
  classDef pending fill:#e1ebff,stroke:#3866aa,color:#163964
  class db,search,mix pending
  class g5 gate
  class fix fixup
```

**게임 조합은 목표 설계다.** Unreal Animation Framework(UAF)는 동작을 조합하고, Chooser는 상황에 맞는 후보를 고른다. Pose Search는 기존 클립을 검색한다. 클립 단독·절차 단독·혼합을 같은 조건으로 대조하고, 보정 가중치가 0일 때 원래 자세로 돌아오는지 확인한다. 임포트 성공과 실제 게임 검증은 구분한다.

## 6. 검증 범위

| 구간 | 확인한 범위 | 아직 확인할 것 |
|---|---|---|
| 형상 → 검수 1 | [Moss Crown](implementation-spec.md) · 절차 조형 → 477,540개에서 19,800개로 삼각형 감면 → UV → 이끼·암석 각 10뷰 전사 → 2K PBR | 이 사례의 UE 임포트와 충돌 정밀도, 가동 파츠의 위상 품질 |
| 파츠 → 조립 룩 | [단독 GLB와 복수 표면·UV](../total-material/tasks/T8.md), [Canvas 실패 차단](../total-material/tasks/T5.md) | 조립 레시피에서 UE 실재질까지의 범용 자동 적용 |
| 리그와 엔진 | 별도 보행 1종의 [UE 이벤트·루트·워핑](../total-motion/tasks/T9.md), [54본 ↔ SOMA 77본 양방향 IK](../total-motion/tasks/T10.md) | 승인된 별도 GEM-X 입력, 범용 리깅과 변형 품질 |
| 직접 키잉 | [크리처 도약](../total-motion/tasks/T13.md)과 [보행 중 손가락 조작](../total-motion/tasks/T14.md) 연출 검수 통과 | 목표 영상 기반 키잉과 상용 실사 추출 |
| Kimodo | [경로·포즈 생성](../total-motion/tasks/T16.md), [이동 80개 중 경로 지정 40개 → 관절 선별 32개 → 타깃 검사 통과 후진 1개](../total-motion/tasks/T17.md), [팔 동작 비교](../total-motion/tasks/T18.md), [공식 UI 저장·재로드와 Canvas 비교](../total-motion/tasks/T19.md) | 방향·손끝 제약 보존, UI 자동 연결, 원본 보존형 보정과 접지, UE 자동 인계 |
| 게임 조합 | 개별 클립 재생과 일부 엔진 기능 | [모션 매칭 DB·실플레이 전환과 성능](../total-motion/functional-spec.md) |

## 7. 단계별 실행 카드

### [카드 1] Look-Ahead 파츠·부품 분할 체크리스트 (`Stage 1~4 + Rig` 역산)
> Stage 1 전에 아래 질문으로 분리 단위를 정한다. 독립 파츠는 단독 기준 이미지를 확보하고, 표면만 다르면 슬롯이나 베이크 입력으로 분리한다.

| # | 분할 질문 (역산 대상) | `YES`일 때의 처리 | 대표 예시 |
| :---: | :--- | :--- | :--- |
| **1** | **표정·관절·강체 구동·물리**가 다른가? (`Rig`) | 독립 메시 + `owner/mate` 소켓 지정 | 두상 외피 vs 안구·눈썹·속눈썹·구강·헤어 / 메카 실린더·외판 |
| **2** | **셰이더·블렌드 모드**가 다른가? (`Stage 4`) | 머티리얼 경계 분리 (`Opaque`/`Masked`/`Translucent`/`FaceSDF`) | 각막(반사), 속눈썹(알파), 피부(`FaceSDF`), 유리창 |
| **3** | **반복 배치(GN/PCG) 또는 교체** 부품인가? (`Assemble/PCG`) | 마스터 부품 1~3종만 제작 (`GN_PCG_instance` / `SOCKET_*`) | 지붕 기와·벽돌, 기둥, 창틀, 볼트·너트, 전깃줄, 방열핀 |
| **4** | **실루엣 영향 없이 표면 요철만** 주는가? (`Stage 3`) | **`HP_bake_only`**(원본 보존·게임 메시에서 제외) 또는 `Decal/Trim` | 작은 볼트·리벳, 기판 패턴, 얕은 방열 홈 |
| **5** | 통짜 AI 생성 시 **뭉개지거나 내부가 붙는가?** (`Stage 1`) | AI 입력 전 선분리하거나 **Blender 코드 모델링**으로 전환 | 가는 전깃줄, 속 빈 실루엣, 겹친 외판, 안구·치아 |

### [카드 2] 파츠별 Stage 1~4 선택

| 공정 | 선택 기준 | 인계 전 확인 |
|---|---|---|
| **1 · 형상** | [하이폴리](../../../recipes/3d/highpoly.md)는 다방향 원화를 기준으로 직접 설계·생성 초벌(단일뷰·4뷰)·[베이스 피팅](../../../recipes/3d/character-fit.md)을 파츠별로 선택한다. 체적 복구와 표면 전사는 필요한 곳만 적용한다. | 실척·축·피벗·분리 상태. Splat은 게임 메시로 넘기지 않는다. |
| **2 · 위상** | [TotalRetopo](../../../packages/total-retopo/README.md)의 변형·소켓, 얇은 셸, 하드서피스, 유기·혼합 프로파일은 외부 쿼드 리토포 도구 OpenClare를 사용한다. 정적 LOD는 Blender Decimate를 쓴다. 적격 게임 메시 직출은 리토포를 건너뛴다. | [형상별 가이드](../../../recipes/3d/retopology.md)에 따라 변형 링·두께·크리즈·소켓을 확인한다. 히어로·가동 파츠 원본은 올쿼드, 비다양체·퇴화·자기교차 0건을 요구한다. UV는 별도로 전개·패킹하고 검사한다. |
| **3 · 표면** | [TotalTexture](../total-texture/handoff.md)의 가이드·전사·복원, 그래디언트, 색·요철 데칼을 필요한 표면에만 조합한다. PBR은 기하 맵과 원본 질감, NPR은 색면·FaceSDF·ILM·커스텀 노멀, 반복 부품은 트림·타일을 검토한다. | 전사는 색상 생성과 별개다. 10뷰 가이드에 정렬된 관측을 UV로 역투영한다. 가려진 면·심·미복원 영역과 미선택 표면 보존을 확인한다. UltraTex의 별도 상용 허가가 필요한 생성 분기는 승인 전 제외한다. |
| **4 · 재질** | [TotalMaterial](../total-material/handoff.md)의 `define`은 GLB에 외부 맵·재질 설정을 선택 적용한다. `render`로 같은 정의를 다시 비교한다. | `material.json`과 `recipe.json`, 모델과 시트를 연결한다. 검수 1에서 전체·확대·회전으로 기준 이미지와 대조한다. |

### [카드 3] 도메인별 분해 + 라우팅 실전 예시

| 도메인 | 파츠/부품 | 역할 (분할 이유) | Stage 1 | Stage 2 | Stage 3 | Stage 4 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **자연물** | 이끼 절벽 | `LP_export` (게임용 메시) | Blender 절차 조형 | 감면·UV | 상부 노출 마스크와 멀티뷰 전사 | PBR 재질 정의 |
| **얼굴** | 두상 외피 | `LP_export` (표정·`FaceSDF`) | [얼굴 피팅·눈과 입 국소 조형](../../../recipes/3d/anime-character.md) | 변형 링·소켓 | `FaceSDF+ILM` + 그래디언트/멀티뷰 전사 | NPR 재질 정의 |
| **얼굴** | 안구 · 속눈썹 · 눈썹 · 구강 | `LP_export` (각막/알파/표정 분리) | `by blender` | 코드 직출 | 홍채 데칼 / 알파 | NPR 재질 정의 |
| **메카** | 외판 · 유압 실린더 | `LP_export` (구동·실루엣) | `by blender` | 코드 직출 / 하드서피스 | 기하 맵 + 절차적/데칼 | PBR 재질 정의 |
| **메카** | 볼트 · 기판 · 방열 홈 | `HP_bake_only` (요철 전용) | `by blender` | 불필요 | 외판 노멀·AO에 베이크 | 외판과 합산 |
| **건축** | 기둥 · 벽 · 지붕 기와 | `GN_PCG_instance` (반복 모듈) | `by blender` | 직출 / `Decimate` | `Trim / Tileable` + 그래디언트 | PBR 재질 정의 |

### [카드 4] 조립 (`Assemble`) vs 절차적 (`GN / UnrealPCG`) → `검수 2`
- **일반 조립**: `owner`/`mate` 소켓(드리프트 `< 0.1 mm`, 목표 `0.0 mm`), `clash_check.py` `0`건.
- **절차적 (`GN / UnrealPCG`)**: 마스터 파츠를 Blender `Geometry Nodes` 또는 `Unreal PCG`로 배치·변주 구성 + 시드/스케일 3케이스 스윕 검증.
- **전체 룩 보정**: 두 경로 모두 `calibrate`로 파츠 검수본의 해시와 배치를 연결한다. 색과 거칠기는 배치별로 조정하고 파츠 원본은 유지한다.
- **`검수 2`**: `Auto`(전체·접합부 확대·회전/스윕 검증) → `Human`(조립 전체 조화·밀도 미감).

### [카드 5] UEImport → 검수 3 · 목표 절차
- 검수 2에서 채택한 `handoff.json`과 `recipe.json`의 `M_`·`MI_` 레시피로 UE에 일괄 임포트한다. BaseColor와 발광은 sRGB, 마스크는 `sRGB=False`·`TC_Masks`, 노멀은 DirectX `-Y`로 설정한다. 충돌체(`UBX_`/`UCX_`/`PHYS_`)와 소켓은 별도로 확인한다.
- **`검수 3`**: `Auto`(UE 실렌더 vs 검수 2 승인본 및 Stage 4 기준 대조, cm BBox, 텍스처 설정, 충돌체) → `Human`(실제 UE 라이팅 룩뎁 미감).

### [카드 6] 리깅 (`Rigging`) → `검수 4`
- **기존 적격 리그를 우선 사용**한다. 인간형은 UE5 호환 54본을 유지하고 `SOMA-X`/`GEM-X`용 양방향 `IKRig`/`IKRetargeter` 프로파일을 인계하는 것이 목표다. 다른 리그의 입력 조건은 아니다.
- **`SkinTokens`**: 기존 리그가 없는 일반 캐릭터·크리처의 초벌 후보(`ue5` / `articulated`).
- **직접 리깅**: 메카 실린더/힌지(단일 `root` 본), 얼굴 18ch 표정, 특수 기믹(원본 `.blend` 인씬 ROM 검증).
- **`검수 4`**: `Auto`(극단 포즈·표정·실린더 확대 스트립, `clash_check.py` `0`, 리타겟 왕복 오차) → `Human`(관절/표정 미감).

### [카드 7] 동작 수정과 검수 5

| 발견한 문제 | 먼저 바꿀 곳 | 유지하거나 다시 대조할 기준 |
|---|---|---|
| 생성 원본부터 연출이 다름 | 문장·경로·키포즈 또는 직접 키잉 | 목표 영상의 실루엣·무게중심·리듬, 고정 시각 |
| 원본은 좋지만 손이 몸이나 장비를 관통 | 본 대응·체형·접촉 구간의 국소 IK | 원본의 팔 스윙 폭·위상·손목 궤적, 실제 스킨 교차 |
| 극단 자세에서 가슴·골반이 부풀거나 접힘 | 검수 4의 리그·웨이트, 필요하면 Stage 2 | 같은 가동 범위의 변형 전후. 관절 수치만으로 스킨을 승인하지 않는다. |
| 지지발이 미끄러지거나 루프가 튐 | 클립의 루트·발 접촉·루프 경계 | 실제 이동량을 포함한 발바닥 이동, 경계 자세와 속도 |
| 클립은 정상인데 게임 전환이 어색함 | 검색 후보·본 마스크·가중치·워프 구간 | 이중 이동, 포즈 튐, 이벤트 중복·누락, 신규 관통 0건 |
| 실플레이 비용 초과 | 검색 범위·보정 빈도·LOD | 동일 기기·캐릭터 수·경로에서 프레임당 애니메이션 시간 중앙값·p95와 최대 메모리 |

**납품**: 정적 에셋은 메시·재질·충돌·배치, 가동 에셋은 여기에 리그·승인 동작·게임 설정을 포함한다. 필요한 UAF 모듈·데이터 에셋·프리팹과 실제 사용 지점을 에셋 Handoff에 기록한다. 보드를 선택했다면 [Canvas 인계 규칙](../../../skills/total-board/SKILL.md)에 따라 연결한다.
