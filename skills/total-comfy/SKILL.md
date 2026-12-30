---
name: total-comfy
description: ComfyUI로 이미지 생성·편집(기본 P-H3), 픽셀아트, 영상, 멀티뷰 분할, 3D 생성 초벌(기본 TRELLIS.2 visualbruno SV/MV)·리토포·PBR·리깅 작업을 선택하고 run_workflow.py로 실행한다.
---

# Total Comfy (`total-comfy`)

**본제작 기본 선택** · 기존 이미지 편집은 [P-H3](workflows/image-edit-ph3.md), 3D 생성 초벌은 TRELLIS.2 visualbruno [한 장(SV)](workflows/3d-gen-trellis2-visualbruno.md) 또는 [정렬된 4뷰(MV)](workflows/3d-gen-trellis2-mv-visualbruno.md)입니다. 기존 형상은 [코드 기반 복구·전사](../total-3d/modules/highpoly.md)를 먼저 검토합니다. 사용자 지정이나 입력·사용권·실행 환경·품질상 이유가 있으면 [카탈로그](samples.md)의 대안을 선택하고 이유를 짧게 남깁니다.

작업에 맞는 워크플로를 고른 뒤 해당 `workflows/<name>.md` **단일 설명서**만 읽어 입출력 계약을 확인합니다([구형 아카이브](workflows/deprecated/README.md)는 기존 그래프 유지·마이그레이션 전용). 기존 디자인의 포즈·시점·세부를 바꿀 때는 반드시 원본 이미지를 [이미지 편집 워크플로](samples.md#이미지-편집)의 **실제 입력**으로 연결하고 입력 바인딩과 원본 대비 변경·보존 영역을 대조합니다. 원본을 말로 묘사한 텍스트 생성 프롬프트는 편집이 아닙니다.

설치·진단·단독 워크플로 실험에는 `ART.md`나 보드가 필요 없습니다. 본제작에서 호출될 때만 [공용 규칙](../total/SKILL.md#공용-규칙)과 [파츠별 제작표](../total/SKILL.md#파츠별-제작표)를 따르며, 기준 원화나 파츠 산출물을 만들 때는 전체·파츠×시점×세부(얼굴·데칼 전용 원화, 시간축 레이어 포함) 기준과 고정 조건에서 [정량 검증과 수정 루프](../total/SKILL.md#정량-검증과-수정-루프)에 따라 수치와 육안으로 대조·수정·재측정합니다. 파츠별 실제 입력 원본과 산출물을 함께 반환하며, 시트 생성이나 워크플로 성공 자체는 실제 적용 증거나 예술 합격이 아닙니다. [total-board](../total-board/SKILL.md) 연동 시에는 호출자의 에셋·보드 컨텍스트를 재사용해 검증된 산출물을 워크플로·입력 버전에 연결합니다.

## 실행

링크 설치 환경에서는 상대 링크와 스크립트를 호출자의 작업 디렉터리가 아니라 이 `SKILL.md`의 실제 경로 기준으로 해석하며, 원본 저장소 읽기 권한이 필요합니다. 워크플로 JSON과 계약 문서는 이 스킬 안에 함께 있으므로 `3HO_COMFY_WORKFLOW`는 쓰지 않습니다. 런타임·노드·모델 설치는 [설치 안내](install.md)와 [3D 확장 설치](references/uv-3d.md)(공통 연결은 [도구와 작업 환경](../README.md#도구와-작업-환경))로 분리되어 있습니다. 공용 `uv` 설치에서는 `-Only`로 필요한 노드 폴더와 모델 섹션만 골라 `-DryRun`으로 먼저 확인하고, `cu130` 환경에 `cu128` 전체 노드 번들을 동기화하지 않습니다.

- [실행 예시와 서버 계약](references/runner.md): 예시의 `$skill`은 `run_workflow.py`가 있는 폴더입니다. `run_workflow.py`에서 `--list-vars`로 입력을 확인하고 `--check-nodes`로 대상 서버의 노드 로드를 점검합니다. 이는 모델·사용권·실행 검증을 대신하지 않습니다. 외부 서버 업로드 전 전송 권한을 확인합니다.
- 로컬 이미지는 자동 업로드될 수 있지만 메시와 폴더는 직접 서버에 준비합니다. 대기열을 포함한 기본 제한은 600초입니다. P-H3·Qwen 편집은 Easy-Use가 실제 로드된 서버를 사용합니다.

## 3D와 권리

[3D 형상 경로](samples.md#3d-형상-경로)에서 입력을 고르고 선택한 그래프의 경로·정렬·해상도 계약을 따릅니다.

상용 작업에서 비상용 `MoGe2`는 금지하며, visualbruno `Pixal3D` 로더에 수동 FOV를 넣어도 `MoGe2`가 우회되지 않으므로 수평 화각을 아는 내장 `Pixal3D`만 씁니다. `Hi3D`(별도 승인 연구 비교용)와 `MoCapAnything V2`(연구 전용)는 본제작에 쓰지 않습니다. `SQuadGen`은 UV를 만들지 않으며, `UltraTex`는 호환 UV 메시만 받고 실행 전 선택 분기의 상용 권리를 확인합니다. 가중치·ABI·권리·정렬을 별도 점검하고 다른 구현으로 무음 전환하지 않습니다.

호출 파이프라인의 검수 범위 안에서는 별도 승인 단계를 덧붙이지 않고 로컬 작업을 진행하되, 모호한 필수 입력이나 고비용 미결 선택만 질문합니다(설명서가 없어도 그래프 계약이 명확하면 실행 가능하나 모호한 의미 추측 금지). 카탈로그 갱신 시 `describe_workflow.py`, `test_run_workflow.py`, `test_describe_workflow.py`로 점검하고, 사이드카 계약은 생성 스텁이 아니라 [작성 가이드](references/workflow-spec-template.md)에 따라 수기로 유지합니다.
