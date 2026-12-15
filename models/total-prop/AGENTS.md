# TotalProp Module Invariants

루트 `AGENTS.md` 전역 규칙 외에 `models/total-prop/`에서 반드시 유지해야 할 고유 불변식이다.

1. **모듈 격리**: `total_prop`은 `packages/total-core`만 소비하며 `models/total-head`나 `research/*`를 import하지 않는다.
2. **가동 파츠 분리 & 격리 베이크**: 경첩·걸쇠·손잡이·보석 인레이 등 독립 가동/재질 파츠를 단일 메시로 병합하지 않으며, High→Low Cycles PBR 베이크는 반드시 파츠별 가시성 격리(`hide_render`) 상태에서 수행해 타 파츠 간 AO 흑화와 광선 오염을 차단한다.
3. **2분기 리토포 계약**:
   - 히어로·가동·변형 소품(`moving_prop`, `organic_prop`, `item_weapon`): `quad_fraction = 1.0`, `nonmanifold = 0`, `degenerate = 0`, `P95/D <= 0.015`.
   - 정적 환경 소품·LOD(`static_prop`): 헤드리스 Blender 단계별 `Planar + Collapse Decimate`로 `LOD0`/`LOD1`, `UCX_` 볼록 충돌체, `Z = 0` 접지 피벗(`SOCKET_Ground`) 생성.
4. **리깅 및 충돌 불변식**: 모든 스켈레탈 출고물은 원점 `(0, 0, 0)` 무웨이트 단일 `root` 본과 `scale == (1, 1, 1)`을 유지한다. 경첩 소품은 걸쇠 선개방 후 뚜껑 개방 시퀀스로 `clash_check.py --step 1` 전 프레임 신규 충돌 `0`건을 통과해야 하며, 연성 체인 본은 `< 1e-3` 웨이트 클램핑과 `bone_names="articulated"` 규약을 따른다.
5. **상용 라이선스 게이트**: `UltraTex`의 `FLUX.2 Klein base 9B` 생성 분기는 `allow_flux2_klein=True` 명시 옵트인 없이 실행을 거부한다. 3D 검증·테스트·쇼케이스에는 기본 도형 변형 대역 메시를 금지하고 감사된 상용 허용(`CC0`/`MIT`/`Apache-2.0`/`BSD`) 실사 하이폴리만 사용한다.
