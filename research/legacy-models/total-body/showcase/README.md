# TotalBody 검증 산출물 쇼케이스 (`showcase/`)

사전 제작 마스터 메시 재사용 `0%` 클린룸 삼각화 스컬프트(`CC0-1.0` Blender Studio Human Base Meshes v1.4.1)에서 생성하고 **Blender 5.2 헤드리스 전수 감사**와 **Unreal Engine 5.9 (`5.9.0-61469031`, D3D12 RTX 5070 Ti + MCP)** 실렌더로 전 게이트를 통과한 `TotalBody` 및 `TotalHead + TotalBody` 전신 조립 납품 번들입니다.

## 1. TotalBody 5종 E2E 마스터 증명 시트

![TotalBody E2E Proof Sheet](total_body_proof_sheet.png)

## 2. Unreal Engine 5.9 D3D12 + MCP 7파츠 전신 라이브 검증 시트

![UE 5.9 Assembled 7-Part Character Verification Sheet](assembled_styleb_female/ue59_body_and_character_sheet.png)

## 3. 수록 에셋 번들 명세 ([summary_report.json](summary_report.json))

| 번들 경로 | 트랙 · 목 소켓 · 파츠 | 올쿼드 / 본 · 모프 | 표면 정밀도 (`P95` / `P95/D`) 또는 목 정합 | 손·발가락 최소 간격 / ROM·충돌 | UE 5.9 라이브 검증 (`engine_status`) |
|---|---|---|---:|---|---|
| **[female_stylized_npr16/](female_stylized_npr16/)** ([asset.json](female_stylized_npr16/asset.json)) | `npr_anime` · `16v` · `Body` | `5,572Q` (`100%`) · `54`본 | `2.11 mm` (`0.00137 D`) | 손 `7.233 mm` · 발 `4.093 mm` / `65`프레임 `0/0`건 (`294.0 mm` 이동) | **`verified`** (`UnrealEngine-5.9.0`, `10/10`) |
| **[male_stylized_npr20/](male_stylized_npr20/)** ([asset.json](male_stylized_npr20/asset.json)) | `npr_anime` · `20v` · `Body` | `5,470Q` (`100%`) · `54`본 | `3.02 mm` (`0.00172 D`) | 손 `8.482 mm` · 발 `4.365 mm` / `65`프레임 `0/0`건 (`351.7 mm` 이동) | `pending` (20v 바디 기준선) |
| **[assembled_male_20v/](assembled_male_20v/)** ([asset.json](assembled_male_20v/asset.json)) | `npr_anime` · `20v` · `6`파츠 (`hair=none`) | `56`본 · `18`모프 (`2.997–13.576 mm`) | 사전 잔차 `0.00029 mm` · 포즈 틈 `0.0000 mm` | `72`프레임 + `18`모프 전삼각형 무충돌 · `clash_check` `0`건 | `pending` (20v 가변 소켓 결합 실증) |
| **[female_realistic_pbr24/](female_realistic_pbr24/)** ([asset.json](female_realistic_pbr24/asset.json)) | `pbr_realistic` (`ORM` + `occlusionTexture`) · `24v` · `Body` | `5,986Q` (`100%`) · `54`본 | `4.36 mm` (`0.00260 D`) | 손 `15.492 mm` · 발 `1.439 mm` / `65`프레임 `0/0`건 (`311.7 mm` 이동) | **`verified`** (`UnrealEngine-5.9.0`, `10/10`) |
| **[assembled_styleb_female/](assembled_styleb_female/)** ([asset.json](assembled_styleb_female/asset.json)) | `npr_anime` · `16v` · `7`파츠 (`+ Hair`) | `62`본 · `18`모프 (`2.997–13.576 mm`) | 사전 잔차 `0.00013 mm` · 포즈 틈 `0.0000 mm` | `72`프레임 + `18`모프 전삼각형 무충돌 · `clash_check --check-same-bone` `0`건 | **`verified`** (`UnrealEngine-5.9.0`, `10/10`, 모프 변화 `4,206 px`) |

### 번들별 포함 파일
- **단독 바디 (`female_stylized_npr16/`, `male_stylized_npr20/`, `female_realistic_pbr24/`)**:
  - `body.blend` & `body.glb`: `100%` 올쿼드 `Body`, `_TB_VID` 위상 정점 ID, 54-본 UE5 스켈레톤(`RIG_TotalBody`), 7개 `SOCKET_*` Empty, 65프레임 스트레스 ROM 액션(`ROM_StressTest`), 최소 웨이트 `>= 0.001053`.
  - 텍스처: `BaseColor.png`, `Normal.png`, `AO.png`, 그리고 트랙별 전용 맵(`npr_anime` → `ILM_Mask_Map.png` 전용 / `pbr_realistic` → `ORM.png`, `Metallic.png`, `Roughness.png` + glTF `occlusionTexture` 전용).
  - `asset.json`, `bindings.json`, `report.json`: 가변 짝수 목 소켓 좌표, 가역 `[-1, 1]³` 정규화 메타데이터(`canonical_frame.normalization`), `.blend`/`.glb` SHA-256 해시, 전수 게이트 결과.
- **전신 조립 (`assembled_styleb_female/`, `assembled_male_20v/`)**:
  - `character.blend` & `character.glb`: 분리 `6`/`7`파츠(`Body`, `Skin`, `Eye_L`, `Eye_R`, `Eyebrow_Eyelash`, `Oral`, 선택 `Hair`), `RIG_TotalCharacter`, 72프레임 전신+고개 회전 액션, 18채널 표정 모프, `MAT_Head_Skin` ↔ `Skin.png` 직접 glTF PBR 바인딩(보조 `FaceSDF_Map.png`/`ILM_Mask_Map.png` 동봉).
  - `asset.json`, `bindings.json`, `report.json`: 바디·두상 소스 라이선스 및 헤어 라이선스 분리 기록, `clash_check.py --check-same-bone` + 전삼각형 비인접 보조 검증 결과.
- **UE 5.9 라이브 검증 산출물 (`female_stylized_npr16/`, `female_realistic_pbr24/`, `assembled_styleb_female/`)**:
  - `ue59_report.json`, `ue59_rhi_evidence.txt`, `ue59_body_and_character_sheet.png`: UE 5.9.0 D3D12(`RTX 5070 Ti`) 초기화 로그 발췌, 동적 MCP 서버 `tools/list` 응답, 납품 GLB 내장 `UAnimSequence` 포즈·18채널 표정 렌더 증명 시트.

## 4. 재생성 명령 (리포지토리 루트 기준)

```powershell
python models/total-body/tools/eval_total_body_e2e.py
```
