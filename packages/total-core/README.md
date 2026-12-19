# total-core

스테이지별 패키지에서 공유하는 GLB 로더, 정준 좌표계(`+Z` 위, `-Y` 정면, `+X` 해부학적 좌측)·가역 `[-1, 1]³` 정규화 메타데이터, 가변 짝수 접합 소켓(`neck` `N >= 8`, 기본 `16v`·`SOCKET_*`), 범위별 상용 라이선스 게이트, 프로세스 격리 Safe Rust `port-quadloom` 솔버, 관절 다이아몬드 거싯·올쿼드 디스크 캡·소켓 칼라, 헤드리스 Blender `blender_voxel` 외피 정리·크리즈 베벨, 그리고 쿼드·삼각형(`K ∈ {3, 4}`) 공용 LSCM UV 언랩/패킹을 제공하는 공용 패키지입니다.

시리즈 전체 마일스톤과 설계 근거는 [루트 Handoff](../../docs/dev/total-series-roadmap/handoff.md)와 [구현 명세](../../docs/dev/total-series-roadmap/implementation-spec.md)에서 확인합니다.

## 단독 GLB 읽기

`total_core.load_glb(path, coordinates="blender")`는 기본 자세를 미터 단위로 반환합니다. `coordinates="gltf"`는 원본 축을 유지합니다. `scene.select(slots=["ArmorPlate"])`로 해당 재질을 공유하는 모든 표면을 얻습니다. 동명 재질은 인덱스로 선택합니다. 분리된 심을 용접하지 않으며, 무텍스처·다중 슬롯·복수 UV를 지원합니다. 삼각형 이외의 프리미티브, 기본 메시가 참조하는 희소 접근자(sparse accessor), 필수 확장과 0이 아닌 기본 모프 가중치는 지원하지 않습니다.

## 설치 및 검증

Python 3.12, Rust 1.94 이상을 준비합니다. Windows에서는 MSVC 빌드 도구가 필요합니다. Maturin이 설치 중 네이티브 확장을 빌드합니다. 전체 회귀에는 사용권을 확인한 원본 검증 데이터도 필요합니다.

```powershell
python -m pip install -e packages/total-core pytest trimesh open3d
cargo build --release --manifest-path packages/total-core/vendor/port_quadloom/Cargo.toml -p quadloom-cli
python -m pytest -q packages/total-core/tests
```
