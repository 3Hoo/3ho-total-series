# TotalHead

상용 게임(ZZZ급 아니메 NPR 및 스타일라이즈드 PBR) 투입을 위한 로컬 가동 3D 두상 생성·리토폴로지·베이킹·리깅 패키지입니다. 멀티뷰 하이폴리 스컬프에서 사전 제작 마스터 메시 없이 절차적 개구부 쿼드 띠와 포트 잠금 Safe Rust 크로스필드(`port-quadloom`)를 결합해 다음 산출물을 일괄 조립합니다.

- 100% 올쿼드 외피(`Skin`) 및 분리 가동 파츠(가변 N-안구 `Eye_L`/`Eye_R`, `Eyebrow_Eyelash`, `Oral`, `scalp` 소켓 기반 3모드 분리 `Hair`)
- 자동 심 절개 코너 UV, 2048² 디라이팅 알베도 및 Embree 광원 스윕 `FaceSDF_Map` · `ILM_Mask_Map`
- 18채널 표정·립싱크·시선 리그, `HairGen_*` 스프링 본, `SOCKET_Neck`/`SOCKET_Scalp`, Unreal Engine 5.9 D3D12+MCP 라이브 검증 번들(`.blend`, `.glb`, `bindings.json`, `ue59_report.json`)

시스템 전체 청사진과 단계별 런타임 흐름은 [학습 가이드](docs/learn/index.html)에서, 아키텍처 채택 배경과 트레이드오프는 [아키텍처 결정 기록](docs/decisions/INDEX.md)에서 확인합니다. 실제 생성된 `.blend`·`.glb`·텍스처 번들과 시각 검증 시트는 [산출물 쇼케이스](showcase/README.md)에 수록되어 있으며, 수용 기준과 검증 현황은 [기능 명세](docs/dev/e2e-training/functional-spec.md) 및 [Handoff](docs/dev/e2e-training/handoff.md)에서 확인합니다.

![TotalHead Zero-Master Proof Sheet](showcase/m7_zero_master_proof_sheet.png)
*Unreal Engine 5.9 D3D12 라이브 검증을 통과한 `styleb_2eye` (`auto_hairdeck`), `styleb_2eye_ext_hair` (`external_glb`), `styleb_triclops_elf` (`none`), 2차 홀드아웃 18채널 표정·헤어·고개 회전 출고 결과 ([번들 열람](showcase/README.md)).*

## 사전 요구 사항

- Windows 11, NVIDIA GPU (`≥16 GB VRAM`), **Blender 5.2** (`C:\Program Files\Blender Foundation\Blender 5.2\blender.exe`), **Unreal Engine 5.9** (`C:\UE\UE_5.9`, `--verify-ue59` 사용 시)
- Python 3.12 (`total-core`, `numpy`, `scipy`, `shapely`, `trimesh`, `open3d`, `pillow`, `torch`; 외피 정리는 프로세스 격리 `blender_voxel`이 기본값이며 `--allow-meshlib` 옵트인 시에만 `meshlib` 사용)
- Rust 1.94+ (`cargo`) — 공용 `packages/total-core/vendor/port_quadloom` Safe Rust 솔버 빌드용

## 빌드 및 실행

모든 명령은 `models/total-head` 디렉터리 기준으로 실행합니다.

1. **공용 코어(`total-core`) 설치 및 포트 잠금 올쿼드 솔버(`port-quadloom`) 빌드** (`quadloom.exe` 미존재 시 자동 호출됨):
   ```powershell
   python -m pip install -e ../../packages/total-core --no-deps
   cargo build --release --manifest-path ../../packages/total-core/vendor/port_quadloom/Cargo.toml -p quadloom-cli
   ```

2. **단일 CLI E2E 빌드 및 Unreal Engine 5.9 D3D12+MCP 라이브 검증** (`--image` 원화 전체 실행 또는 `--packet-dir` Stage-1 패킷 실행):
   ```powershell
   # 자동 HairDeck 2-다양체 헤어 + 18채널 표정 + UE 5.9 라이브 검증
   python tools/build_head.py --packet-dir runs/m6_stage1_packets/styleb_anime_v3 --out runs/build_hairdeck --hair-mode auto_hairdeck --hair-image runs/m6_highpoly_mv_bench/inputs/vipe_1509_source_1024.png --verify-ue59

   # 외부 상용 헤어 (.glb/.blend) 장착 (--hair-license 명시 필수)
   python tools/build_head.py --packet-dir runs/m6_stage1_packets/styleb_anime_v3 --out runs/build_ext_hair --hair-mode external_glb --hair-file <hair.glb> --hair-license ORIGINAL-COMMERCIAL --verify-ue59

   # 헤어 제외 (두상 + 18채널 표정만 출고)
   python tools/build_head.py --packet-dir runs/m6_stage1_packets/styleb_anime_v3 --out runs/build_bald --hair-mode none --verify-ue59
   ```
   단일 원화에서 ComfyUI Stage 0–1(`P-H3` → `TRELLIS.2 MV` → `blender_voxel` → `Direct3D-V3 1.1`)까지 일괄 실행하려면 `--packet-dir` 대신 `--image <portrait.png>`를 전달합니다.

3. **표준 2눈 및 비정형 3눈+엘프귀 E2E 배치 평가**:
   ```powershell
   python tools/eval_m7_procedural_retopo.py
   ```
   코드에서 직접 단일 패킷을 조립할 때는 `total_head/retopo_m7/assemble_m7.py`의 `assemble_m7()`을, UE 5.9 라이브 검증만 별도 실행할 때는 `total_head/ue59_verify.py`의 `verify_head_in_ue59()`를 호출합니다.

## 테스트

```powershell
python -m pytest -q tests
```

ComfyUI 내장 `python_embeded\python.exe`는 `python312._pth` 설정으로 인해 `PYTHONPATH` 환경변수를 무시하므로, 내장 파이썬으로 테스트를 실행할 때는 `sys.path`에 패키지 루트를 명시 주입합니다.

```powershell
& "<COMFYUI_ROOT>\python_embeded\python.exe" -c `
  "import sys; sys.path[:0] = ['.', '../../packages/total-core', 'runs/m6_stage2_eval/test_deps']; import pytest; raise SystemExit(pytest.main(['-q', 'tests']))"
```

## 핵심 불변식 및 주의 사항

- **정준 좌표계 및 결합 소켓**: 모든 산출물은 Blender 정준 좌표(`+Z` 상단, `-Y` 정면, `+X` 해부학적 좌측, `[-1, 1]³`)를 따르며, `TotalBody` 결합용 가변 짝수 목 링(`N >= 8`, 기본 `16v`, `--neck-vertices` 지정)과 `SOCKET_Neck`/`SOCKET_Scalp` 정합을 유지해야 합니다.
- **파츠 분리 및 라이선스·품질 게이트**: 안구·속눈썹·구강·헤어를 피부와 단일 덩어리로 병합하지 않으며, 외부 헤어(`--hair-mode external_glb`)는 허용된 상용 라이선스를 `--hair-license`로 명시해야 합니다. 기본 도형 변형 대역 메시를 3D 검증이나 벤치마크 입력으로 사용하지 않습니다.
- **디렉터리 격리**: 보관된 선행 탐색 디렉터리(`research/character-topo`, `research/face-head`, `research/rig-graph-head`)는 읽기 전용으로 취급하며 모든 실험 데이터와 출력은 `data/raw/` 및 `runs/` 내부로 격리합니다.
