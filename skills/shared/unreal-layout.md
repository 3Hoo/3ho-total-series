# Unreal 프로젝트의 에셋 배치

> - **Data-Driven & Prefab Shell**: 레거시 모놀리식 `Blueprints/` 폴더를 배제하고, 모든 엔티티·에셋은 **`UPrimaryDataAsset`(`DA_`) + `FInstancedStruct`** 정의와 컴포넌트 조립 전용 **얇은 Prefab Shell(`BP_`)** 단위로 패키징한다.
> - **Declarative Routing**: 분기·상태·스폰은 BP EventGraph 대신 **`StateTree`(`ST_`)**, **`Chooser Table`(`CHT_`)**, **`Niagara Data Channels`(`NDC_`)**로 선언형 라우팅한다.

```
{cwd}: Unreal Project Root
  ├─ ART.md                           # 프로젝트 공통 아트 스타일
  ├─ .game-asset/                    # INDEX.md 및 에셋별 handoff.md·파츠 기록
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
