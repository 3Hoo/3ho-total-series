# 3ho-total-series 시리즈 공통 기능 명세

## 1. 목적 및 모듈 경계
외부 유료 3D API 없이 단일 16GB VRAM급 로컬 GPU 워크스테이션(Blender 5.2+)에서 ZZZ급 상용 게임에 즉시 투입 가능한 모듈러 3D 에셋 번들(`.blend`, `.glb`, PBR/NPR 텍스처, 가동 리그, `bindings.json`, 검증 리포트)을 생산한다.

| 모듈 | 경로 | 담당 범위 및 결합 소켓 | 현재 상태 |
|---|---|---|---|
| **`total-core`** | `packages/total-core/` | 정준 좌표(`+Z` 위, `-Y` 정면, `+X` 좌측, `[-1,1]³`), `owner/mate` 소켓 스키마(`neck` 16정점, `scalp`, `wrist`, `ankle`, `SOCKET_*`), `port-quadloom` 브리지 및 절차적 링/베벨/자동 UV 공용화 | 스캐폴드 구축 (`T1`에서 승격) |
| **`TotalHead`** | `models/total-head/` | 가변 N-안구 무마스터 올쿼드 외피(`Skin`) + 분리 안구/속눈썹/구강 + 자동 LSCM 코너 UV + `FaceSDF_Map`/알베도 + 10채널 측지선 표정 리그 (`neck` 16정점·`scalp` 노출) | **로컬 E2E 검증 완료 (`M0–M7`)** ([상세 명세](../../../models/total-head/docs/dev/e2e-training/functional-spec.md)) |
| **`TotalProp`** | `models/total-prop/` *(예정)* | 독립 무기·아이템·가동/배경 소품 (`SOCKET_*` 그립/바닥 피벗, 하드서피스 2열 베벨 올쿼드 또는 배경 `Decimate`, `BakeForger`+`UltraTex` PBR, 연성 체인 본/강체 피벗) | 착수 준비 완료 (`T2`) |
| **`TotalBody`** | `models/total-body/` *(예정)* | `neck` 16정점 무변형 결합 + 어깨/팔꿈치/무릎/골반/손가락 관절 단면 링·거싯 올쿼드 바디 및 관절 스킨 웨이트 | 착수 준비 완료 (`T3`) |
| **`TotalCloth`** | `models/total-cloth/` *(예정)* | 변형 의상(`soft_garment`) 및 착용형 강체 장구(`rigid_armor_acc`) — 열린 재단선(Hem) 띠 + 양면 두께 심 + 올쿼드 채움 | 착수 준비 완료 (`T4`) |

## 2. 시리즈 공통 수용 기준 (Series-Wide Acceptance Criteria)
- **SC-01 (무마스터 & 위상 무결성)**: 히어로·가동 모듈은 사전 제작 마스터 연결망 재사용 없이 `quad_fraction = 1.0`, `nonmanifold = 0`, `degenerate = 0`, 얇은 양면 구조(귓바퀴·옷단·칼날) 자기교차 `0`건을 충족해야 한다(정적 배경 프롭·LOD 트랙만 명시적 삼각형 `Decimate` 허용).
- **SC-02 (소켓 하드 잠금)**: 모듈 간 접합 포트(예: `TotalHead` ↔ `TotalBody` `16`정점 목 소켓)는 리토폴로지 및 전 가동 포즈에서 위치 드리프트 `< 0.1 mm`(목표 `0.0 mm`)를 보장해야 한다.
- **SC-03 (가동 무충돌 & 라운드트립)**: `.blend` 재열기 및 빈 씬 `.glb` 재임포트 후 필수 가동 포즈 전 구간에서 비허용 파츠 간/자기 교차 `0`건을 통과해야 하며, Unreal 라이브 에디터 실측 전에는 `engine_status="pending"`을 명시적으로 유지한다.
- **SC-04 (라이선스 & 품질 하한)**: 기본 도형 변형 대역 메시 검증을 금지하며, 모든 런타임·가중치·학습 데이터는 `MIT / Apache-2.0 / BSD / 프로세스 격리 GPL-3.0` 상용 허용 조건을 충족해야 한다.
