---
name: blender-ucupaint-texturing
description: Blender 확장 Ucupaint의 런타임 API를 동적으로 조회해 레이어·마스크·베이크 기반 PBR 텍스처링을 수행하고, 에이전트 초안과 사람의 편집·피드백을 반복 결합한다.
---

# Ucupaint 텍스처링 (`blender-ucupaint-texturing`)

Blender 확장 Ucupaint를 이용해 레이어 기반 PBR 텍스처링을 수행하며, 에이전트 초안 작성 → 사람의 패널 편집·마스크 페인팅·피드백 → 사람 수정분 보존 반복 → 최종 베이크·검증 루프로 운영합니다. 설치·API 조회·단독 기능 점검만 할 때는 `ART.md`나 보드 등 제작 계약을 요구하지 않습니다. 본제작에서 호출될 때는 [공용 규칙](../total/SKILL.md#공용-규칙), [정량 검증과 수정 루프](../total/SKILL.md#정량-검증과-수정-루프), [Artist Controls](../total/SKILL.md#artist-controls) 및 표면·베이킹 레시피([surface-pbr.md](../../recipes/3d/surface-pbr.md), [baking-pbr.md](../../recipes/3d/baking-pbr.md))에 따라 기준 원화와 고정 조건에서 수치와 육안으로 대조·수정·재측정합니다. 런타임 연결은 [도구와 작업 환경](../README.md#도구와-작업-환경)을 따릅니다.

이 스킬은 Ucupaint 스택 조작만 맡으며 나머지 공정은 `$env:AGENT_SKILLS_DIR/blender-skills`(`$AGENT_SKILLS_DIR/blender-skills`)와 결합합니다:
- `blender-core`: `bpy` 실행(라이브 MCP / 헤드리스 `scripts/run_in_blender.py`), `scripts/_bpyx.py`, `run(**kw) -> dict` 및 CLI `@@JSON@@` 출력 계약, 컨텍스트·열거형·원본 보호 규칙(가장 먼저 확인).
- `blender-asset-qa`: 베이크 전 메시 검사(`qa_check.py`). 단, `review_shots.py`는 Workbench 렌더라 절차적 레이어가 보이지 않고 MCP 창 스크린샷은 검게 나올 수 있으므로 시각 검수는 반드시 이 스킬의 `scripts/yp_review.py`(EEVEE)로 렌더링합니다.
- `blender-retopology-uv`(비중첩 UV·패딩), `blender-texture-baking`(별도 하이폴리→로우폴리 노말·AO, 또는 Ucupaint 베이크 타입 `OTHER_OBJECT_NORMAL`), `blender-pbr-materials`(PBR 값 범위·색공간·ORM·엔진 노말 규약), `blender-export-pipelines`(엔진 내보내기).

## 실행 전 확인

[실행 명령과 API](references/operations.md)에서 필요한 항목만 봅니다. 매 세션 `yp_describe.py`로 버전과 `api_diff`를 확인하고 차이를 검토한 뒤에만 스냅샷을 갱신합니다. 설치본의 인자·열거형과 활성 오브젝트·머티리얼·레이어를 확인한 후 구조 변경은 `yp_call.py`로 수행합니다. 베이크 시 오브젝트 컨텍스트를 고정하지 말고 해상도는 `width`와 `height`로 지정합니다.

## 협업 루프와 기존 작업 재사용

라이브 세션은 사용자의 작업물이므로 파괴적 단계 전에 반드시 사본을 저장합니다.
1. **초안(`Draft`)**: 의도가 드러나는 레이어명(`Base_PaintedMetal`, `EdgeWear`, `Grime_AO` 등)으로 스택을 구성하고 `--out //texturing/iter_NN.json`으로 비기본값 덤프를 저장한 뒤 `scripts/yp_review.py` 렌더와 레이어별 1줄 요약을 보고합니다.
2. **반복(`Next iteration`)**: 사람의 패널 편집·마스크 페인팅·피드백 뒤에는 수정에 앞서 현재 스택을 덤프해 직전 `iter_NN.json`과 비교합니다. 에이전트 없이 변경되거나 추가된 레이어·마스크는 **사람 소유(human-owned)**로 보호해 명시적 요청 없이는 수정·삭제하지 않고 피드백만 반영해 다음 `iter_NN.json`을 기록합니다.
3. **기존 작업 재사용**: Ucupaint는 스마트 머티리얼을 내장하지 않으므로(`lib*.blend`는 내부 노드 그룹 전용) 기존 `.blend` 머티리얼이나 PBR 이미지 세트를 쓸 때는 사용자에게 시작 소스를 먼저 확인하며 요청 없이 라이브러리를 만들지 않습니다. 절차적 레이어·마스크는 그대로 옮기되, 원본 메시에서 구운 메시 맵 마스크(AO, Curvature, Dust 등)는 대상 메시에서 제자리 재베이크하고 결과를 검증합니다.
4. **최종 마감(`Final`)**: 베이크 타깃 생성과 이미지 저장(`.blend` 저장 시 자동 패킹) 후 `blender-pbr-materials` 규약(sRGB BaseColor, Non-Color 데이터, 값 범위, ORM, `YBakeTarget` 노말 그린 채널 방향)과 기준 원화 대조를 통과한 뒤 내보냅니다.
