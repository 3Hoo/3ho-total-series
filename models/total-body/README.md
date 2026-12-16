# TotalBody

상용 게임(ZZZ급 아니메 NPR 및 스타일라이즈드 PBR) 투입을 위한 로컬 무마스터 올쿼드 전신 바디 생성·리토폴로지·베이킹·리깅·`TotalHead` 전신 조립 패키지입니다. `total_head`나 `total_prop`를 직접 import하지 않고 공용 [total-core](../../packages/total-core/README.md) 계약과 Safe Rust 포트 잠금 솔버(`port-quadloom`)를 기반으로 다음 산출물을 일괄 생성합니다.

- 오브젝트 로컬 클린룸 삼각화 스컬프트 추출(마스터 위상 재사용 `0%`, `Multires` 변위 보존) 및 $C^2$ 55 mm 경부 테이퍼 정합
- 가변 짝수 목 소켓(`N >= 8`, 기본 `16v`; `16v`/`20v`/`24v` 실증), 6쌍 양측 관절 다이아몬드 거싯 띠(어깨·팔꿈치·손목·고관절·무릎·발목), 정확한 물리 지오데식 볼 기반 비웹핑 5손가락·5발가락(`8`-포트 튜브 + `4`-쿼드 디스크 캡) 및 `100%` 올쿼드 외피
- 9-영역 숨김 심 LSCM 코너 UV, Cycles `npr_anime`(`char-anime` + `ILM_Mask_Map.png`) / `pbr_realistic`(`char-realistic` + `ORM.png`/`Metallic.png` + glTF `occlusionTexture`) 이중 트랙 베이킹
- 54-본 UE5 스켈레톤(원점 무웨이트 `root`, `_TB_VID` 위상 정점 ID 보존, `neck_01 = 1.0` 고정, `< 1e-3` top-4 웨이트 클램프, 지오데식 보로노이 손가락 분리, 선택적 MIT `SkinTokens` `voxel_skin` 하이브리드 어댑터) 및 65프레임 스트레스 ROM 무충돌 검증
- 분리 6/7파츠(`Body`, `Skin`, `Eye_L`, `Eye_R`, `Eyebrow_Eyelash`, `Oral`, 선택 `Hair`) `TotalHead + TotalBody` 전신 조립(`0.0000 mm` 목 심 정합, `Skin.png` 표준 glTF 2.0 바인딩, 18채널 표정, `clash_check.py --check-same-bone` 0건) 및 Unreal Engine 5.9 D3D12+MCP 라이브 검증

실제 생성된 `.blend`·`.glb`·텍스처 번들과 시각 검증 시트는 [산출물 쇼케이스](showcase/README.md)에 수록되어 있으며, 아키텍처 청사진은 [모노레포 학습 청사진](../../docs/learn/index.html), 수용 기준 및 개발 현황은 [루트 Handoff](../../docs/dev/total-series-roadmap/handoff.md)에서 확인합니다.

![TotalBody E2E Proof Sheet](showcase/total_body_proof_sheet.png)
*가변 짝수 목 소켓(`16v`/`20v`/`24v`), 6쌍 관절 거싯, 비웹핑 5손가락·5발가락, 54-본 UE5 65프레임 무충돌, 7파츠 `TotalHead + TotalBody` 전신 조립 및 Unreal Engine 5.9 D3D12+MCP 라이브 검증 증명 시트 ([번들 열람](showcase/README.md)).*

## 사전 요구 사항

- Windows 11, NVIDIA GPU (`≥16 GB VRAM`), **Blender 5.2** (`C:\Program Files\Blender Foundation\Blender 5.2\blender.exe`), **Unreal Engine 5.9** (`C:\UE\UE_5.9`, `--verify-ue59` 사용 시)
- Python 3.12 (`total-core`, `numpy`, `scipy`, `shapely`, `trimesh`, `pillow`, `zstandard`, `pytest`)
- Rust 1.94+ (`cargo`) — 공용 `packages/total-core/vendor/port_quadloom` Safe Rust 솔버 빌드용

## 빌드 및 실행

모든 명령은 `models/total-body` 디렉터리 기준으로 실행합니다.

1. **공용 코어(`total-core`) 설치 및 포트 잠금 솔버(`port-quadloom`) 빌드:**
   ```powershell
   python -m pip install -e ../../packages/total-core --no-deps
   python -m pip install -e . --no-deps
   cargo build --release --manifest-path ../../packages/total-core/vendor/port_quadloom/Cargo.toml -p quadloom-cli
   ```

2. **단일 바디 CLI 빌드 (`tools/build_body.py`):**
   ```powershell
   # NPR 16v 여성 바디 + TotalHead 목 소켓 정합 + UE 5.9 라이브 검증
   python tools/build_body.py --source-blend "<human_base_meshes_bundle.blend>" --object-name GEO-body_female_stylized --source-license CC0-1.0 --track npr_anime --neck-vertices 16 --mate-head ../total-head/showcase/styleb_2eye --mate-head-license ORIGINAL-COMMERCIAL --out runs/body_npr16 --verify-ue59

   # PBR 24v 사실형 바디 + UE 5.9 라이브 검증
   python tools/build_body.py --source-blend "<human_base_meshes_bundle.blend>" --object-name GEO-body_female_realistic --source-license CC0-1.0 --track pbr_realistic --neck-vertices 24 --shoulder-vertices 24 --elbow-vertices 20 --hip-vertices 24 --knee-vertices 20 --out runs/body_pbr24 --verify-ue59
   ```

3. **`TotalHead + TotalBody` 7파츠 전신 조립 CLI (`tools/assemble_character.py`):**
   ```powershell
   python tools/assemble_character.py --body-dir showcase/female_stylized_npr16 --head-dir ../total-head/showcase/styleb_2eye --head-license ORIGINAL-COMMERCIAL --out runs/char_styleb_female --verify-ue59
   ```

4. **전체 5종 쇼케이스 E2E 배치 평가 (`tools/eval_total_body_e2e.py`):**
   ```powershell
   python tools/eval_total_body_e2e.py
   ```

## 테스트

```powershell
python -m pytest -q tests
```

ComfyUI 내장 `python_embeded\python.exe` 환경에서는 `sys.path`에 패키지 루트를 명시 주입해 실행합니다.

```powershell
& "<COMFYUI_ROOT>\python_embeded\python.exe" -c `
  "import sys; sys.path[:0] = ['.', '../../packages/total-core', '../total-head/runs/m6_stage2_eval/test_deps']; import pytest; raise SystemExit(pytest.main(['-q', 'tests']))"
```

## 핵심 불변식

- **정준 좌표계 및 가역 정규화**: 모든 바디·전신 산출물은 Blender 정준 좌표(`+Z` 위, `-Y` 정면, `+X` 좌측, 미터 실척 `scale=(1,1,1)`)를 준수하며, `asset.json`의 `canonical_frame.normalization`에 `[-1, 1]³` 가역 정규화 변환(`center_m`, `half_extent_m`, `aabb_min_m`, `aabb_max_m`)을 함께 기록합니다.
- **가변 짝수 소켓 및 위상 무결성**: 목 소켓은 기본 `16v`를 유지하면서 임의 짝수 `N >= 8`을 지원하며, `_TB_VID` 정점 속성으로 `.blend`/`.glb` 전 구간 위상 정점 ID를 보존합니다.
- **라이선스 및 입력 무결성 게이트**: 바디·두상 소스 라이선스와 헤어 컴포넌트 라이선스를 분리 검증하며(프로덕션 코어 전용 모드 `--strict-production-license` 지원), 전신 조립 전 입력 `report.json` 통과 여부·SHA-256 해시·필수 텍스처를 fail-closed 검증합니다. 기본 도형 변형 대역 메시와 `total_head`/`total_prop` 직접 import를 금지합니다.
