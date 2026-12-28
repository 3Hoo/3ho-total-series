---
name: total-3d
description: 짧은 의뢰·컨셉 아트·기존 3D 자료로 게임 에셋을 제작·수정한다. 파츠별 작화·절차·생성 선택부터 조립, 정량·육안 검수, 인계까지 연결한다.
---

# Total 3D (`total-3d`)

**`ART`** — 프로젝트 루트 `ART.md`에서 기존 결정·보호 영역·게임 시점과 예산을 확인한다. 없으면 [초안](../ART_TEMPLATE.md)을 제안한다. [공용 제작 원칙](../COMMON.md)을 적용한다.

**`Concept` — 조형 전**

1. 전체 최종 룩과 정렬된 정면·측면 [기준 원화](../../recipes/3d/reference-pack.md)를 확보한다. 캐릭터·생물은 중립 A/T 자세가 기본이다. 기존 대상은 원본 이미지를 직접 편집하고, 추정한 면을 표시한다.
2. 독립적으로 바뀌는 파츠를 나누고 노출 방향별 세부 원화를 맞춘다. 앞머리를 걷은 눈매, 뒷머리 끝선, 장비 결합부와 문양까지 확인한다. [제작표](../COMMON.md#파츠별-제작표)에 각 원화와 작화·절차·혼합 역할, 비교할 영역과 허용값을 적는다. 부족한 원화는 그 부위 제작 전에 보완한다.
3. 가장 어려운 부위부터 실제 작화나 제약을 적용한다. 입력을 바꿨다가 복원해 의도한 부위만 달라지는지 확인한 뒤 확장한다.

**제작 중** — 원화와 같은 투영·크기에서 무채색 형상, 알파 외곽, 최종 재질을 나눠 [전체와 국소 오차](../shared/reference-diff.md)를 잰다. 사선·후면과 게임 크기도 눈으로 본다. 가장 약한 부분을 고치고 보호 영역까지 다시 잰다. **편집본과 GLB가 같아도 원화와 닮았다는 뜻은 아니다.**

## 요소별 레시피

| 조건 | 문서 |
|---|---|
| 정적·가동 저폴리 픽셀·그라디언트 손맵 | [볼륨·작화·필터·GLB 검증](../../recipes/3d/lowpoly-handpainted.md) |
| 눈매·표정·헤어 결·문양·알파 끝선 작화와 복원 | [작화 원본에서 적용 화면까지](../../recipes/artwork-transfer.md) |
| 반실사·실사 PBR 반사선·재료 구분·마모 | [반사·재질·마모](../../recipes/3d/surface-pbr.md) |
| 늘어지는 천·주름·해진 가장자리 마스크 | [천의 접힘·직조·마스크](../../recipes/3d/fabric.md) |
| 감긴 손잡이·밧줄 꼬임과 반복 디테일 | [감기·매듭](../../recipes/3d/rope.md) |
| 감면 전후 고비용 메시·자기교차 진단 | [정적 메시 진단](../../packages/total-retopo/README.md#static-mesh-audit) |
| 대상별 분리·함정 (소품 / 배경 / 실사 캐릭터 / 아니메 / 메카) | [prop-item](tracks/prop-item.md) · [environment](tracks/environment.md) · [character-realistic](tracks/character-realistic.md) · [character-anime](tracks/character-anime.md) · [mecha-vehicle](tracks/mecha-vehicle.md) |

## 요청 범위에 맞는 단계만 실행

### `ArtistControls` · 미감 조절
[조절과 복원](../COMMON.md#artist-controls)은 첫 시안부터 가능하게 한다. 단순 배율이 아닌 턱선·눈매·앞머리 끝선·코등이 깊이 등 세부 조절 변수와 고정 소켓·가동 경계를 나누고, 고비용 미결 선택 직전에만 대표 시안을 비교한다.

### `Split` · Step 0 · 파츠 분할
정준 좌표(`+Z` 상단, `-Y` 정면, `+X` 해부학적 좌측, `Z=0` 접지, 실척 `m`)와 트라이·슬롯·텍셀 예산을 잡는다. 안구·속눈썹·구강·헤어·의상·무기를 한 덩어리로 합치지 않는다. 독립 변형·강체 피벗·물리는 별도 메시, 규격 결합은 `owner/mate` 소켓(`neck` 짝수 `N >= 8` 기본 `16v`, `SOCKET_*`), 셰이더는 슬롯, 반복 부품은 인스턴스, 미세 요철은 맵·`HP_bake_only`로 나눈 뒤 [재사용](../COMMON.md#재사용-규칙)·직접/절차·생성을 배정한다.

### `S1` · Stage 1 · 형상
치수·결합·반복은 재사용과 [직접 조형 위생](../../recipes/3d/direct-modeling-hygiene.md)을 우선하고, 자유곡면 생성·정제는 [ComfyUI](../total-comfy/SKILL.md)·[형상 경로](../total-comfy/samples.md#3d-형상-경로)에서 사용권·정리 비용을 비교한다. 무채색 윤곽 오차를 정점으로 고치고(알파 은폐 금지) 실척·피벗을 맞춘 `.blend`/`.glb`를 남긴다.

### `S2` · Stage 2 · 위상 · UV
슬롯·소켓·UV가 검증된 직접 만든 메시는 리토포를 생략한다. 그 외엔 [리토폴로지](../../recipes/3d/retopology.md)·[total-retopo](../../packages/total-retopo/README.md)로 위상을 만들고 심 언랩·LSCM·`xatlas`로 UV를 펴 소켓을 보존한다.

### `S3` · Stage 3 · 텍스처 · 표면
대표 부위 시험 후 확장하며 기존 맵·무텍스처는 건너뛴다. 손맵·작화 전사, [PBR 베이킹](../../recipes/3d/baking-pbr.md)(`Non-Color`), [NPR 셰이딩](../../recipes/3d/shading-npr-anime.md), [total-texture](../../packages/total-texture/README.md), [페인팅](../blender-ucupaint-texturing/SKILL.md)을 조합하며 임의 도형 대체를 금한다.

### `S4` · Stage 4 · 재질 · 프리뷰
작업 도구 또는 [total-material](../../packages/total-material/README.md) 프리뷰로 형상→알파→색·재질을 분리 측정하고, 국소 오차와 [피드백 주석](../COMMON.md#사람의-피드백)으로 원인 단계를 고친다.

### `Assemble` · Stage 5 · 조립 · 배치
실척·축·피벗·`owner/mate`를 맞춰 조립·인스턴싱하고 배치 톤을 보정하며 [간섭 검사](../../recipes/3d/kinematic-clearance.md)로 정지·극단·복귀 교차를 해소한다.

### `Rig` · Stage 7 · 리깅 (가동 시)
적격 리그 재사용을 우선하고, 없으면 [리깅과 UAF](../../recipes/3d/rigging-and-uaf.md)로 강체·표정·보조 본을 구성해 극단 포즈 변형과 간섭을 고친다.

### `Motion` · Stage 8 · 모션 · 조합 (가동 시)
미결 리듬은 대표 구간 정속으로 보되 접지·한계 위반은 먼저 고친다. 클립 재사용, [12원칙](../animation-12-law/SKILL.md), 약관·해시 검증 로컬 추론과 [total-motion](../../packages/total-motion/README.md)을 조합하고 UE 요청 시 `UAF`·`Chooser`·IK/물리로 최종 적용한다.

### `Engine` · Stage 6 · 엔진 임포트 (요청 시)
UE는 요청 시에만 [언리얼 룩뎁·익스포트](../../recipes/3d/unreal-lookdev-and-export.md)로 반영한다(데이터 맵 `sRGB=False`, DX `-Y` 노멀, `UBX_`/`UCX_`/`PHYS_`). 정적은 확인 후 `Done`으로 가고, 가동은 리깅 전 **엔진 선행 프리뷰**와 `Rig`·`Motion` 뒤 **리깅 후 최종 적용**을 구별한다.

### `Done` · 납품 & `ART.md` 갱신
`.blend` 원본, [빈 씬 재임포트 GLB](modules/verification-gate.md#5-2단-익스포트-라운드트립-검증-export-round-trip)(손맵은 [total-lowpoly](../../packages/total-lowpoly/README.md) 대조), 요청 시 엔진 파일을 구분해 넘긴다. 최종본을 원화 조건(시간축·접지 포함)으로 재측정하고 GLB 대체 표현 차이, 복원 검증, 사용권·출처·자동 해시·설정·미검증 범위를 `ART.md`에 적는다.

[전체 흐름과 중간 진입](README.md) · [기존 베이스](samples/INDEX.md) · [선택 보드](../total-board/SKILL.md) · [도구 연결](../README.md#도구와-작업-환경). 연결된 스킬에서는 실제 파일 경로를 기준으로 상대 링크를 연다. 설치·조사에는 제작 기준을 요구하지 않는다.
