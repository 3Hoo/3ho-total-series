# TotalProp

하드서피스 가동 소품(`moving_prop`), 연성/유기체 소품(`organic_prop`), 장착 무기·아이템(`item_weapon`), 정적 환경 소품·LOD(`static_prop`)를 로컬에서 무마스터 리토폴로지·파츠 격리 Cycles PBR 베이킹·리깅·`.blend`/`.glb` 출고까지 완결하는 모듈입니다. 공용 기하·소켓·Safe Rust `port-quadloom`·LSCM UV 코어는 [packages/total-core](../../packages/total-core/README.md)를 소비하며, 전체 시리즈 명세와 마일스톤은 [개발 Handoff](../../docs/dev/total-series-roadmap/handoff.md)에서 확인합니다.

![TotalProp E2E Proof Sheet](showcase/total_prop_proof_sheet.png)
*CC0 실사 하이폴리 3종(`jrpg_chest`, `barramundi`, `rock_07`) E2E 검증 결과 ([출고 번들 보기](showcase/README.md)).*

## 사전 요구 사항

- Windows 11, **Blender 5.2** (`C:\Program Files\Blender Foundation\Blender 5.2\blender.exe`)
- Python 3.12 (`total-core`, `numpy`, `scipy`, `shapely`, `trimesh`, `open3d`, `pillow`; 기본 외피 정리 백엔드는 프로세스 격리 `blender_voxel`이며 `meshlib`은 `--allow-meshlib` 옵트인 시에만 필요)
- 컴파일된 `packages/total-core/vendor/port_quadloom/target/release/quadloom.exe`

## 설치 및 실행

```powershell
python -m pip install -e packages/total-core --no-deps
python -m pip install -e models/total-prop --no-deps
```

1. **단일 소품 E2E 빌드 (`tools/build_prop.py`, `--license` 필수 명시)**:
   ```powershell
   python models/total-prop/tools/build_prop.py `
     --case-id jrpg_chest --profile moving_prop --license CC0-1.0 `
     --source D:\3ho-blender-extensions-refs\smart-mesh-highpoly\models\jrpg_chest\jrpg_chest.blend `
     --out models/total-prop/runs/jrpg_chest
   ```

2. **CC0 3종 벤치마크 E2E 평가 및 `showcase/` 패키징 (`tools/eval_total_prop_e2e.py`)**:
   ```powershell
   python models/total-prop/tools/eval_total_prop_e2e.py
   ```

## 테스트

```powershell
python -m pytest -q models/total-prop/tests
```

ComfyUI 내장 `python_embeded\python.exe` 실행 시 `sys.path`에 `models/total-head/runs/m6_stage2_eval/test_deps`를 주입해 실행합니다.

## 핵심 불변식 및 주의 사항

- **파츠 분리 및 격리 베이킹**: 경첩·걸쇠·손잡이·인레이 파츠를 단일 메시로 병합하지 않으며, Cycles High→Low 베이킹은 파츠별 가시성 격리 및 멀티 머티리얼 슬롯 인플레이스 교체로 타 파츠 간 AO 흑화를 차단하고 `prop.glb`에 `ORM.png` 기반 `occlusionTexture` 및 `metallicRoughnessTexture`를 함께 연결합니다.
- **상용 라이선스 게이트**: 외피 정리 기본 백엔드는 프로세스 격리 `blender_voxel`(`MeshLib`은 `--allow-meshlib` 명시 확인 시에만 허용)이며, `--license` 미지정 입력과 ComfyUI `UltraTex`의 `FLUX.2 Klein base 9B` 생성 분기는 기본 차단합니다.
- **충돌 및 엔진 상태**: 모든 스켈레탈 소품은 원점 `(0, 0, 0)` 무웨이트 단일 `root` 본과 `clash_check.py --step 1` 0건을 유지하며, Unreal 실에디터 임포트 검증 전에는 `bindings.json`의 `engine_status="pending"`을 유지합니다.
