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
  - 로컬 AI 추론(SkinTokens 등)을 통한 input mesh에 기본적인 rigging 적용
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
|unreal-canvas|- **Unreal Canvas (단독 `.exe` + MCP, 선택 시각화 보드)**: 다중 후보 비교나 파츠별 버전 보드가 필요할 때 [total-board](total-board/SKILL.md)와 공용 템플릿([total-board/canvas/](total-board/canvas/))으로 보조 활용한다.|
|unreal|- [unreal-mcp](https://dev.epicgames.com/documentation/unreal-engine/unreal-mcp-in-unreal-editor)<br>- [unreal-skills](https://github.com/EpicGames/unreal-engine-skills-for-claude-code-plugin) (`$env:AGENT_SKILLS_DIR/unreal-skills/unreal-mcp/SKILL.md`)|

# 공용 규칙
## 0. 세션 연속성(`ART.md`) 및 공용 진입점 (`Concept`)
- **세션 시작 / 이어가기 (`ART.md`)**:
  - 프로젝트 아트 스타일 통일과 이전 작업 맥락은 이 `total` 리포가 아니라 **각 게임 프로젝트 리포 루트의 `ART.md`**에서 관리한다(`DESIGN.md`와 같은 경량 마크다운).
  - 새 세션·컨텍스트로 작업을 시작하거나 이어갈 때 `{project_root}/ART.md`를 먼저 읽어 스타일 규약, 기존 에셋 결정, 현재 단계/최신 산출물, 다음 작업을 확인한다.
  - `ART.md`가 없으면 유저와 짧게 방향을 확인한 뒤 [ART_TEMPLATE.md](ART_TEMPLATE.md)를 바탕으로 초안을 제안한다. 작업이 진전되거나 중요한 결정·방향 전환이 생기면 `ART.md`의 에셋 작업 이력을 간결히 갱신한다(상세 메모가 커지면 프로젝트 내 `art/assets/<asset>.md` 등으로 자유롭게 분리).
- **공용 진입점 (`Concept` — 컨셉 논의 → 실게임 기준 컨셉 아트 완성)**:
  - 모든 에셋(`total-3d`, `total-pixel`)의 공통 출발점은 **컨셉 논의를 거쳐 실제 게임에서의 모습(카메라 거리·시점·배경·스케일/PPU·스타일)을 기준으로 한 컨셉 아트를 완성하는 것**이다.
  - 이미 확정된 컨셉 아트가 있거나 외부 하이폴리·게임 GLB·`.aseprite` 같은 중간 산출물이 있다면 앞 단계를 건너뛰고 해당 단계로 바로 진입한다.
  - **파츠/레이어 분할은 공용 진입점에 포함하지 않는다.** 3D(소켓·슬롯·변형 쉘)와 Pixel/HD-2D(레이어·`FrameSet`·9-slice)는 분할 방식이 다르므로 진입점 이후 각 메인 스킬의 첫 단계에서 수행한다.

## 1. 유연한 작업 및 시각 점검 원칙 (강제 체커 지양)
- **강제 상태 머신·의무 체커 지양**: `asset_graph.json` 같은 강제 상태 머신이나 형식만 채우는 체커 스크립트 게이트로 작업을 막지 않는다. 산출물 파일과 `ART.md`의 짧은 메모를 사실 기준으로 삼는다.
- **실행 자율성**:
  - 러프 아이디어라면 초기에 방향을 확인하고, 컨셉이 확정된 작업이나 자율 완주 요청은 최종 산출물과 자체 확인까지 한 호흡으로 진행한다.
  - 캐릭터·배경·대형 메카처럼 비용이 큰 작업은 실루엣/그레이박스/룩뎁 같은 자연스러운 분기점에서 유저와 확인하는 것을 권장한다. 체크포인트 사이는 불필요하게 멈추지 않는다.
- **권장 시각 점검 위계 (`L1 → L2 → L3 → L4`)**:
  - 결과물을 볼 때는 **`L1` 실루엣·비례·스케일 → `L2` 명도·재질/배경 가독성 → `L3` 모션·타이밍·물리 개연성 → `L4` 기술 위생·예산·엔진 규약** 순으로 점검한다. 큰 실루엣/가독성 문제가 보이면 미세 수치 튜닝보다 먼저 해결한다.
  - **선택 보조 도구**: [shared/review_sheet.py](shared/review_sheet.py)(복합 진단 시트·스트립·맵 Sanity), [total-3d/scripts/clash_check.py](total-3d/scripts/clash_check.py)(관통 검사), [total-board](total-board/SKILL.md)(Unreal Canvas 후보 보드)는 **필요할 때 꺼내 쓰는 도구**다. 모든 작업에 "최소 결함 N건 기재"나 "특정 스크립트 미실행 시 차단" 같은 의례를 강제하지 않는다.
  - **반복 정체 방지**: 같은 결함이 두 번 손봐도 나아지지 않으면 파라미터 미세조정을 멈추고 상위 레이어(셰이더 → 텍스처/베이크 → 메시/구조 → 도구 교체)로 옮겨 해결한다.
  - 알고 있는 결함을 숨기거나 미완성 상태를 완료로 보고하지 않는다. 직접 확인하지 못한 부분(예: 엔진 실플레이 미실행)은 그대로 밝힌다.

## 2. 플러그형 모듈·레시피 관리 및 양방향 싱크 규칙
- **기능 모듈 경계**: 각 단계의 `packages/*`, `total-comfy/workflows/*`, `modules/*.md`, `references/*.md`, 외부 스킬은 **언제든 갈아끼우고 패치·업데이트·삭제할 수 있는 독립 기능 모듈**이다. 메인 `SKILL.md`에 특정 모델명·구현 세부·CLI 옵션을 깊게 하드코딩하지 않고, 단계별 **레시피/패키지 목록표**에서 참조한다.
- **파이프라인 Mermaid ↔ `SKILL.md` 양방향 싱크**:
  - 각 메인 스킬(`total-3d`, `total-pixel`)은 **`README.md`에 파이프라인 Mermaid 정본(SSOT)**과 단계별 모듈 목록을 두고, **`SKILL.md`는 그 Mermaid의 단계 ID와 흐름을 그대로 따라 진행한다.**
  - 단계 추가·변경·삭제 또는 레시피/패키지 교체 시에는 **`README.md`(Mermaid + 목록표)와 `SKILL.md`(실행 흐름 + 목록표)를 항상 함께 갱신**한다.

## 3. 폴더 구조 (UE 5.8 → UE6 Migration-Ready 표준)
> - **Data-Driven & Prefab Shell**: 레거시 모놀리식 `Blueprints/` 폴더를 배제하고, 모든 엔티티·에셋은 **`UPrimaryDataAsset`(`DA_`) + `FInstancedStruct`** 정의와 컴포넌트 조립 전용 **얇은 Prefab Shell(`BP_`)** 단위로 패키징한다.
> - **Declarative Routing**: 분기·상태·스폰은 BP EventGraph 대신 **`StateTree`(`ST_`)**, **`Chooser Table`(`CHT_`)**, **`Niagara Data Channels`(`NDC_`)**로 선언형 라우팅한다.

```
{cwd}: Unreal Project Root
  ├─ ART.md                           # 프로젝트 아트 스타일 & 에셋 작업 이력 (ART_TEMPLATE.md 기준)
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

## 4. 재사용 규칙
- 재사용할 대상은 크게 두 가지 루트 
  - marketplace 
    - Poly Haven (무료 CC0, 에이전트 직접 다운로드 가능): Blender MCP의 Poly Haven 도구 또는 공개 API를 통해 HDRI, PBR 텍스처(콘크리트, 나무, 석재 등), 기초 3D 모델(식생, 가구 등)을 직접 검색·임포트하되, 반드시 현재 프로젝트의 아트 스타일과 레퍼런스에 맞게 머티리얼·스케일을 재조정(Adapt)한다.
    - Epic Games Fab / 외부 스토어 (계정·라이선스 게이트): 고품질 베이스 메시, 키트배시, 환경 팩이 제작 비용을 크게 줄여줄 경우 웹 검색으로 적합한 후보(링크, 무료/유료 가격 라이선스 조건, 직접 제작 시 대안)를 찾아 유저에게 제안. 로그인·약관 동의·프로젝트 추가(Add to Project)는 유저에게 요청.
  - `$env:ASSET_PATH`/프로젝트 내에 이미 추가되어 있는 `raw-asset`/`engine-asset`들  
- 단, 정말로 해당 asset들을 재활용하여 원하는 이펙트를 필요한 퀄리티/모습으로 충분히 만들 수 있을 경우에만 재사용하는 것을 기본 기조로.  
- 재사용 애셋 정보(경로, 미리보기, 타입, 목적, 사용 예시/설명 등) 정보는 각 pipeline skill의 `{pipeline-skill-file-cwd}/samples/INDEX.md`에서 관리.
- 현 리포에서 함께 관리할 재사용 애셋은 각 pipeline skill의 `{pipeline-skill-file-cwd}/samples/` 폴더 하위에서 관리.
