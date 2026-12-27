---
name: total-vfx
description: 유저의 요청으로부터 게임용 UnrealEngine VFX를 제작하는 파이프라인.
---

# 공통

링크 설치 시 이 문서의 실제 경로(`Path(...).resolve(strict=True)`)를 먼저 구해 그 위치에서 상대 링크를 연다. 원본 읽기가 차단되면 필요한 권한을 요청한다.
[COMMON.md](../COMMON.md)

시작 전 프로젝트 루트의 `ART.md`([ART_TEMPLATE.md](../ART_TEMPLATE.md))를 확인해 아트 방향·팔레트·명도 위계를 맞춘다. 다중 후보나 영상 비교 보드가 필요하면 [total-board](../total-board/SKILL.md)(선택)를 활용할 수 있다.

# 툴
공통 용어/설정, 기본 툴 역할(`comfyui`, `api`, `blender`, `unreal`), 폴더 구조, 재사용 규칙, 개선 루프는 **[COMMON.md](../COMMON.md)**를 따르며, 언리얼 구현 세부 레시피는 **[references/INDEX.md](references/INDEX.md)**를 참고한다.

## VFX 특화 툴 활용 예시
아래는 선택지이지 우선순위나 필수 절차가 아니다. 원하는 모습과 수정 비용에 맞춰 고르고, 실제 사용 가능한 툴·워크플로만 사용한다.
- **blender**
  - Geometry Nodes로 curve의 진행도와 단면 좌표를 UV에 기록 > curve를 mesh로 변환 > 휘어진 경로를 따라 texture가 흐르거나 선이 그려지는 trail/beam용 캐리어 mesh 생성
  - 반복 배치한 Voronoi 패턴의 중앙 영역을 texture로 bake > 깊이별 slice를 atlas로 구성 > 여러 겹의 mesh와 조합하여 부피감 있는 구름/안개 표현
  - 노멀, AO, bevel 등이 포함된 기하학적/유기적인 복잡한 형태의 mesh 구성 후 (필요시 procedural material nodes와 조합 후) cycles render engine으로 bake하여 플립북/마스크 texture 생성
  - 일렁이는 파도/물 효과 등의 움직임이 있는 mesh (vertex) animating
    - (1) `Alembic Cache`로 출력 > unreal에서 `Geometry Cache` 형식으로 import
    - (2) `VAT(Vertex Animation Texture)`로 vertex 움직임 데이터를 texture로 baking하여 import
- **unreal**
  - 서로 다른 속도로 이동하는 noise로 UV를 왜곡 > 흐름과 일렁임을 분리하여 유기적으로 움직이는 표면 표현
  - curve mesh의 진행 방향 mask와 `World Position Offset`으로 굵기를 제어 > 경로를 따라 나타나고 끝이 가늘어지며 사라지는 선/궤적 표현
  - 원형 mesh의 반복 위상과 등장/소멸 mask를 조합 > 팽창과 소멸이 이어지는 동심원 파동 표현
  - `Niagara Fluids`의 액체를 force로 밀어내고 경계에 splash/foam 파티클 생성 > 물이 갈라지거나 주변 바닥이 드러나는 역장 표현
  - 필요한 `raw-asset`을 이곳에서 만들 수도 있다
    - chaos 파괴 시뮬레이션 > 파괴 데이터를 Niagara System에 연동 후 `Niagara Sim Cache`으로 frame별 파티클 위치/회전 값을 정적 파일로 bake
    - `3D Niagara Fluids`로 유체 시뮬레이션 > Baker 기능으로 프레임 수, texture 해상도를 지정 후 bake > 다각도 `2D Flipbook Texture` 또는 `Pseudo-Volume Texture`로 추출 > plane 등 가벼운 static mesh에 material로 적용

# 공용 규칙
## 1. 연출과 게임 연동
**쇼케이스, 비디오 렌더링 등 외관/타이밍 테스트를 위한 경우**  
- level sequencer 추가 > niagara system을 track에 등록 > sequencer에서 niagara, lighting, post process의 params들을 제어하여 연출

**실제 게임 플레이 로직과 연동이 필요한 경우**
- 유저의 input과 관계없이 애니메이션과 연동되는 경우: `Anim Notify (PlayNiagaraEffect)` 활용
- 유저의 게임플레이에 동적으로 발동/반응하는 경우: UE5.8 -> UE6 마이그레이션을 대비하여 Blueprint main대신, projectile이나 skill 발동용 액터를 C++로 뼈대를 잡음 > `UNiagaraComponent`를 코드 내에서 생성하고 제어하도록 로직 작성 > `DataAsset`을 통한 VFX의 종류, 크기, 타이밍 등을 지정하여 플레이 시점에 로드되도록

# 절차
> 아래의 절차는 어디까지나 예시로서의 순서로서, 언제든지 필요한 절차를 다시 유연하게 진행할 수 있다.  

## 분석: vfx interview and reverse engineering
**1. 인터뷰 및 컨셉 확정**
input으로 유저는 만들고자 하는 VFX의 사용처, 주요 효과 및 연출, 메인캐릭터 대비 스케일, 전체 타임라인, 변주 요소, 레퍼런스 이미지/스타일을 제공한다.  
유저의 의도와 레퍼런스를 기준으로 꼭 필요한 빈칸만 확인한다. 방향이 모호하면 대조되는 연출안을 짧게 제안할 수 있지만, 여러 시안이나 고정 승인 단계를 의무화하지 않는다.

```example
# 개요
불 투사체 발사 및 이에 닿으면 폭발하는 VFX를 만들거야. 전체 시간은 5초.  
# 타임라인
- ~ 0.45s: 첫 번째 불꽃 투사체 발사
- ~ 0.80s: 메인 캐릭터가 살짝 기를 모으면서 메인 캐릭터 하단에 붉은색 기운 파도가 응축
- ~ 1.30s: 4개의 불꽃 투사체가 연속 발사 완료됨
- ~ 2.30s: 상대 캐릭터 주위로 주황/놓랑/붉은 계통 색이 뭉쳐지기 시작
- ~ 2.40s: 폭발 시작
- ~ 3.80s: 거대한 검붉은 with 검은 연기의 폭발 완료 및 파편 발생 
- ~ 4.05s: 연기가 겆히면서 바닥에 원형으로 검게 그슬린 데칼이 보임. 중간중간 용암과 불꽃도 살짝 보임.
- ~ 5.00s: 모든 요소가 dissolve되면서 사라짐.
# 주요 연출
## 불 투사체
- 각 투사체는 arc line을 따라 움직임
- 투사체 head는 진행방향 뒤쪽으로 일렁이는 불꽃 덩어리, 지나간 경로를 따라 매연과 같은 연기가 피어오름 
## 대형 폭발
- 버섯 구름 모양
- 폭발시 주변 지형의 파편이 흩날림 및 폭발 지점과의 거리에 반비례하는 카메라 흔들림 효과 
## 캐릭터 애니메이션
- 첫 투사체 발사에는 딜레이 없음
- 그 다음 4개의 투사체 발사체 전에 바닥에서부터 붉은색 파동/불꽃 기운을 모으는 동작 후 연속 4번 휘두른다
- 투사체 전체 발사 후에는 자유 이동 가능 
# 스케일
- 투사체는 메인 캐릭터 머리의 2배 크기
- 폭발의 경우 높이는 4배, 중간 기둥 넓이는 약 2배, 버섯구름 머리쪽은 4배 이상
# 변주
- 회색/검정색의 짙은 연기나 매연 등은 색을 유지하지만 불꽃의 색은 바꿀 수 있도록 
# 레퍼런스
[Image1], [Image2], [ConceptSheet], ...
```

**2. 초기 조립과 디렉팅**
[재사용 규칙](../COMMON.md#4-재사용-규칙)에 따라 필요한 애셋을 찾고, 고비용 베이킹이나 개별 부품 완성에 앞서 핵심 실루엣·타이밍·스케일이 보이는 초기 인엔진 시안을 보여준다.
프리뷰·레벨 배치·Sequencer 중 목적에 맞는 방법을 고른다. 별도 무채색 블록아웃이나 특정 툴을 강제하지 않으며, 모습을 판단하는 데 필요한 애셋 제작은 조립과 함께 진행한다.

**3. engine-asset 탐색 및 제작**
일종의 초기 계획으로서 이번 VFX 개발에 필요한 MasterMaterial(`MM_*`), Niagara System(`NS_*`), Animation(`ABP_*`, `Anim_*`, `GC_*`) 등을 개발한다.
지속적인 유저 피드백을 통해 완전한 조립 부품 및 독립적인 애셋 자산으로서 완성하는 것이 목표다.
부품 제작과 전체 VFX 조립은 필요에 따라 오가며, 조립 결과에서 확인한 개선점을 부품에 반영한다. 부족한 `raw-asset`도 [툴](#툴)로 제작·편집한다.
매연은 유지하고 불꽃만 바꾸는 등 독립적으로 변주할 요소는 마스크·레이어·파라미터 등을 분리한다.

**4. 시각 점검, 피드백과 마무리**
유저에게 최종 보고하기 전에 **[COMMON.md §1](../COMMON.md#1-유연한-작업-및-시각-점검-원칙-강제-체커-지양)**의 시각 점검 위계(`L1→L4`, 2-Strike 레이어 승격)를 아래 **VFX Domain Critique Card** 기준으로 참고해 점검한다. 동적 이펙트는 정지 이미지 1장만이 아니라 시간 변화(스트립·GIF·인엔진 재생)까지 함께 본다.

| 항목 | VFX 파이프라인 구체 기준 |
| :--- | :--- |
| **① 증거 시트 (1장/패스, `≤ 1024px`)** | `shared/review_sheet.py --strip`으로 **타임라인 5~8프레임 스트립**(`t=0.xx s` 표기) + 피크 프레임 **이중 배경 대조**(`[어두운 프리뷰 \| 밝고 복잡한 게임 바닥 + 캐릭터 더미]`, `--grayscale` 명도 포함) 생성 |
| **② Pre-VLM 자동 Sanity** | `shared/review_sheet.py --check-vfx-clip <peak.png> --clip-threshold 0.25`: 피크 프레임 백화(`RGB ≥ 250`) 비율 `> 25%` 시 과노출/Bloom 경고 자동 플래그 |
| **③ `L1` 실루엣·스케일 (Blocker)** | 캐릭터 더미 대비 스케일, 코어 vs 외곽 실루엣, 전경/바닥 공간 분리 |
| **④ `L2` 명도·배경 가독성 (Blocker)** | Grayscale 명도 위계(`Core > Primary > Rim > Backing`), 밝은 게임 바닥 위 가독성, 자동노출·톤매핑·Bloom 백화 금지, 변주 레이어(예: 연기 vs 불꽃) 마스크 분리 |
| **⑤ `L3` 모션·타임라인 (Blocker)** | 목표 타임라인 비트(`예비 → 피크 → 지속 → 소멸`) 적중, 속도감·호(Arc), 뚝 끊김 없는 Dissolve/잔향 |
| **⑥ `L4` 기술 위생·연동** | 머티리얼 컴파일·오버드로우·파티클 예산, `AutoRelease` 풀링, 바운즈 컬링, 게임 로직(`AnimNotify`/`DA_`/`NDC_`) 연동 |
| **⑦ P2 무시선** | `< 50ms` 타이밍 미세조정, 예산 내 파티클 수 미세 튜닝 → 자동 `IGNORE` |

- “더 무겁게”, “색이 탁하다” 같은 피드백은 원인을 살펴 형태·커브·색·레이어 등의 구체적 변경으로 연결한다. 특정 기법이나 수치를 정답으로 고정하지 않는다.
- 쇼케이스가 목적이면 Sequencer로 연출을 마무리하고, 실제 게임 적용 요청 시 [연출과 게임 연동](#1-연출과-게임-연동)에 따라 로직·애니메이션과 연결한 뒤 실제 게임 카메라에서 다시 확인한다.