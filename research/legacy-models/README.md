# Legacy Part-Centric Modules (`research/legacy-models/` — Tier 3 Read-Only Archive)

> **탐색 등급: Tier 3 — 읽기 전용 아카이브.** 신규 기능 개발, 스키마 결합, 직접 `import`를 금지합니다.

본 디렉터리(`total-head`, `total-body`, `total-prop`)는 스테이지 중심(`packages/total-*`) 구조로 재편되기 전 단계에서 작성·검증된 부위별 E2E 모듈 아카이브입니다.

## 아키텍처 경계
- Tier 1 패키지([packages/total-core](../../packages/total-core/README.md), `packages/total-texture`, `packages/total-material`, 후속 `total-retopo`, `total-motion`)는 **`research/legacy-models/`를 직접 `import`하거나 `total.head.*` / `total.prop.*` / `total.body.*`의 `asset.json` · `bindings.json` 스키마·파츠명 화이트리스트를 코어에 하드코딩해서는 안 됩니다.**
- 모든 스테이지 패키지는 `asset.json`/`bindings.json`이 없는 **임의의 표준 `.glb`(무텍스처·멀티슬롯 포함)** 를 1급 입력으로 처리해야 합니다.

## 추후 스테이지 패키지로 선별 이식할 핵심 자산 (5종)
1. **`FaceSDF` + `ILM` + Custom Normal 생성기** (`total-head/total_head/texture/face_sdf.py`) → Stage 3 `packages/total-texture`
2. **파츠 격리 Cycles `BakeForge` 베이킹** (`total-prop/total_prop/baking_pbr.py`, `total-body/total_body/baking_body.py`) → Stage 3 `packages/total-texture`
3. **UE5 54본 스키닝 & 18채널 표정 리그 & 7파츠 `0.0mm` 조립** (`total-body/total_body/rig_skin.py`, `total-head/total_head/retopo_m7/rig_and_organs_m7.py`, `total-body/total_body/assemble_character.py`) → Rig/Assemble (`packages/total-motion` / `total-material`)
4. **UE 5.9 D3D12+MCP 자동 임포트·검증 스크립트** (`total-head/total_head/ue59_verify.py`, `total-body/total_body/ue59_verify_body.py`) → `UEImport` 검증
5. **라이선스 적격 검증용 `.glb` 지오메트리 픽스처** (`*/showcase/*/*.glb`) → `asset.json`/`bindings.json`과 무관한 순수 GLB 테스트 입력으로만 활용
