# 용어/설정
|name/path/value|default|desc|
|---|---|---|
|`raw-asset`|-|애셋 제작에 필요한 texture, mesh, flipbook과 같은 저수준 애셋을 의미|
|`engine-asset`|-|unreal engine에서 머터리얼, niagara emitter/system, light 등 엔진에 사용할 실제 애셋 또는 그 조립에 사용할 것들을 의미|
|`$env:ASSET_PATH`|~/.game-assets|`raw-asset`을 모아 관리하는 경로를 의미|

# 툴
## 툴별 공통 역할
아래는 선택지이지 우선순위나 필수 절차가 아니다. 원하는 모습과 수정 비용에 맞춰 고르고, 실제 사용 가능한 툴·워크플로만 사용한다.
- **comfyui**
  - 로컬 AI를 사용하여 image generation/edit하여 필요한 texture 또는 다각도 컨셉/디라이팅(delighted) 시트를 생성/편집
  - 1 image 또는 4-view(front/back/right/left) images로 단순 모델링/절차적 모델링으로 만들기 힘든 3d mesh를 highpoly 생성 (retopology/uv 등 후처리 필요)
  - 로컬 AI 추론(SkinToken, UniRig etc)을 통한 input mesh에 기본적인 rigging 적용
  - 로컬 AI 추론(MocabAnything)을 통한 input video의 움직임을 rigged mesh에 기본적인 animation 적용
  - 위의 각 예시와 관련 있는 workflow가 있을 때에만 사용 가능함을 주의할 것
- **api**
  - api를 사용하여 필요한 `raw-asset`을 생성/편집 (유료 API는 유저 정책 확인 후 사용)
  - codex/gemini/agy를 통한 이미지 작업이나 tripo/meshy/rodin을 통한 3d 작업을 진행
- **blender**
  - 직접 모델링(하드서피스/스컬프팅) 또는 Geometry Nodes를 통한 절차적 모델링으로 필요한 mesh 생성
  - highpoly를 retopology 및 비중첩 UV 생성
  - 노멀, AO, Curvature, ORM 등 기하학 마스크 및 PBR 텍스처를 Cycles render engine으로 bake (`Non-Color` 색공간 보호 필수)
  - 필요한 경우 mesh에 대한 rigging(강체/유기체) & animation 및 가동 범위(ROM)/간섭 검증
- **unreal**
  - `raw-asset`을 임포트하고 `engine-asset`(`Substrate` 머티리얼, `Niagara`, `Control Rig`, `UAF`, `UPrimaryDataAsset` 등)을 만들어 최종 에셋·이펙트를 조립 및 룩뎁 검증하는 곳

## 툴 종류 및 권장 세팅사항
> 다음 세팅은 스킬 작성자의 세팅을 옮긴 것
> 확인 후 없다면, 설치를 가이드만 하자

|tool|settings|
|---|---|
|comfyui|- [total-comfy](total-comfy/SKILL.md) (본 리포 내장 ComfyUI 워크플로 카탈로그 및 `run_workflow.py`)|
|blender|- [blender-mcp](https://www.blender.org/lab/mcp-server/)<br>- [blender-skills](https://github.com/EL4CTEO/blender-skills) (`$env:AGENT_SKILLS_DIR/blender-skills/<skill>/SKILL.md` — Windows 심볼릭 링크이므로 `-Recurse` 검색 금지, 직접 경로 읽기)|
|unreal-canvas|- **Unreal Canvas (단독 `.exe` + MCP)**: UE 에디터 없이 단독 실행하는 전 매체 메인 워크플로 보드. [total-board](total-board/SKILL.md)와 공용 내장 Script 템플릿([total-board/canvas/](total-board/canvas/))으로 자료·제작 계보·이중 토글 검수·게임 적용을 관리하고, 3D 파츠별 단계는 [3D 스테이지 규약](total-3d/modules/unreal-canvas-stages.md)을 따른다.|
|unreal|- [unreal-mcp](https://dev.epicgames.com/documentation/unreal-engine/unreal-mcp-in-unreal-editor)<br>- [unreal-skills](https://github.com/EpicGames/unreal-engine-skills-for-claude-code-plugin) (`$env:AGENT_SKILLS_DIR/unreal-skills/unreal-mcp/SKILL.md`)|

# 공용 규칙
## 0. 실행 자율성(완주 vs HITL) 및 자체 시각 비평 루프
- **도메인별 실행 경계 (각 트랙/파이프라인의 정책을 우선 적용)**:
  - **자율 완주 트랙** (`prop-item`, `total-vfx`, 또는 유저가 명시적으로 자율 완주를 지시한 경우): 러프 아이디어일 때 초기 컨셉 1회만 확인하고, 컨셉이 확정되었다면 **최종 산출물과 자체 검증까지 중간 승인 없이 한 호흡으로 완주**한다.
  - **HITL / 이중 토글 게이트 트랙** (`environment`, `character-realistic`, `character-anime`, `mecha-vehicle`): Unreal Canvas 또는 CLI 게이트(`검수1~5`)에서 `auto_review` / `human_review` 토글(동시 ON 가능)에 따라 핵심 체크포인트에서만 시각 증거와 함께 확인받고, **체크포인트 사이의 제작·검증 단계는 중단 없이 완주**한다.
- 스스로 알고 있는 결함을 남긴 채 "아직 완성본은 아닙니다" 형태로 중간 보고하며 종료하지 않는다.
- 몇 초~수십 초 만에 끝나는 로컬 빌드·QA·익스포트 스크립트는 일반 `powershell`로 동기 실행하고, `background_start`는 장시간·동시 비동기 작업에만 사용한다.
- **공용 시각 비평 루프 (모든 파이프라인 공통 — 도메인별 시트·Sanity 프로파일은 각 트랙/`SKILL.md` 정의를 따름)**:
  1. **Pre-VLM 자동 Sanity 먼저 실행**: 시각 판독 전 `shared/review_sheet.py`로 도메인 프로파일별 맵 Sanity(`--check-pbr-maps --profile pbr-prop|env-trim|char-realistic|char-anime`) 또는 과노출 백화(`--check-vfx-clip`)를 먼저 통과시킨다.
  2. **시각 위계 우선 (`L1 → L2 → L3 → L4`)**: `L1` 실루엣·비례·스케일 → `L2` Grayscale 명도·재질/배경 가독성 → `L3` 모션·타이밍·물리 개연성 → `L4` 기술 위생·예산·엔진 규약. **상위 Tier(`L1~L3`)에 Blocker가 남아 있는 동안 하위 `L4` 미세 수치 튜닝을 금지한다.**
  3. **확증 편향 차단**: `shared/review_sheet.py`로 복합 진단 시트 1장(RGB + Grayscale 명도 + 4×4 비례 그리드 또는 타임라인 스트립, 가로 `≤ 1024px`)을 만들어 **출력 픽셀 사실만 근거**로 판독한다(코드·노드 의도 인용 금지). **Pass 1에서는 "결함 없음" 종료를 금지**하고 `L1~L3`에서 최소 3건을 아래 형식으로 적는다:
     `[L1~L4] [위치/프레임] Observed: <픽셀 사실> | Target: <목표 사실> | Root Fix: <원인 수정>`
     *(서브에이전트 호출이 가능한 환경의 히어로·복합 에셋에서는 제작 히스토리 없이 목표 + 진단 시트 1장만 넘기는 Fresh-Eyes Critic을 Pass 1 직후 1회 선택 활용할 수 있다.)*
  4. **루프 상한 & 트랩 방지**:
     - **최대 3 Pass**: Pass 1(베이스라인 + ≥3결함) → Pass 2(결함 **일괄 배치 수정** + 재검증) → Pass 3(**Blocker 잔존 시에만** 허용; Pass 4 금지, 미해결 Blocker와 구조적 한계를 명시하고 종료).
     - **배치 수정**: 단일 파라미터 테스트를 위한 반복 렌더 금지(패스당 1회 일괄 수정 + 1장 시트).
     - **2% / 2px 무시선**: 게임 카메라 기준 `< 2px` 또는 BBox `< 2%` 미만 편차는 자동 무시.
     - **2-Strike 레이어 승격**: 같은 결함이 2회 연속 개선되지 않으면 파라미터 미세조정을 중단하고 상위 레이어(셰이더→텍스처/베이크→메시/이미터 구조→툴 전환)로 승격한다.

## 1. 폴더 구조 (UE 5.8 → UE6 Migration-Ready 표준)
> - **Data-Driven & Prefab Shell**: 레거시 모놀리식 `Blueprints/` 폴더를 배제하고, 모든 엔티티·에셋은 **`UPrimaryDataAsset`(`DA_`) + `FInstancedStruct`** 정의와 컴포넌트 조립 전용 **얇은 Prefab Shell(`BP_`)** 단위로 패키징한다.
> - **Declarative Routing**: 분기·상태·스폰은 BP EventGraph 대신 **`StateTree`(`ST_`)**, **`Chooser Table`(`CHT_`)**, **`Niagara Data Channels`(`NDC_`)**로 선언형 라우팅한다.

```
{cwd}: Unreal Project Root
  ├─ Source/{ProjectName}/            # C++ 모듈형 컴포넌트 (UActorComponent), Subsystem, Native GameplayTag
  └─ Content/
     └─ {ProjectName}/                # 프로젝트 전용 최상위 폴더 (/Game/{ProjectName})
        ├─ Core/                      # 시스템 코어 (로직 스크립트 BP 금지)
        │  ├─ Data/                   # 전역 PrimaryDataAsset (DA_), Chooser Table (CHT_)
        │  ├─ StateTrees/             # 게임플레이/AI 상태 제어 (ST_)
        │  ├─ Input/                  # Enhanced Input (IA_, IMC_)
        │  └─ Prefabs/                # 공용 얇은 엔티티 쉘 블루프린트 (BP_ — 컴포넌트/DA 슬롯 조립 전용)
        ├─ Maps/                      # World Partition + OFPA 활성화 레벨 및 쇼케이스 맵 (L_)
        ├─ Cinematics/                # 연출 및 렌더 검증용 레벨 시퀀스 (LS_)
        ├─ Shared/                    # 프로젝트 전역 공용 렌더링 리소스
        │  ├─ Materials/              # Substrate 모듈형 마스터 머티리얼 (M_, MM_), 함수 (MF_), MPC (MPC_)
        │  └─ Textures/               # 전역 유틸리티/노이즈/LUT 텍스처 (T_)
        ├─ Characters/                # 캐릭터 에셋 (자체 완결형 모듈 패키지)
        │  ├─ Common/                 # 공용 스켈레톤 (SKEL_), UAF 모듈 (UAF_), 공용 노티파이 (AN_, ANS_)
        │  └─ {CharacterName}/        # 개별 캐릭터 단위 폴더 (DA_{CharacterName}, Prefab BP_{CharacterName} 루트 배치)
        │     ├─ Data/                # 캐릭터 전용 DataAsset (DA_), 모션/히트 선택용 Chooser (CHT_), StateTree (ST_)
        │     ├─ Meshes/              # 스켈레탈 메시 (SK_), 피직스 에셋 (PHYS_), 부착 파츠 (SM_)
        │     ├─ Rigs/                # 절차적 Control Rig (CR_), IK Rig/Retargeter (IK_, RTG_)
        │     ├─ Animations/          # UAF 그래프/모듈 (UAF_), Pose Search (PSS_, PSD_), 시퀀스/몽타주 (AS_, AM_)
        │     ├─ Materials/           # Substrate 머티리얼 인스턴스 (MI_)
        │     └─ Textures/            # 캐릭터 베이크 텍스처 (T_ — BaseColor, Normal, OMR, Curvature 등)
        ├─ Environments/              # 배경 및 월드 에셋
        │  ├─ PCG/                    # DataAsset 기반 절차적 환경 배치 그래프 (PCG_, DA_PCG_)
        │  ├─ Architecture/           # 건축 모듈 (파츠별 DA_, SM_, MI_, T_)
        │  ├─ Props/                  # 소품/기믹 에셋 ({PropName}/ 하위에 DA_, Prefab BP_, CR_, SM_/SK_, MI_, T_)
        │  └─ Foliage/                # 식생 및 자연물 (SM_, FT_, MI_, T_)
        └─ VFX/                       # 이펙트 에셋
           ├─ Shared/                 # 다수 VFX가 공유하는 raw-asset 및 배칭/라우팅 에셋
           │  ├─ Data/                # GameplayTag 기반 VFX 라우팅 Chooser (CHT_VFX_), Niagara Data Channel (NDC_)
           │  ├─ Materials/           # VFX 공용 Substrate 마스터 머티리얼 (MM_) 및 함수 (MF_)
           │  ├─ Meshes/              # 공용 캐리어 메시 (SM_)
           │  ├─ Textures/            # 공용 마스크/노이즈 (T_), 플립북/SubUV (T_, FB_), 1D LUT
           │  └─ Niagara/             # 공용 나이아가라 모듈/다이내믹 입력 (NM_, NDI_)
           └─ {EffectName}/           # 개별 VFX 패키지 (루트에 스펙 정의용 DA_{EffectName} 배치)
              ├─ Niagara/             # 나이아가라 시스템 (NS_), Stateless/일반 이미터 (NE_), 전용 NDC (NDC_)
              ├─ Materials/           # 이펙트 전용 머티리얼 인스턴스 (MI_ — Custom Primitive Data/Dynamic Input 연동)
              ├─ Meshes/              # 이펙트 전용 메시 (SM_), 지오메트리 캐시/VAT (GC_)
              ├─ Textures/            # 이펙트 전용 텍스처, 플립북, 플루이드/시뮬레이션 베이크 텍스처 (T_)
              ├─ Chaos/               # 카오스 파괴 지오메트리 컬렉션 (GC_) 및 Niagara Sim Cache
              └─ Sequences/           # 개별 이펙트 타이밍/연출 검증용 시퀀스 (LS_)
```

## 2. 재사용 규칙
- 재사용할 대상은 크게 두 가지 루트 
  - marketplace 
    - Poly Haven (무료 CC0, 에이전트 직접 다운로드 가능): Blender MCP의 Poly Haven 도구 또는 공개 API를 통해 HDRI, PBR 텍스처(콘크리트, 나무, 석재 등), 기초 3D 모델(식생, 가구 등)을 직접 검색·임포트하되, 반드시 현재 프로젝트의 아트 스타일과 레퍼런스에 맞게 머티리얼·스케일을 재조정(Adapt)한다.
    - Epic Games Fab / 외부 스토어 (계정·라이선스 게이트): 고품질 베이스 메시, 키트배시, 환경 팩이 제작 비용을 크게 줄여줄 경우 웹 검색으로 적합한 후보(링크, 무료/유료 가격 라이선스 조건, 직접 제작 시 대안)를 찾아 유저에게 제안. 로그인·약관 동의·프로젝트 추가(Add to Project)는 유저에게 요청.
  - `$env:ASSET_PATH`/프로젝트 내에 이미 추가되어 있는 `raw-asset`/`engine-asset`들  
- 단, 정말로 해당 asset들을 재활용하여 원하는 이펙트를 필요한 퀄리티/모습으로 충분히 만들 수 있을 경우에만 재사용하는 것을 기본 기조로.  
- 재사용 애셋 정보(경로, 미리보기, 타입, 목적, 사용 예시/설명 등) 정보는 각 pipeline skill의 `{pipeline-skill-file-cwd}/samples/INDEX.md`에서 관리.
- 현 리포에서 함께 관리할 재사용 애셋은 각 pipeline skill의 `{pipeline-skill-file-cwd}/samples/` 폴더 하위에서 관리.