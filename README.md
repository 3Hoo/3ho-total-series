# 3ho-total-series

상용 게임(ZZZ급 아니메 NPR 및 스타일라이즈드 PBR) 투입을 위한 모듈러 3D 에셋 생성 엔진 및 전용 AI 모델 모노레포입니다. 멀티뷰 하이폴리 형상 복원(Stage 0–1)과 무마스터 절차적·크로스필드 리토폴로지(Stage 2), 분리 가동 파츠·자동 UV·베이킹·리깅(Stage 3)을 결합해 소켓 단위로 조립 가능한 에셋 번들을 생성합니다.

전체 파이프라인 구조와 런타임 흐름은 [시리즈 학습 청사진](docs/learn/index.html)에서, 핵심 설계 채택 배경과 트레이드오프는 [아키텍처 결정 기록](docs/decisions/INDEX.md)에서 확인합니다. 실제 생성된 `.blend`·`.glb`·텍스처 번들은 [TotalHead 산출물 쇼케이스](models/total-head/showcase/README.md), [TotalProp 산출물 쇼케이스](models/total-prop/showcase/README.md), [TotalBody 산출물 쇼케이스](models/total-body/showcase/README.md)에 수록되어 있으며, 개발 현황 및 전체 마일스톤은 [개발 Handoff 인덱스](docs/dev/INDEX.md)에서 관리합니다.

![TotalHead Zero-Master Proof Sheet](models/total-head/showcase/m7_zero_master_proof_sheet.png)
*Unreal Engine 5.9 D3D12 라이브 검증을 통과한 18채널 표정 · 3모드 분리 `Hair` · 100% 올쿼드 두상(`styleb_2eye`, `styleb_2eye_ext_hair`, `styleb_triclops_elf`, 2차 홀드아웃) 증명 시트 ([상세 번들 보기](models/total-head/showcase/README.md)).*

## 디렉터리 구성

| 경로 | 구분 | 역할 및 현재 상태 |
|---|---|---|
| [packages/total-core](packages/total-core/README.md) | 공용 코어 | 정준 좌표(`+Z` 위, `-Y` 정면)·가역 `[-1, 1]³` 정규화, 가변 짝수 목(`N >= 8`, 기본 `16v`)·`SOCKET_*` 계약, 범위별 상용 라이선스 게이트, Safe Rust `port-quadloom`, 관절 거싯·디스크 캡, `blender_voxel` 외피 정리, `K ∈ {3, 4}` 공용 LSCM UV 패키지 |
| [models/total-head](models/total-head/README.md) | 프로덕션 모듈 | **UE 5.9 검증 완료** — 무마스터 절차적 쿼드 띠 + `port-quadloom` 올쿼드 외피, 가변 N-안구·속눈썹·구강, `scalp` 3모드 분리 `Hair`, 18채널 표정 리그, 가변 짝수 목 소켓(`16v` 기본), 단일 CLI 및 UE 5.9 D3D12+MCP 검증 |
| [models/total-prop](models/total-prop/README.md) | 프로덕션 모듈 | **검증 완료** — 하드서피스(`moving_prop`)·유기체(`organic_prop`)·정적 LOD(`static_prop`) 소품 리토폴로지, 파츠 격리 Cycles PBR(`ORM` + glTF `occlusionTexture`), 강체/연성 리그 |
| [models/total-body](models/total-body/README.md) | 프로덕션 모듈 | **UE 5.9 검증 완료** — 클린룸 스컬프트 기반 가변 짝수 목(`16v`/`20v`/`24v`)·6쌍 관절 거싯·비웹핑 손발가락 올쿼드 바디, NPR/PBR 이중 베이킹, 54-본 UE5 65프레임 무충돌 리그, `TotalHead + TotalBody` 6/7파츠 전신 조립 & UE 5.9 D3D12+MCP 검증 |
| `research/` | 읽기 전용 보관 | 선행 탐색 기록 (`character-topo`, `face-head`, `rig-graph-head` — 공개 자산 감사 및 초기 실험 보존) |

## 사전 요구 사항

- Windows 11, NVIDIA GPU (`≥16 GB VRAM`), **Blender 5.2** (`C:\Program Files\Blender Foundation\Blender 5.2\blender.exe`), **Unreal Engine 5.9** (`C:\UE\UE_5.9`, 라이브 엔진 검증 시)
- Python 3.12 (`numpy`, `scipy`, `shapely`, `trimesh`, `open3d`, `pillow`, `zstandard`, `torch`, `pytest`)
- Rust 1.94+ (`cargo`) — 공용 포트 잠금 올쿼드 솔버(`packages/total-core/vendor/port_quadloom`) 빌드용

## 빠른 실행 및 검증

1. **공용 패키지 설치 및 Safe Rust 포트 잠금 솔버(`port-quadloom`) 빌드:**
   ```powershell
   python -m pip install -e packages/total-core --no-deps
   python -m pip install -e models/total-prop --no-deps
   python -m pip install -e models/total-body --no-deps
   cargo build --release --manifest-path packages/total-core/vendor/port_quadloom/Cargo.toml -p quadloom-cli
   ```

2. **`TotalHead` 단일 CLI 빌드, `TotalProp` E2E, `TotalBody` 전신 조립 + UE 5.9 라이브 검증 실행:**
   ```powershell
   python models/total-head/tools/build_head.py --packet-dir models/total-head/runs/m6_stage1_packets/styleb_anime_v3 --out models/total-head/runs/single_build --hair-mode auto_hairdeck --hair-image models/total-head/runs/m6_highpoly_mv_bench/inputs/vipe_1509_source_1024.png --verify-ue59
   python models/total-prop/tools/eval_total_prop_e2e.py
   python models/total-body/tools/eval_total_body_e2e.py
   ```

3. **전 모듈 통합 회귀·계약 테스트 스위트 실행:**
   ```powershell
   python -m pytest -q packages/total-core/tests models/total-prop/tests models/total-head/tests models/total-body/tests
   ```
   *(ComfyUI 내장 `python_embeded` 사용 시 `PYTHONPATH` 무시 우회 명령은 [models/total-head/README.md](models/total-head/README.md)를 참고합니다.)*

## 운영 불변식

- **소켓 및 파츠 분리**: 모든 모듈은 정준 좌표계(`+Z` 위, `-Y` 정면, `+X` 좌측)와 명시적 `owner/mate` 접합 소켓(가변 짝수 `neck` 링 `N >= 8` [기본 `16v`], `scalp`, `SOCKET_*`)을 준수하며, 눈·구강·헤어·의상·소품을 단일 메시로 합치지 않습니다.
- **품질 및 라이선스 방어선**: 기본 도형 변형 대역 메시를 3D 검증에 사용하지 않으며, 상용 활용이 확인된 `MIT` / `Apache-2.0` / `BSD` / 프로세스 격리 `GPL-3.0` 구성 요소만 프로덕션 경로에 편입합니다.
