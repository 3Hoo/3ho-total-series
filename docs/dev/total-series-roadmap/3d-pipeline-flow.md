# `Total` 3D E2E 프로덕션 파이프라인 전체 흐름도 & 실행 카드

> 상위 문서: [handoff.md](handoff.md) · [functional-spec.md](functional-spec.md) · [implementation-spec.md](implementation-spec.md)
> 감독 UX: [total-board SKILL.md](../../../skills/total-board/SKILL.md) · [3D 라우터 SKILL.md](../../../skills/total-3d/SKILL.md)

이 문서는 사람과 에이전트가 동일한 기준으로 E2E 3D 에셋을 분할·제작·검수·조립·리깅·애니메이팅하기 위한 **정식 전체 흐름도**와 **7장 실행 카드**다.

---

## 1. 정식 E2E 3D 파이프라인 Mermaid 흐름도

```mermaid
---
config:
  layout: elk
---
flowchart TB
  시작((시작)) --> 컨셉유무{컨셉이 있는가}
  컨셉유무 -->|YES| 파츠분할["Step 0: Look-Ahead 파츠·부품 분할<br>Stage 1~4 + Rig 역산 결정 + 조립/GN·PCG 계획<br>(LP_export / HP_bake_only / GN_PCG_instance)"]
  컨셉유무 -->|NO| NoConceptGroup
  subgraph NoConceptGroup["컨셉 확정 (로컬 ComfyUI vs API 선택)"]
    direction LR
    논의["컨셉 · 스타일 · 예산 논의"] --> 컨셉생성["컨셉 / 레퍼런스 시트 생성<br>(MOSS, Krea2, SnapRef, Nano Banana 3)"]
  end
  NoConceptGroup --> 파츠분할

  파츠분할 --> 파츠단독레퍼["파츠별 단독 Detailed Single/Multiview 이미지 생성<br>(생성 입력 겸 검수1 비교 정답지)"]
  파츠단독레퍼 --> 파츠별생성

  subgraph 파츠별생성["파츠/부품별 단일 Stage 1~4 파이프라인 (프로파일 기반 · 스테이지별 독립 노드)"]
    direction LR
    subgraph 파츠프로파일["파츠 종류 및 프로파일 (Stage 2/3/Rig 프리셋)"]
      direction TB
      head["head (TotalHead · 표정/안구/구강/Scalp)"]
      body["body/arm/leg (TotalBody · 관절 거싯/54본)"]
      cloth["cloth (TotalCloth · Hem/두께 심)"]
      prop["accessory/prop (TotalProp · SOCKET_*)"]
      env["arch/env (TotalEnv · 모듈/그리드)"]
      hard["hardsurface"]
      organic["organic"]
      hybrid["hybrid/semi-organic"]
      prop --> hard
      prop --> organic
      prop --> hybrid
    end
    subgraph 1차생성["Stage 1: Highpoly / Code (Splat 제외)"]
      gen["3D Gen AI (TRELLIS.2 MV 우선, Pixal3D MV, Direct3D-V3 정제)"]
      code["by blender (치수/대칭/기계/건축/안구·속눈썹/HP_bake_only)"]
    end
    subgraph 2차생성["Stage 2: Retopology / Optimization"]
      skip["코드 직출 (게임용 쿼드+UV 완료 부품)"]
      vlm["QuadLoom + 프로파일 (head/body/cloth/hero_hard)"]
      autoremesher["AutoRemesher / SQuadGen (단순 단일 쉘)"]
      decimate["Decimate (원경 소품 / LOD1~3 / Nanite)"]
    end
    subgraph 3차생성["Stage 3: Texture (PBR vs Stylized/NPR 분기)"]
      bake["BakeForge (High->Mid/Low Normal·AO·Curvature·Position)"]
      ultratex["Realistic/PBR: UltraTex (sheet 우선) / 멀티뷰 전사"]
      stylized["Stylized/NPR: 그래디언트(AO·Curv·Z Color Ramp) + 절차적 +<br>2D 데칼(Depth/Normal 포함) 투영 베이크 +<br>멀티뷰 전사 (Nano Banana 3 / P-H3 / Krea2 / MOSS)"]
      sdf["얼굴/캐릭터 NPR 추가: FaceSDF + ILM + Custom Normal"]
      trim["건축/반복 부품: Trim / Tileable UV 매핑"]
    end
    subgraph 4차생성["Stage 4: 파츠 재질 정의"]
      mat["TotalMaterial define: 파츠 재질·마스터/인스턴스 레시피<br>Canvas 모델 + 자동 비교 시트"]
    end
    1차생성 --> 2차생성
    2차생성 --> 3차생성
    3차생성 --> 4차생성
  end

  파츠별생성 --> 검수1{"검수1 (Auto + Human 토글)<br>Auto: 기준 이미지 vs 전체/확대/회전 비교<br>Human: 최종 미감"}
  피드백반영1["피드백 반영 (Auto 자체 루프 Max 3 Pass / Human 수정)"] --> 검수1
  검수1 -->|NO| 피드백반영1
  검수1 -->|YES| 전부완성{모든 파츠·부품 완료?}
  전부완성 -->|NO| 파츠별생성
  전부완성 -->|YES| 절차적{절차적 배치/생성용인가?}

  절차적 -->|NO| assemble["소켓 조립 Assemble (0.0mm 정합 · clash_check)"]
  절차적 -->|YES| procedural["Geometry Nodes 또는 Unreal PCG 그래프 구성 (마스터 인스턴스 배치)"]
  assemble --> calibrate["TotalMaterial calibrate<br>파츠 원본 유지 · 배치별 룩 보정"]
  procedural --> calibrate
  calibrate --> 검수2{"검수2 (Auto + Human 토글)<br>Auto: 전체/접합/회전/스윕 · Human: 조화 미감"}
  피드백반영2["배치·보정 수정"] --> calibrate
  검수2 -->|NO| 피드백반영2
  검수2 -->|YES| UEImport["단일 UEImport (UE 5.9+/UE6 · 조립 레시피 기반 M_/MI_ · 맵별 색공간 · UBX_/PHYS_)"]

  UEImport --> 검수3{"검수3 (Auto + Human 토글)<br>Auto: 실척/압축/검수 2 승인본 대조 · Human: UE 라이팅 미감"}
  피드백반영3["피드백 반영"] --> 검수3
  검수3 -->|NO| 피드백반영3
  검수3 -->|YES| 애니메이션{Animation 필요 여부}

  애니메이션 -->|NO| 마무리
  애니메이션 -->|YES| 리깅
  subgraph 리깅["리깅 (UE5 54본 호환성 우선)"]
    pre["Pre-ready Bone (인간형): UE5 표준 54본 유지 +<br>SOMA-X / GEM-X 양방향 IK Rig 기본 내장"]
    skintoken["SkinTokens (일반 캐릭터/크리처 초벌 ue5/articulated)"]
    직접["직접 리깅 (메카 실린더/힌지 · 얼굴 18ch 표정 · 특수 기믹)"]
  end
  리깅 --> 검수4{"검수4 (Auto + Human 토글)<br>Auto: 인씬 ROM·clash_check·리타겟 오차 · Human: 포즈/표정 미감"}
  피드백반영4["피드백 반영"] --> 검수4
  검수4 -->|NO| 피드백반영4
  검수4 -->|YES| motionPlan["구간·레이어별 계획: 사용권·리그·타이밍 확인, 복수 선택"]
  motionPlan --> reuseMotion["기존 클립 재사용·리타겟"]
  motionPlan --> keyMotion["사람·에이전트 직접 키잉"]
  motionPlan --> genMotion["키포즈 연결: MotionBricks / 텍스트·경로: Kimodo"]
  motionPlan --> footage["보유·촬영 영상"]
  motionPlan --> vidGen["VideoGen: 목표 동작·연출 영상 제작"]
  vidGen -->|목표 또는 참고| refMotion["포즈·타이밍·궤적 분석, 추출 불필요"]
  footage -->|목표 또는 참고| refMotion
  refMotion --> keyMotion
  footage -->|실사 연기 추출| rgbmocap["RGBMoCap: 상용 경로 승인 필요"]
  motionPlan -->|특수·과격 동작 또는 크리처| creatureKeys["VLM 키잉: 실루엣·타이밍·궤적"]
  refMotion --> creatureKeys
  creatureKeys --> rigControl["Control Rig: 접지·관절 제약"]
  rigControl --> secondary["시뮬레이션: 지연·반동"]
  reuseMotion --> clipReview
  keyMotion --> clipReview
  genMotion --> clipReview
  rgbmocap --> clipReview
  secondary --> clipReview
  clipReview["클립 보정·검수: 접지·루프·이벤트·연출"] --> runtimeMix
  motionPlan --> procMotion["실시간 규칙: 기계 구속·지형·시선·반응"]
  procMotion --> runtimeMix
  runtimeMix["UE 조합: 클립 선택·레이어·루트 이동·워핑·Control Rig·물리"] --> 검수5{"검수5 (Auto + Human 토글)<br>Auto: 게임 전환·접지·관통·성능 / Human: 무게감·리듬"}
  검수5 -->|NO| 피드백반영5["실패 구간·레이어만 수정"] --> motionPlan
  검수5 -->|YES| 마무리["마무리 Finalize (UAF · M_/MI_ · DA_/Prefab · total-board 납품 연결)"]
```

---

## 2. 실행 핵심 원칙 3가지

1. **단일 파이프라인 + 프로파일 구조**: `TotalHead`·`TotalBody`·`TotalCloth`·`TotalProp`는 별개 파이프라인이 아니라 **하나의 Stage 1~4 파이프라인** 위에 꽂히는 **파츠 프로파일(`Stage 2/3/Rig` 프리셋)** 이다.
2. **Look-Ahead 파츠 분할 + 단독 기준 이미지**: Stage 1을 시작하기 전에 `Stage 3(셰이더/텍스처)`·`Stage 4(블렌드 모드)`·`Rig(표정/관절/물리)`까지 역산해 파츠·부품을 분리하고, 분리 직후 파츠마다 **단독 Detailed Single/Multiview 이미지**를 만든다(생성 입력 겸 `검수 1` 비교 정답지).
3. **`검수 1~5` 역할 분담**:
   - **`Auto Review` (에이전트 전담)**: 기준 이미지·스펙 대비 **전체 / 확대(클로즈업) / 회전(멀티앵글·스트립)** 비교를 수행해 수정 피드백을 만들고, 기술·정합 결함이 해소될 때까지 자체 루프(Max 3 Pass)를 완료한다.
   - **`Human Review` (사람 전담)**: 기술 결함이 걸러진 결과만 받아 **최종 미감(인상·실루엣 매력·톤·움직임의 멋)** 을 판단하고 승인한다.

---

## 3. 단계별 실행 카드 (카드 1 ~ 카드 7)

### [카드 1] Look-Ahead 파츠·부품 분할 체크리스트 (`Stage 1~4 + Rig` 역산)
> 아래 5개 질문 중 하나라도 `YES`면 Stage 1 전에 별도 파츠/부품으로 분리하고 단독 기준 이미지를 확보한다.

| # | 분할 질문 (역산 대상) | `YES`일 때의 처리 | 대표 예시 |
| :---: | :--- | :--- | :--- |
| **1** | **표정·관절·강체 구동·물리**가 다른가? (`Rig`) | 독립 메시 + `owner/mate` 소켓 지정 | 두상 외피 vs 안구·눈썹·속눈썹·구강·헤어 / 메카 실린더·외판 |
| **2** | **셰이더·블렌드 모드**가 다른가? (`Stage 4`) | 머티리얼 경계 분리 (`Opaque`/`Masked`/`Translucent`/`FaceSDF`) | 각막(반사), 속눈썹(알파), 피부(`FaceSDF`), 유리창 |
| **3** | **반복 배치(GN/PCG) 또는 교체** 부품인가? (`Assemble/PCG`) | 마스터 부품 1~3종만 제작 (`GN_PCG_instance` / `SOCKET_*`) | 지붕 기와·벽돌, 기둥, 창틀, 볼트·너트, 전깃줄, 방열핀 |
| **4** | **실루엣 영향 없이 표면 요철만** 주는가? (`Stage 3`) | 게임 메시에서 제외 → **`HP_bake_only`**(베이크 후 폐기) 또는 `Decal/Trim` | 작은 볼트·리벳, 기판 패턴, 얕은 방열 홈 |
| **5** | 통짜 AI 생성 시 **뭉개지거나 내부가 붙는가?** (`Stage 1`) | AI 입력 전 선분리하거나 **`by blender` 코드 모델링**으로 전환 | 가는 전깃줄, 속 빈 실루엣, 겹친 외판, 안구·치아 |

---

### [카드 2] 파츠별 `Stage 1 → 4` 라우팅 치트시트
- **Stage 1 (`Highpoly / Code`, Splat 제외)**
  - 치수·대칭·기하 규칙 부품(건축 모듈, 메카 부품, 안구·속눈썹·치아, `HP_bake_only` 플로터) → **`by blender`**
  - 유기적 조형·복잡 실루엣(두상 외피, 바디, 의상, 유기 프롭) → **`3D Gen AI`** (`TRELLIS.2 MV` 우선 / `Pixal3D MV` / `Direct3D-V3`)
  - 반유기체(갑옷·장식 무기·조각 기둥) → **`Hybrid`** (`Blender` 블록아웃 + AI 디테일 또는 역순)
- **Stage 2 (`Retopology / Optimization`)**
  - `by blender`로 게임용 쿼드+UV 직출한 부품 → **코드 직출(스킵)**
  - 변형(표정·관절·천) 또는 히어로 엣지 플로우 → **`QuadLoom` (`head` / `body` / `cloth` / `hero_hard`)**
  - 변형 없는 단일 쉘 유기체·소품 → **`AutoRemesher` / `SQuadGen`**
  - 원경 정적 소품·자연물·`LOD1~3` → **`Decimate`**
- **Stage 3 (`Texture`)**
  - **공통 기하 맵 기반**: **`BakeForge`** (High→Mid/Low `Normal`, `AO`, `Curvature`, `Position`)
  - **Realistic / PBR** *(원본 재질·사진 질감 보존)*: `BakeForge` + **`UltraTex`(`sheet` 우선)** 또는 멀티뷰 전사
  - **Stylized / Hand-painted / NPR**: `BakeForge` → **그래디언트 텍스처(AO·Curvature·Z Color Ramp) + 절차적 재질** + **`Nano Banana 3 / P-H3 / Krea2 / MOSS` 멀티뷰 전사(Z-buffer × `cos⁴` 역투영 + UV 심 인페인트) / 2D 데칼(+ Depth/Normal) 투영 베이크** *(얼굴은 `FaceSDF`+`ILM`+Custom Normal 추가)*
  - **건축·메카 대면적 반복 부품**: **`Trim / Tileable`**
- **Stage 4 (파츠별 재질 제작) + `검수 1`**
  - [TotalMaterial](../total-material/implementation-spec.md) `define`으로 파츠 재질·셰이더·맵 설정과 `M_`/`MI_` 레시피를 고정한다. Canvas에서 네이티브 3D 모델과 동일 버전의 검수 시트를 대조한다.
  - `검수 1`: `Auto`(단독 기준 이미지 vs 전체/확대/회전 비교 & 수정) → `Human`(최종 미감 승인)

---

### [카드 3] 도메인별 분해 + 라우팅 실전 예시

| 도메인 | 파츠/부품 | 역할 (분할 이유) | Stage 1 | Stage 2 | Stage 3 | Stage 4 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **얼굴** | 두상 외피 | `LP_export` (표정·`FaceSDF`) | `TRELLIS.2 MV` | `QuadLoom(head)` | `FaceSDF+ILM` + 그래디언트/멀티뷰 전사 | NPR 재질 정의 |
| **얼굴** | 안구 · 속눈썹 · 눈썹 · 구강 | `LP_export` (각막/알파/표정 분리) | `by blender` | 코드 직출 | 홍채 데칼(`NB3`/`P-H3`) / 알파 | NPR 재질 정의 |
| **메카** | 외판 · 유압 실린더 | `LP_export` (구동·실루엣) | `by blender` | 코드 직출 / `QuadLoom` | `BakeForge` + 절차적/데칼 | PBR 재질 정의 |
| **메카** | 볼트 · 기판 · 방열 홈 | `HP_bake_only` (요철 전용) | `by blender` | 불필요 | 외판 `BakeForge` 입력으로 흡수 | 외판과 합산 |
| **건축** | 기둥 · 벽 · 지붕 기와 | `GN_PCG_instance` (반복 모듈) | `by blender` | 직출 / `Decimate` | `Trim / Tileable` + 그래디언트 | PBR 재질 정의 |

---

### [카드 4] 조립 (`Assemble`) vs 절차적 (`GN / UnrealPCG`) → `검수 2`
- **일반 조립**: `owner`/`mate` 소켓(`0.0 mm`), `clash_check.py` `0`건.
- **절차적 (`GN / UnrealPCG`)**: 마스터 파츠를 Blender `Geometry Nodes` 또는 `Unreal PCG`로 배치·변주 구성 + 시드/스케일 3케이스 스윕 검증.
- **전체 룩 보정**: 두 경로 모두 `calibrate`로 파츠 검수본의 해시와 배치를 연결한다. 색과 거칠기는 배치별로 조정하고 파츠 원본은 유지한다.
- **`검수 2`**: `Auto`(전체·접합부 확대·회전/스윕 검증) → `Human`(조립 전체 조화·밀도 미감).

### [카드 5] 단일 `UEImport` → `검수 3`
- 검수 2에서 채택한 `handoff.json`과 `recipe.json`의 `M_`·`MI_` 레시피로 UE 5.9+/UE6 1회 일괄 임포트. BaseColor와 발광은 sRGB, 마스크는 `sRGB=False`·`TC_Masks`, 노멀은 DirectX `-Y`로 설정한다. 충돌체(`UBX_`/`UCX_`/`PHYS_`)와 소켓은 별도로 확인한다.
- **`검수 3`**: `Auto`(UE 실렌더 vs 검수 2 승인본 및 Stage 4 기준 대조, cm BBox, 텍스처 설정, 충돌체) → `Human`(실제 UE 라이팅 룩뎁 미감).

### [카드 6] 리깅 (`Rigging`) → `검수 4`
- **인간형 인계 목표**: UE5 표준 54본 유지 + `SOMA-X`/`GEM-X` 양방향 `IKRig`/`IKRetargeter` 프로파일. 다른 리그의 입력 조건은 아니다.
- **`SkinTokens`**: 일반 캐릭터·크리처 초벌(`ue5` / `articulated`).
- **직접 리깅**: 메카 실린더/힌지(단일 `root` 본), 얼굴 18ch 표정, 특수 기믹(원본 `.blend` 인씬 ROM 검증).
- **`검수 4`**: `Auto`(극단 포즈·표정·실린더 확대 스트립, `clash_check.py` `0`, 리타겟 왕복 오차) → `Human`(관절/표정 미감).

### [카드 7] 동작 제작 · 게임 조합 → 검수 5 → 마무리
**목표 흐름**이다. 도구가 목록에 있어도 실행·상용 승인을 뜻하지 않는다. [현재 구현 범위](../total-motion/handoff.md)를 확인한다.

1. **동작을 나눈다.** 구간·본 영역별로 고정할 포즈와 이벤트, 게임 중 달라질 목표를 정한다. 사용권·출처·리그 호환성을 확인한 뒤 아래 방법을 조합한다. 맞는 기존 클립이 있으면 재사용·리타겟하고 부족한 구간만 만든다.

| 필요한 결과 | 제작 방법 | 선택 기준 |
|---|---|---|
| 정확한 타격·연기·기계 궤적 | 사람·에이전트 직접 키잉, 규칙 기반 구동 | 키포즈·타격 시각·피벗은 고정한다. 영상은 선택 사항이다. |
| 정해진 포즈 사이 연결 | MotionBricks | 모델이 예측한 길이를 그대로 확정하지 않고 이벤트와 대조한다. |
| 설명·이동 경로에서 인간형 초안 | Kimodo | 포즈가 부족하고 스타일·동선 후보가 필요할 때 사용한다. |
| 실사 배우의 연기 추출 | 촬영 또는 보유 영상 → RGBMoCap | 촬영·출연·추출 권리와 상용 백엔드 승인 후에만 쓴다. |
| 특수·과격 동작과 크리처 | VLM 키잉 → Control Rig 절차 제어 → 보조 시뮬레이션 | 접촉 시각·루트 궤적은 키로 고정한다. [영상 추출 실증 실패](../total-motion/tasks/T12.md)로 MoCapAnything은 쓰지 않는다. |

2. **영상의 용도를 정한다.** 기존 영상을 쓰거나 VideoGen으로 제작한다. 생성에는 사용이 허용된 로컬 모델이나 사전 승인된 외부 API만 쓴다.
   - **목표·참고**: 인간형·크리처·메카 등 모두 가능하다. 사람이나 에이전트가 목표 포즈·실루엣·무게중심·리듬을 읽고 Blender/Sequencer에서 직접 키를 잡는다. 목표 영상은 같은 시점의 결과 스트립과 지정한 순간을 대조한다. 참고 영상은 채택한 연출 요소만 비교한다. 매팅·모캡·자동 추적은 필요 없다.
   - **추출 입력**: 실사 RGBMoCap은 촬영·추출 권리와 백엔드 승인을 모두 확인한다. 부적격 결과를 클립으로 넘기지 않는다. 다른 용도로 전환하려면 그 용도의 사용권을 확인한다.
3. **게임에서 조합한다.** 베이크한 클립과 실시간 규칙을 독립적으로 선택한다. 예: 이동 클립 + 상체 공격 + 반동 + 지면 IK. 클립만 또는 절차만으로 충분하면 나머지는 생략한다. Pose Search는 기존 클립 선택용이지 생성기가 아니다.
4. **검수 5**: 클립은 스트립·동작 원칙·접지·루프를 확인한다. 게임은 최종 포즈에서 관통 0건, 이동·회전, 전환·이벤트·성능을 확인한다. 사람은 타격감·무게감·리듬을 본다. [TotalMotion 수용 기준](../total-motion/functional-spec.md)에 따라 구분한다.
5. **마무리**: UAF, 재질, 데이터 에셋·프리팹을 패키징하고 [total-board](../../../skills/total-board/SKILL.md)에 납품 버전·UE 경로·실제 사용 지점·검증 근거를 연결한다.
