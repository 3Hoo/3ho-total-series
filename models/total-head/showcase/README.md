# TotalHead 검증 산출물 쇼케이스 (`showcase/`)

사전 제작 마스터 메시 재사용 0% 조건에서 생성하고 **Unreal Engine 5.9 (`5.9.0-61469031`, D3D12 + MCP)** 실렌더로 13/13 게이트를 검증한 `TotalHead` 납품 번들입니다.

`TotalBody` 16정점 목 소켓 결합 및 Unreal Engine 5.9 카툰 셰이더(`MSM_Unlit` `FaceSDF_Map` · `ILM_Mask_Map` · 앞머리 눈썹 투과)·18채널 표정·헤어·고개 회전 애니메이션의 기준 에셋으로 사용됩니다.

## 1. Unreal Engine 5.9 D3D12 + MCP 라이브 검증 마스터 시트

![TotalHead Zero-Master Proof Sheet](m7_zero_master_proof_sheet.png)

## 2. Stage-1 `Direct3D-V3 1.1` (`512 → 1024 → 1536`) 하이폴리 정제 시트

![Stage-1 Direct3D-V3 1.1 Full Cascade](stage1_direct3d_v3_1_1_cascade.png)

## 3. 수록 에셋 번들 명세 ([summary_report.json](summary_report.json))

| 번들 경로 | 구성 & `Hair` 모드 | 코어 올쿼드 (`Skin` / 합계) & `Hair` | 표면 정밀도 (`P95` / `귓바퀴 max`) | 포즈 충돌 & 소켓 오차 (`neck` / `SOCKET_*`) | UE 5.9 라이브 검증 (`engine_status`) |
|---|---|---:|---:|---|---|
| **[styleb_2eye/](styleb_2eye/)** ([asset.json](styleb_2eye/asset.json)) | 표준 2눈 + `auto_hairdeck` (20 카드 · 6 `HairGen_*` 본) | `2,323Q` / `5,587Q` + `Hair 3,568T` | `0.686 mm` / `0.264 mm` | `81+6`포즈 `0`건 / `6.3e-5 mm` · `0.0 mm` | `verified` (`UnrealEngine-5.9.0`, `18`모프, `13/13`) |
| **[styleb_2eye_ext_hair/](styleb_2eye_ext_hair/)** ([asset.json](styleb_2eye_ext_hair/asset.json)) | 표준 2눈 + `external_glb` (외부 5파츠 리본 헤어, 단일 CLI) | `2,323Q` / `5,587Q` + `Hair 38,702T` | `0.686 mm` / `0.264 mm` | `81+6`포즈 `0`건 / `6.3e-5 mm` · `0.0 mm` | `verified` (`UnrealEngine-5.9.0`, `18`모프, `13/13`) |
| **[styleb_triclops_elf/](styleb_triclops_elf/)** ([asset.json](styleb_triclops_elf/asset.json)) | 비정형 3눈(삼안) + 뾰족한 엘프귀 + `none` | `2,460Q` / `6,844Q` | `0.932 mm` / `0.341 mm` | `81`포즈 `0`건 / `6.3e-5 mm` · `0.0 mm` | `verified` (`UnrealEngine-5.9.0`, `19`모프, `13/13`) |

### 번들별 포함 파일
- `head.blend`: 네이티브 100% 올쿼드 코어 5슬롯(`Skin`, `Eye_L`, `Eye_R`, `Eyebrow_Eyelash`, `Oral`) 및 선택적 분리 `Hair` 슬롯, 코너 UV, `TotalHead` 아마추어(`neck`, `head`, `eye.L`, `eye.R`, `HairGen_*`), `SOCKET_Neck`/`SOCKET_Scalp`, 18채널 표정·시선 드라이버가 포함된 Blender 5.2 원본 씬.
- `head.glb`: `KHR_materials_unlit` 재질, `TEXCOORD_1`(`BakeUV`), 스킨 웨이트, 18채널(+ 3안구 시 `CenterBlink_Fix`) 모프 타깃, `SOCKET_Neck`/`SOCKET_Scalp` 노드가 포함된 glTF 2.0 바이너리.
- `asset.json`: 파츠 구성, `hair_mode`, 정준 좌표계, `TotalBody` 결합용 `neck_16v` 및 `scalp` 소켓 좌표, `engine_status`, 파일별 SHA-256 해시 매니페스트.
- `bindings.json`: Unreal Engine 5.9 `MSM_Unlit` 카툰 셰이더(`FaceSDF_Map` · `ILM_Mask_Map` `TC_Masks`, `recompute_normals=False`, 앞머리 눈썹 투과 `6 cm` 깊이 가드, 양면 `Hair`), 삼각함수 시선 보간 및 보정 모프 바인딩 규격.
- `ue59_report.json` & `ue59_{azimuth_sweep,morph_18ch_sheet,hair_and_headturn_sheet}.png`: Unreal Engine 5.9 실 D3D12 + MCP 13/13 게이트 리포트 및 3종 렌더 증명 시트.
- `Skin.png`, `FaceSDF_Map.png`, `ILM_Mask_Map.png`, `Eye_L.png`, `Eye_R.png`, `Eyebrow_Eyelash.png`, `Oral.png` (+ 헤어 모드 시 `Hair.png`): 베이킹된 `sRGB` 알베도 및 `Non-Color` 툰 라이팅 맵.
- `report.json`: 표면 거리·코너 UV·`FaceSDF`·`.blend`/`.glb` 81표정+6고개회전 BVH 전수 검증 리포트.

## 4. 재생성 명령 (리포지토리 루트 기준)

```powershell
python models/total-head/tools/build_head.py --packet-dir models/total-head/runs/m6_stage1_packets/styleb_anime_v3 --out models/total-head/runs/single_build --hair-mode auto_hairdeck --hair-image models/total-head/runs/m6_highpoly_mv_bench/inputs/vipe_1509_source_1024.png --verify-ue59
```
