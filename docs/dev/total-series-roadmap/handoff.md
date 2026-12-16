# 3ho-total-series — Total 시리즈 전체 마일스톤 & Handoff

> 상태: in-progress | 최종 갱신: 2026-12-16
> 기획: [functional-spec.md](functional-spec.md) · 구현: [implementation-spec.md](implementation-spec.md) · 전역 ADR: [docs/decisions/INDEX.md](../../decisions/INDEX.md) · 시각 청사진: [docs/learn/index.html](../../learn/index.html)
> 프로덕션 스킬 허브: [skills/README.md](../../../skills/README.md) (`total-3d` · `total-pixel` · `total-vfx` · `total-comfy`)

## 목표
`3ho-total-series` 단일 허브에서 상용 게임(ZZZ급 아니메 NPR 및 스타일라이즈드 PBR, Unreal Engine 5.9→UE6 1차 기준) 납품 기준의 3D 에셋·경량 머티리얼 프리뷰·리깅·모션·픽셀/2D·VFX까지 엔드투엔드로 생산한다. 독립 실행 **Unreal Canvas (MCP)** 의 내장 Script 노드로 스테이지별 진행·이중 토글 검수(`검수1~5`)를 시각 감독하고, 로컬 ComfyUI/Total 솔버와 클라우드 API를 유연하게 선택하며, 코드와 문서 어디에도 개인 경로를 남기지 않는다.

## Total 시리즈 전체 마일스톤 & 진행 지도
✅ 완료 · 🔄 진행 중 · 🚧 막힘 · ⏳ 대기 · ⛔ 제외 · 💭 후속 후보

### 1. 기반 코어 · 검증 완료 3D 모듈 · 단일 허브 통합
- ✅ **T1 `packages/total-core`** (커밋 `d2229fd`, [tasks/T1.md](tasks/T1.md)) — 정준 좌표, `port-quadloom`, `blender_voxel` 외피 정리, 크리즈·거싯·디스크 캡, `K ∈ {3, 4}` 공용 LSCM UV
- ✅ **T2 `models/total-prop`** (커밋 `d2229fd`, [tasks/T2.md](tasks/T2.md), [showcase](../../../models/total-prop/showcase/README.md)) — CC0 3종 하드서피스/유기체/정적 LOD 소품 + 파츠 격리 Cycles PBR(`BakeForge`) + `clash_check.py` 0건
- ✅ **T5 `models/total-head` 졸업 마감** (커밋 `2c4ad46`, [tasks/T5.md](tasks/T5.md), [showcase](../../../models/total-head/showcase/README.md)) — 18채널 표정 + `scalp` 3모드 분리 `Hair` + 단일 CLI + UE 5.9 D3D12/MCP 4종 `13/13` `verified`
- ✅ **T3 `models/total-body` 전신 조립 마감** (커밋 `652aca0`, [tasks/T3.md](tasks/T3.md), [showcase](../../../models/total-body/showcase/README.md)) — 가변 짝수 목(`16v`/`20v`/`24v`), 6쌍 관절 거싯, 54본 UE5 스키닝, 7파츠 `TotalHead+TotalBody` `0.0 mm` 조립 & UE 5.9 `verified`
- ✅ **T10 단일 허브 통합 · Unreal Canvas 스테이지 템플릿 · 개인 경로 제로화** ([tasks/T10.md](tasks/T10.md)) — `skills/{total-3d, total-pixel, total-vfx, total-comfy, shared}` 내장, `3Hoo/3HoComfyCustomNodes` 커밋 핀, Unreal Canvas 내장 Script 노드 3종(`skills/total-3d/canvas/`), `total_core.paths` 도입 및 전 리포 개인 경로 `0`건 달성 *(커밋 대기)*

### 2. 최우선 신규 착수 트랙 (Stage 4 경량 프리뷰 & `MotionBricks`)
- ⏳ **T11 `packages/total-preview` — Stage 4 오픈소스 경량 UE 머티리얼 & 렌더 프리뷰어** *(최우선 A)* — Marmoset 대체 `MIT`/`BSD-3-Clause` `< 1~2s` PBR(GGX+ACES Filmic) & NPR(`FaceSDF`+`ILM`) 멀티라이트 시트 + `M_`/`MI_` 레시피 출고 + Unreal Canvas Stage 4 카드 연동
- ⏳ **T12 `models/total-motion` Phase 1 — `NVIDIA MotionBricks` & UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig** *(최우선 B)* — `NVlabs/motionbricks`(`Apache-2.0` + 상용 허용 `SOMA` 가중치, `BONES` 샘플 제외) 키프레임·인비트위닝 + UE5 54본 표준 유지 & 양방향 `IKRig`/`IKRetargeter` 프로파일 기본 내장

### 3. 후속 도메인 확장 (`Cloth` · `Motion Ph.2` · `Env` · `Neural` · `Pixel`)
- ⏳ **T4 `models/total-cloth`** — `soft_garment` / `rigid_armor_acc` 열린 재단선(Hem) 띠 + 양면 분리 심 + 바디 스킨 전달
- ⏳ **T8 `models/total-motion` Phase 2** — `NVIDIA Kimodo` + AI 액션 영상(`MinimaxH3` 로컬/`Higgsfield` API → `MoCapAnything V2`) + `toyxyz RGBMoCap`(상용 허용 백엔드) + VLM 스트립 조정 루프 & UE `RigVM`/`UAF`
- ⏳ **T7 `TotalEnv` & 비인간형/특수 헤어 + `VecShape` 정준 각도 정합** — 건축 모듈러·Trim·GN/PCG·LOD 및 `VecShape`(`MIT`) 각도 틀어짐 해결
- ⏳ **T6 3D 구조선·패치·소켓 예측 신경망 학습** — 검증 통과 Teacher 증류(`~0.2s` 추론)
- 💭 **T9 `total-pixel` & `See-Through` 통합** — `MOSS`/`Krea2` + `See-Through` 23+ 레이어 + `Aseprite` × `Pixel Composer` `FrameSet` HD-2D
- 💭 **T13 전 모듈 × Unreal Canvas E2E 마스터 쇼케이스** — 전신·의상·소품·프리뷰·모션 통합 Unreal 5.9/UE6 최종 검증

### 5대 기술 축 요약 (상세 계약은 [functional-spec.md](functional-spec.md) 참조)
| 기술 축 | 핵심 도구 / 모델 | 현재 기준선 및 다음 게이트 |
|---|---|---|
| **오케스트레이션 · 감독 UX** | `skills/total-{3d,pixel,vfx,comfy}` · 독립 실행 Unreal Canvas (MCP) 내장 Script 노드(`stage_marker`, `stage_cli`, `review_gate`) · 로컬/API 커넥터 선택 | **`T10` 단일 허브 통합 & 개인 경로 `0`건 완료** → `scripts/link_skills.ps1` 연결 |
| **High / Mid-Poly** | `SAM 3 + P-H3` · `TRELLIS.2/Pixal3D MV` · `blender_voxel` · `Direct3D-V3 1.1` · 절차적 쿼드 띠 · `port-quadloom` · `Decimate` (`VecShape` 각도 게이트) | `T1`·`T2`·`T5`·`T3` 완료 → `T4 TotalCloth` · `T7 TotalEnv` |
| **UV / `BakeForge` / Stage 4 Preview** | Blender 5.2 LSCM · `BakeForge`(파츠 격리 Cycles PBR/`LODTailor`) · `UltraTex` · NPR `FaceSDF`/`ILM` · **`packages/total-preview`** · UE 5.9 D3D12 | `TotalHead`·`TotalProp`·`TotalBody` UE 5.9 검증 완료 → **`T11` 경량 프리뷰어 우선 착수** |
| **Rig / Motion (`TotalMotion`)** | UE5 54본 + **`SOMA-X`/`GEM-X` 양방향 IK Rig** · **`NVIDIA MotionBricks`** · `Kimodo` · `SkinTokens` · `MinimaxH3`/`Higgsfield` → `MoCapAnything V2` · `RGBMoCap` · VLM 조정 | `TotalHead` 18ch + `TotalBody` 54/62본 + `SkinTokens` 검증 완료 → **`T12` `MotionBricks` & IK Rig 우선 착수** |
| **Pixel / 2D Art** | `MOSS` · `Krea2` · `See-Through` · `Aseprite` · `Pixel Composer` · `FrameSet` HD-2D | `skills/total-pixel` 통합 완료 → `T9` `See-Through` 라이선스 실사 및 C3 연계 |

## 다음 행동
1. `T10` 변경분을 사용자가 검토·커밋한다(필요 시 개인 에이전트 환경에서 `pwsh scripts/link_skills.ps1 -TargetSkillsDir "<AGENT_SKILLS_DIR>"` 실행).
2. 다음 개발 트랙으로 **`T11` (`packages/total-preview` Stage 4 오픈소스 경량 UE 프리뷰어)** 또는 **`T12` (`NVIDIA MotionBricks` + UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig)** 중 착수 순서를 확정해 진행한다.

## 사용자 결정 대기
- **착수 순서**: `T11` (`packages/total-preview`) vs `T12` (`NVIDIA MotionBricks` & 양방향 IK Rig) 중 먼저 구현할 트랙 선택.
- **후속 상용화 체크포인트(`OQ-01`~`OQ-03`)**: ① `UltraTex` `FLUX.2 Klein` 상용 허가 vs `BakeForge` 기본값, ② `RGBMoCap` 상용 백엔드(`GEM-X`/`SOMA-X` vs `MotionBricks`/`Kimodo`), ③ `See-Through` 가중치 라이선스 실사.
