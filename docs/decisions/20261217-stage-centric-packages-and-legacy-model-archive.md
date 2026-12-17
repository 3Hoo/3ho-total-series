# 스테이지 중심 `packages/` 구조 전환 및 부위별 레거시 모듈 `research/legacy-models/` 격리

- **Status**: accepted
- **Context**: `models/total-head`, `models/total-body`, `models/total-prop`이 Tier 1 최상단에 남아 있어, 새로 투입된 에이전트들이 스테이지 공용 패키지(`packages/total-texture`, `packages/total-material`)를 범용 Stage 3/4 도구가 아니라 기존 `total-head`/`prop`/`body` 쇼케이스의 `asset.json`·`bindings.json` 전용 후처리기(화이트리스트, 단일 프리미티브·기존 `baseColorTexture` 필수)로 오인·결합하는 문제가 발생했다. 반면 `FaceSDF`, `BakeForge` Cycles 베이킹, UE5 54본/18ch 표정, UE 5.9 검증 스크립트, 라이선스 적격 `.glb` 픽스처는 즉시 삭제하기보다 선별 이식 가치가 남아 있다.
  - *기각한 대안 1*: `models/total-*`를 즉시 완전 삭제(`git rm`) — 아직 `packages/`로 이식하지 않은 검증 자산(`face_sdf.py`, `baking_pbr.py`, `rig_skin.py`, `ue59_verify*.py`, CC0/적격 `.glb`)을 함께 상실할 위험이 있다.
  - *기각한 대안 2*: `models/total-*`를 Tier 1에 둔 채 문서 주의문구만 추가 — `AGENTS.md`·`README` 구조상 에이전트 컨텍스트에 부위별 스키마가 계속 주축으로 노출되어 재발한다.
- **Decision**:
  1. **리포 주축을 스테이지 중심 `packages/`로 단일화**: Tier 1 실행 코드는 `packages/total-core`, `packages/total-texture`, `packages/total-material`(내장 `total_preview`), 후속 `packages/total-retopo`, `packages/total-motion` 등 **공정·스테이지 단위 범용 패키지**로만 구성한다.
  2. **레거시 부위 모듈 Tier 3 격리**: `models/total-{head,body,prop}`을 `research/legacy-models/{total-head,total-body,total-prop}`(Tier 3 읽기 전용 아카이브)로 이동하고, `packages/`에서 직접 `import`하거나 `asset.json`/`bindings.json` 스키마·파츠명 화이트리스트를 코어에 결합하는 행위를 금지한다(`AGENTS.md` 불변식 5).
  3. **범용 GLB 1급 입력 계약**: Stage 2/3/4 패키지는 `asset.json`/`bindings.json`이나 GLB 내장 텍스처가 없는 **임의의 표준 `.glb`(무텍스처·멀티슬롯 포함)** 를 1급 기본 입력으로 수용하며, 레거시 쇼케이스 `.glb`는 필요 시 순수 지오메트리 테스트 픽스처로만 참조한다.
- **Consequences**:
  - **쉬워진 점**: 모든 에이전트·CLI·Unreal Canvas 노드가 캐릭터(헤드/바디/의상)·메카·건축·소품을 가리지 않는 단일 Stage 1~4 파이프라인으로 수렴한다.
  - **감수한 트레이드오프 및 후속 작업**: 이미 작성된 `packages/total-texture`와 `packages/total-material`의 로더·스키마·테스트에서 `research/legacy-models` 번들 강결합(`_SCHEMAS`, `_HEAD_PARTS`, `asset.json` 필수 요구)을 걷어내고 임의 무텍스처·멀티슬롯 GLB를 기본 입력으로 승격하는 리팩터링(`T11`/`T14` 보강)이 필요하다.
