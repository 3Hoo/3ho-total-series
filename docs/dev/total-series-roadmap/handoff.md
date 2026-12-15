# 3ho-total-series — Total 시리즈 전체 마일스톤 & Handoff

> 상태: in-progress | 최종 갱신: 2026-12-15
> 기획: [functional-spec.md](functional-spec.md) · 구현: [implementation-spec.md](implementation-spec.md) · 전역 ADR: [docs/decisions/INDEX.md](../../decisions/INDEX.md) · 시각 청사진: [docs/learn/index.html](../../learn/index.html)
> 최우선 모듈 Handoff: [TotalHead 상세 Handoff (`M0–M7`, `251/251` 테스트)](../../../models/total-head/docs/dev/e2e-training/handoff.md)

## 목표
외부 유료 API 없이 로컬 워크스테이션(Unreal Engine 5.7+/5.8→UE6 1차 기준)에서 상용 게임(ZZZ급) 납품 기준의 3D 에셋(두상·소품·신체·의상·헤어·배경), 가동 리그·모션, 그리고 픽셀/2D·HD-2D 아트까지 일관된 규약으로 완결 생산하는 `Total` 시리즈(`total-3d` · `total-pixel` · `total-vfx` × `TotalHead`~`TotalMotion`)를 완성한다. `TotalHead`를 최우선 기준선 및 마감 축으로 유지하면서 공용 코어(`total-core`)와 전 도메인 솔버로 단계 확장한다.

## Total 시리즈 전체 마일스톤 & 진행 지도
✅ 완료 · 🔄 진행 중 · 🚧 막힘 · ⏳ 대기 · ⛔ 제외 · 💭 후속 마일스톤

### 1. 최우선 기준선 & 마감 (`TotalHead` 우선 축)
- ✅ **TotalHead M0–M7 무마스터 올쿼드 E2E** (커밋 `df133de`, `251/251` 테스트, [showcase](../../../models/total-head/showcase/README.md)) — `P-H3` 2-Pass → `TRELLIS.2 MV` → `WindingRule` → `Direct3D-V3 1.1` → 절차적 띠 + `port-quadloom` + 자동 LSCM UV + `FaceSDF` + 10채널 리그 (표준 2눈 & 3눈+엘프귀 62포즈 0충돌)
- ⏳ **T5 TotalHead 원클릭 CLI 통합 및 Unreal 5.7+ 라이브 마감** — 원화 1장 → Stage 0–3 단일 CLI 다중 홀드아웃 검증 + Unreal 실에디터 `bindings.json`(`MSM_Unlit` · `FaceSDF_Map` · `Curve Atlas Shadow`) 실측으로 `engine_status="verified"` 달성

### 2. High / Mid-Poly 지오메트리 & UV / Texture / Material (`total-3d` · Unreal 우선 기준)
- ✅ **T1 `packages/total-core` 공용 기하·소켓 코어 승격** (미커밋 · [tasks/T1.md](tasks/T1.md), 통합 `pytest` `262/262` 무회귀 통과) — `port-quadloom`, 프로세스 격리 `blender_voxel` 기본 외피 정리(`MeshLib` 상용 옵트인 게이트), 크리즈 베벨, 소켓 칼라, 쿼드/삼각형 공용 LSCM UV 승격 완료
- ✅ **T2 `models/total-prop` 하드서피스·유기체·가동 소품 E2E** (미커밋 · [tasks/T2.md](tasks/T2.md), [showcase](../../../models/total-prop/showcase/README.md)) — CC0 3종(`jrpg_chest` `4323Q` `P95/D=0.00667`, `barramundi` `1473Q` `P95/D=0.00279`, `rock_07` `1798T/LOD1 600T` `P95/D=0.00175`) 파츠 격리 Cycles PBR + glTF `occlusionTexture` + `.blend`/`.glb` `clash_check.py` 0건 검증 완료
- ⏳ **T3 `models/total-body` 16정점 목 소켓 결합 올쿼드 바디** ← 다음 후보 ([implementation-spec.md](implementation-spec.md)) — `TotalHead` `neck` 16정점 무변형 결합 + 관절 단면 링·거싯 + UE5 스킨 가중치
- ⏳ **T4 `models/total-cloth` 의상·장구류 (`soft_garment` / `rigid_armor_acc`)** — 열린 재단선(Hem) 띠 + 양면 두께 분리 심 + 바디 스킨 전달
- ⏳ **T6 3D 구조선·패치·소켓 예측 신경망 학습** — `M6+M7` 검증 통과 Teacher 데이터 증류(`~0.2s` 추론으로 VLM 커브 판독 대체)
- 💭 **T7 `TotalHair` & `TotalEnv` 확장** — `HairDeck` 헤어 카드 정규화·`scalp` 결합 + 배경 모듈러·Trim/Tileable·식생·PCG·LOD

### 3. Rig / Animation (`TotalMotion`)
- 💭 **T8 `TotalMotion` 통합 파이프라인** — 오토리깅(`SkinTokens` `use_skeleton=false`, 인간형 `ue5` vs 비인간형/연성 소품 `articulated`) · 비인간형 영상 구동(3D 3/4 Rest 렌더 → `video-gen-minimaxh3` I2V → `BiRefNet` → MIT `MoCapAnything V2` `front="0,0,1"`) · 인간형 텍스트/경로 제어(`NVIDIA Kimodo` `Kimodo-SOMA-RP-v1.1` + UE Sequencer) · 실사 마커리스 모캡(`toyxyz RGBMoCap` — `FlowHMR`/`ExMR`/`GVHMR`/`PromptHMR`/`MAMMA` + 상용 허용 `GEM-X`/`SOMA-X` 라이선스 게이트) · **VLM 모션 비평·조정 루프**(`review_sheet.py --strip` + `animation-12-law` → 헤드리스 Blender `Foot-lock`/스무딩/루프 Slerp/`clash_check.py` 0건 → UE `Modular Control Rig` `RigVM`/`UAF`)

### 4. Pixel / 2D Art (`total-pixel` & 2.5D 레이어)
- 💭 **T9 `total-pixel` & `See-Through` 통합 파이프라인** — 원화/1× 픽셀 초안(`MOSS` `pixel-art-moss`·`SnapRef`, `Krea2` 라이선스 게이트 확인) · 2D/2.5D 가림 레이어 분해(`See-Through` 23+ 파츠 분리·뒷면 인페인팅·z-order `.psd` → Live2D/Spine 및 `Aseprite` C1 원료) · `Aseprite`(`aseprite-mcp`) × `Pixel Composer`(`pixel-composer-mcp`) `FrameSet` 교환(`Node_3D_Camera` C3로 `total-3d` 소품 픽셀화 연계, `Node_9Slice` `mode="repeat"`, `bake_hd2d_bundle` UE DirectX `-Y` HD-2D 출고, `--resample nearest` 검수)
- 💭 **T10 `skills/total-pipeline/` 2계층 명명 일원화 & Unreal 5.8→UE6 전신 통합 쇼케이스**

### 4대 핵심 기술 축 요약 (상세 계약은 [functional-spec.md](functional-spec.md) 참조)
| 기술 축 | 핵심 도구 / 모델 | 현재 기준선 및 다음 게이트 |
|---|---|---|
| **High / Mid-Poly** | `SAM 3 + P-H3` · `TRELLIS.2/Pixal3D MV` · `blender_voxel` · `Direct3D-V3 1.1` · 절차적 쿼드 띠 · Safe Rust `port-quadloom` · `Planar+Collapse Decimate` | `TotalHead` + `T1 total-core` + `T2 TotalProp` 완료 → `T3 TotalBody` / `T5 TotalHead CLI` |
| **UV / Texture / Material** | Blender 5.2 LSCM + `STRtree` 패킹 · 파츠 격리 Cycles PBR + glTF `occlusionTexture` · `LODTailor-Bake-Forger` · `UltraTex` · NPR `FaceSDF`/`ILM` · **Unreal 5.7+/5.8→UE6** | `TotalHead` NPR + `TotalProp` PBR(`review_sheet.py --profile pbr-prop` PASS) 완료 → `T5` UE 실임포트 |
| **Rig / Animation** | `SkinTokens` · `video-gen-minimaxh3` I2V · `MoCapAnything V2` · `NVIDIA Kimodo` · `toyxyz RGBMoCap` · VLM 스트립 비평/조정 · UE `RigVM`/`UAF` | `TotalHead` 10채널 + `TotalProp` 강체 피벗/연성 체인 `clash_check.py` 0건 완료 → `T8` 전 모션 루트 통합 |
| **Pixel / 2D Art** | `MOSS` (`pxl8x`·`SnapRef`) · `Krea2` · `See-Through` · `Aseprite` (`aseprite-mcp`) · `Pixel Composer` (`pixel-composer-mcp`) · `FrameSet` HD-2D | `pixel-art-pipeline` 3도구 계약 구축 완료 → `T9` `See-Through`·`total-3d` C3 연계 및 라이선스 실사 |

## 다음 행동
1. 사용자 확인 후 현재 미커밋 상태인 `T1` (`packages/total-core`) + `T2` (`models/total-prop`) + 전체 마일스톤 문서 변경분을 커밋한다.
2. 다음 세션에서는 우선순위에 따라 **`T5` (`TotalHead` 단일 CLI 통합 & Unreal 5.7+ 라이브 검증)** 또는 **`T3` (`models/total-body` 16정점 목 소켓 결합 올쿼드 바디)** 에 착수한다.

## 사용자 결정 대기
- **커밋 여부 확인**: `T1` + `T2` 구현·검증·`interrogate` 수정 및 문서 동기화 완료(미커밋 상태) — 사용자 승인 후 커밋·푸시 진행.
- 후속 상용화 단계 체크포인트(`OQ-01`~`OQ-03` 상세는 [functional-spec.md](functional-spec.md)): ① `UltraTex` `FLUX.2 Klein base 9B` 상용 허가 vs Cycles/`BakeForger`+Bake-only 기본값, ② `RGBMoCap` 상용 백엔드(`GEM-X`/`SOMA-X` vs `Kimodo`), ③ `See-Through` 가중치 라이선스 실사 결과.
