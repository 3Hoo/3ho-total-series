# TotalHead 검증 산출물 쇼케이스 (`showcase/`)

사전 제작 마스터 메시 재사용 0% 조건에서 생성·검증된 `TotalHead` 실제 납품 번들입니다. Stage-1 멀티뷰 하이폴리(`Direct3D-V3 1.1` 4뷰 풀 캐스케이드)와 Stage-2 절차적 커브 오프셋 쿼드 띠 + Safe Rust 포트 잠금 크로스필드(`port-quadloom`)를 결합해 조립했습니다.

`TotalBody` 16정점 목 소켓 결합 검증 및 Unreal Engine(`bindings.json`) 카툰 셰이더·표정 커브 실측의 기준 입력 에셋으로 사용됩니다.

## 1. Stage-2 무마스터 올쿼드 · 자동 UV · FaceSDF · 10채널 가동 검증 시트

![TotalHead Zero-Master Proof Sheet](m7_zero_master_proof_sheet.png)

## 2. Stage-1 `Direct3D-V3 1.1` (`512 → 1024 → 1536`) 하이폴리 정제 시트

![Stage-1 Direct3D-V3 1.1 Full Cascade](stage1_direct3d_v3_1_1_cascade.png)

## 3. 수록 에셋 번들 명세 ([summary_report.json](summary_report.json))

| 번들 경로 | 구성 | 쿼드 수 (`Skin` / 전체) | 표면 정밀도 (`P95` / `귓바퀴 능선 max`) | UV & `FaceSDF` | 62포즈 충돌 / 목 소켓 오차 |
|---|---|---:|---:|---|---|
| **[styleb_2eye/](styleb_2eye/)** ([asset.json](styleb_2eye/asset.json)) | 표준 2눈 인간형 아니메 두상 | `2,316Q` / `5,580Q` (`100%` 올쿼드) | `0.782 mm` (`0.00355D`) / `0.359 mm` | 반전 `0`, 겹침 `0` / 단조 위반 `0` | 충돌 `0`건 / `6.27e-5 mm` |
| **[styleb_triclops_elf/](styleb_triclops_elf/)** ([asset.json](styleb_triclops_elf/asset.json)) | 비정형 3눈(삼안) + 뾰족한 엘프귀 + 콧구멍 없음 두상 | `2,525Q` / `6,909Q` (`100%` 올쿼드) | `0.859 mm` (`0.00391D`) / `0.252 mm` | 반전 `0`, 겹침 `0` / 단조 위반 `0` | 충돌 `0`건 / `6.27e-5 mm` |

### 번들별 포함 파일
- `head.blend`: 네이티브 100% 올쿼드 메시 5슬롯(`Skin`, `Eye_L`, `Eye_R`, `Eyebrow_Eyelash`, `Oral`; 3안구 모델은 중앙 제3안을 `Eye_L` 슬롯 내 독립 구심 아일랜드로 수록), 코너 UV, 패킹된 텍스처, `Neck`/`Head` 아마추어, `TotalHead` 커스텀 프로퍼티 기반 10채널 표정·삼각함수 시선 드라이버가 포함된 Blender 5.2 원본 씬.
- `head.glb`: `KHR_materials_unlit` 재질, `TEXCOORD_1`(`BakeUV`), 스킨 웨이트, 10채널(+ 3안구 시 `CenterBlink_Fix`) 모프 타깃이 포함된 게임 엔진 임포트용 glTF 2.0 바이너리.
- `asset.json`: 파츠 구성, 정준 좌표계(`+Z` 위, `-Y` 정면, `+X` 좌측), **`TotalBody` 결합용 16정점 `neck_16v` 소켓 정점 인덱스 및 3D 좌표**, 파일별 SHA-256 해시 매니페스트.
- `bindings.json`: Unreal Engine `MSM_Unlit` 카툰 셰이더(`FaceSDF_Map` 좌우 채널 및 `ILM_Mask_Map`), 삼각함수 구면 시선 보간 수식, 보정 모프 바인딩 규격.
- `Skin.png`, `FaceSDF_Map.png`, `ILM_Mask_Map.png`, `Eye_L.png`, `Eye_R.png`, `Eyebrow_Eyelash.png`, `Oral.png`: 베이킹된 `sRGB` 알베도 및 `Non-Color` 툰 라이팅 맵.
- `report.json`: 표면 거리·코너 UV·`FaceSDF`·`.blend`/`.glb` 62포즈 왕복 전수 검증 리포트.

## 4. 재생성 명령 (리포지토리 루트 기준)

```powershell
python models/total-head/tools/eval_m7_procedural_retopo.py
```
