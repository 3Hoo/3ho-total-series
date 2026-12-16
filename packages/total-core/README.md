# total-core

`3ho-total-series` 모노레포의 모든 3D 모듈(`TotalHead`, `TotalProp`, `TotalBody`, `TotalCloth`)이 공유하는 정준 좌표계(`+Z` 위, `-Y` 정면, `+X` 해부학적 좌측)·가역 `[-1, 1]³` 정규화 메타데이터, 가변 짝수 접합 소켓(`neck` `N >= 8`, 기본 `16v`·`SOCKET_*`), 범위별 상용 라이선스 게이트, 프로세스 격리 Safe Rust `port-quadloom` 솔버, 관절 다이아몬드 거싯·올쿼드 디스크 캡·소켓 칼라, 헤드리스 Blender `blender_voxel` 외피 정리·크리즈 베벨, 그리고 쿼드·삼각형(`K ∈ {3, 4}`) 공용 LSCM UV 언랩/패킹을 제공하는 공용 패키지입니다.

시리즈 전체 마일스톤과 설계 근거는 [루트 Handoff](../../docs/dev/total-series-roadmap/handoff.md)와 [구현 명세](../../docs/dev/total-series-roadmap/implementation-spec.md)에서 확인합니다.

## 설치 및 검증

```powershell
python -m pip install -e packages/total-core --no-deps
cargo build --release --manifest-path packages/total-core/vendor/port_quadloom/Cargo.toml -p quadloom-cli
python -m pytest -q packages/total-core/tests
```
