# 3ho-total-series — Total 시리즈 전체 마일스톤 & Handoff

> 상태: in-progress | 최종 갱신: 2026-12-16
> 정식 3D E2E 흐름도: [3d-pipeline-flow.md](3d-pipeline-flow.md) · 기획: [functional-spec.md](functional-spec.md) · 구현: [implementation-spec.md](implementation-spec.md) · 전역 ADR: [docs/decisions/INDEX.md](../../decisions/INDEX.md) · 시각 청사진: [docs/learn/index.html](../../learn/index.html)
> 프로덕션 스킬 허브: [skills/README.md](../../../skills/README.md) (`total-board` · `total-3d` · `total-pixel` · `total-vfx` · `total-comfy`)

## 목표
`3ho-total-series` 단일 허브에서 상용 게임(ZZZ급 아니메 NPR 및 스타일라이즈드 PBR, Unreal Engine 5.9→UE6 1차 기준) 납품 기준의 3D 에셋·경량 머티리얼 프리뷰·리깅·모션·픽셀/2D·VFX까지 엔드투엔드로 생산한다. 독립 실행 **Unreal Canvas (MCP)** 와 `skills/total-board/`의 공용 내장 Script 노드로 스테이지별 진행·이중 토글 검수(`검수1~5`: `Auto`=기준 이미지 대비 전체/확대/회전 비교 & 수정, `Human`=최종 미감)를 시각 감독하고, 로컬 ComfyUI/Total 솔버와 클라우드 API를 유연하게 선택하며, 코드와 문서 어디에도 개인 경로를 남기지 않는다.

## Total 시리즈 전체 마일스톤 & 진행 지도
✅ 완료 · 🔄 진행 중 · 🚧 막힘 · ⏳ 대기 · ⛔ 제외 · 💭 후속 후보

### 1. 기반 코어 · 검증 완료 3D 모듈 · 단일 허브 통합
- ✅ **T1 `packages/total-core`** (커밋 `d2229fd`, [tasks/T1.md](tasks/T1.md)) — 정준 좌표, `port-quadloom`, `blender_voxel` 외피 정리, 크리즈·거싯·디스크 캡, `K ∈ {3, 4}` 공용 LSCM UV
- ✅ **T2 `models/total-prop`** (커밋 `d2229fd`, [tasks/T2.md](tasks/T2.md), [showcase](../../../models/total-prop/showcase/README.md)) — CC0 3종 하드서피스/유기체/정적 LOD 소품 + 파츠 격리 Cycles PBR(`BakeForge`) + `clash_check.py` 0건
- ✅ **T5 `models/total-head` 졸업 마감** (커밋 `2c4ad46`, [tasks/T5.md](tasks/T5.md), [showcase](../../../models/total-head/showcase/README.md)) — 18채널 표정 + `scalp` 3모드 분리 `Hair` + 단일 CLI + UE 5.9 D3D12/MCP 4종 `13/13` `verified`
- ✅ **T3 `models/total-body` 전신 조립 마감** (커밋 `652aca0`, [tasks/T3.md](tasks/T3.md), [showcase](../../../models/total-body/showcase/README.md)) — 가변 짝수 목(`16v`/`20v`/`24v`), 6쌍 관절 거싯, 54본 UE5 스키닝, 7파츠 `TotalHead+TotalBody` `0.0 mm` 조립 & UE 5.9 `verified`
- ✅ **T10 단일 허브 통합 · `total-board` · 개인 경로 제로화** (커밋 `d662696`, `69b781b`, [tasks/T10.md](tasks/T10.md)) — `skills/{total-board, total-3d, total-pixel(내장 pixel-composer/), total-vfx, total-comfy, shared}` 통합, `3Hoo/3HoComfyCustomNodes` 최신 자동 설치(`nodes.txt`), 공용 Script 템플릿(`skills/total-board/canvas/`), `total_core.paths` 개인 경로 `0`건 달성

### 2. 최우선 신규 코드 트랙 (Wave 1 — 병렬 착수 가능)
- ⏳ **T11 `packages/total-preview` — Stage 4 오픈소스 경량 UE 머티리얼 & 렌더 프리뷰어** *(Wave 1-A)* — Marmoset 대체 `MIT`/`BSD-3-Clause` `< 2s` PBR(GGX+ACES Filmic) & NPR(`FaceSDF`+`ILM`) 멀티라이트 시트 + `M_`/`MI_` 레시피(`bindings.json`) 출고 + Unreal Canvas Stage 4 연동
- ⏳ **T14 `packages/total-texture` — Stage 3 멀티뷰 전사 역투영 & Stylized 그래디언트·데칼 `BakeForge` 브리지** *(Wave 1-B)* — Clay/Normal/Depth 가이드 렌더 → `Z-buffer × cos⁴` 멀티뷰 역투영 + UV 심 인페인트 + `AO`/`Curvature`/`Position` Color Ramp 그래디언트 & 2D 데칼 투영 베이크 (`FLUX.2 Klein` 비의존)
- ⏳ **T12 `models/total-motion` Phase 1 — `NVIDIA MotionBricks` & UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 IK Rig** *(Wave 1-C)* — `NVlabs/motionbricks`(`Apache-2.0` + 상용 허용 `SOMA` 가중치, `BONES` 샘플 제외) 키프레임·인비트위닝 + UE5 54본 표준 유지 & 양방향 `IKRig`/`IKRetargeter` 프로파일 기본 내장

### 3. 후속 도메인 확장 (Wave 2 ~ Wave 3)
- ⏳ **T4 `models/total-cloth`** *(Wave 2)* — `soft_garment` / `rigid_armor_acc` 열린 재단선(Hem) 띠 + 양면 분리 심 + 바디 스킨 전달
- ⏳ **T8 `models/total-motion` Phase 2** *(Wave 2)* — `NVIDIA Kimodo` + AI 액션 영상(`MinimaxH3` 로컬/`Higgsfield` API → `BiRefNet` → `MoCapAnything V2`) + `toyxyz RGBMoCap`(상용 허용 백엔드) + VLM 12원칙 스트립 보정 루프 & UE `RigVM`/`UAF`
- ⏳ **T7 `TotalEnv` · GN/PCG 절차적 배치 · `VecShape` 정준 각도 정합** *(Wave 3)* — 건축 모듈러·Trim/Tileable·Blender GN/Unreal PCG 그래프·LOD 및 `VecShape`(`MIT`) 각도 틀어짐 해결
- ⏳ **T6 3D 구조선·패치·소켓 예측 신경망 학습** *(원격 GPU)* — 검증 통과 Teacher 증류(`~0.2s` 추론)
- 💭 **T9 `total-pixel` & `See-Through` 통합** — `MOSS`/`Krea2` + `See-Through` 23+ 레이어 + `Aseprite` × 내장 `pixel-composer/` `FrameSet` HD-2D
- 💭 **T13 전 모듈 × Unreal Canvas E2E 마스터 쇼케이스** *(Wave 3 최종)* — 전신·의상·소품·텍스처·프리뷰·모션 통합 Unreal 5.9/UE6 최종 검증

---

## 새 Astra Hub (`hdrwf`) 코드 구현 착수 계획

> 문서·스킬(`SKILL.md`) 확장은 별도 정리하고, 아래 **코드 패키지 구현 Wave 1 → 2 → 3**는 소유 경로가 겹치지 않으므로 새 `hdrwf` (`gpt-6.3-astra`) 허브에서 병렬 워커로 바로 실행할 수 있다.

| Wave | 태스크 | 신설/소유 코드 경로 (비충돌 경계) | 핵심 산출물 & 완료 게이트 | 선행 |
| :---: | :--- | :--- | :--- | :--- |
| **Wave 1** *(즉시 병렬)* | **T11** Stage 4 프리뷰어 | `packages/total-preview/` | 오프스크린 GL/WGPU PBR+NPR 1024px 멀티앵글·라이트 시트 렌더(`< 2s`), `bindings.json`·`M_`/`MI_` 레시피, `stage_cli_node.py` 연동 테스트 (`TotalHead`/`TotalProp`/`TotalBody` GLB 실측) | `T10` |
| **Wave 1** *(즉시 병렬)* | **T14** 멀티뷰 전사·그래디언트·데칼 | `packages/total-texture/` | 6+4뷰 가이드 렌더기, `Z-buffer × cos⁴` 역투영+UV 인페인트(`premade` 대체·`FLUX.2` 비의존), `BakeForge` `AO`/`Curvature`/`Z` Color Ramp & 2D 데칼(+Depth/Normal) 베이크 CLI & pytest | `T10` |
| **Wave 1** *(즉시 병렬)* | **T12** `MotionBricks` & 양방향 IK Rig | `models/total-motion/` (Ph.1) + `total-body` 리타겟 프로파일 | `MotionBricks` 상용 클린 어댑터(`BONES` 차단 가드), UE5 54본 ↔ `SOMA-X`/`GEM-X` 양방향 본 매핑/IKRig, `TotalBody` 적용 + `clash_check.py` `0`건 + UE 5.9 확인 | `T3, T10` |
| **Wave 2** *(Wave 1 직후)* | **T4** `TotalCloth` | `models/total-cloth/` | `soft_garment`/`rigid_armor_acc` Hem·양면 두께 솔버, `port-quadloom` 용접, `TotalBody` 54본 웨이트 전달 + 자기교차/관통 `0`건 | `T1, T3` |
| **Wave 2** *(Wave 1 직후)* | **T8** `TotalMotion` Ph.2 | `models/total-motion/` (Ph.2) | `Kimodo` + `MinimaxH3`/`Higgsfield` → `BiRefNet` → `MoCapAnything V2` + `RGBMoCap` 어댑터 + 헤드리스 `Foot-lock`/스무딩/Slerp + VLM 12원칙 루프 | `T12` |
| **Wave 3** *(통합)* | **T7 · T13** 환경/GN·PCG + E2E 마스터 | `models/total-env/` + `showcase/` | 건축 모듈/Trim, Blender GN / Unreal PCG 스윕 생성, `VecShape` 정준 각도 정합 + 전 모듈 × Unreal Canvas E2E 마스터 검증 | `T11, T14, T4, T8` |

### `hdrwf` 허브 권장 실행 순서
1. **Wave 1 착수 전 공통 준비**: 각 태스크(`T11`, `T14`, `T12`)의 짧은 `tasks/Txx.md` 스펙 확정(또는 허브가 조사 후 파일 겹침 없음 확인).
2. **Wave 1 병렬 3워커 디스패치**: `packages/total-preview`(T11), `packages/total-texture`(T14), `models/total-motion`(T12)은 파일 경계가 완전히 분리되어 있으므로 동시 구현 → 각각 pytest + 실물 시트/렌더 검증. *(단, Blender/UE 라이브 에디터 접근이 필요할 때만 마지막 통합 검증을 순차 스케줄링)*
3. **공용 코어 수정 금지 원칙**: `packages/total-core`에 공용 유틸을 추가할 일이 생기면 워커가 임의 수정하지 않고 허브가 통합 PR/단계에서 반영한다.

## 다음 행동
1. 신규 `gpt-6.3-astra` `hdrwf` 허브를 열어 위 **Wave 1 (`T11`, `T14`, `T12`)** 코드 구현을 착수한다.
2. 코드 구현 결과에 맞춰 추후 별도 작업으로 `skills/total-3d/SKILL.md` 및 `modules/*.md`에 최종 `Stage 3/4`/`Rig`/`Motion` CLI 호출 계약을 반영한다.

## 사용자 결정 대기
- **후속 상용화 체크포인트(`OQ-01`~`OQ-03`)**: ① `UltraTex` `FLUX.2 Klein` 상용 허가 vs `BakeForge` + `total-texture` 기본값, ② `RGBMoCap` 상용 백엔드(`GEM-X`/`SOMA-X` vs `MotionBricks`/`Kimodo`), ③ `See-Through` 가중치 라이선스 실사.
