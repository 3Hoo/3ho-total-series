# total-core

`3ho-total-series` 모노레포의 모듈(`TotalHead`, `TotalBody`, `TotalCloth`, `TotalProp`)이 공유하는 정준 좌표계(`+Z` 위, `-Y` 정면, `+X` 해부학적 좌측, `[-1, 1]³`), 접합 소켓(`neck` 16정점 등), 출고 상태(`preview | review_required | rejected | verified`) 계약을 정의하며 범용 포트 잠금 올쿼드·UV 브리지를 수용하는 공용 패키지입니다.

시리즈 전체 로드맵과 본 패키지로 승격 예정인 프리미티브 목록은 [루트 Handoff](../../docs/dev/total-series-roadmap/handoff.md)와 [구현 명세](../../docs/dev/total-series-roadmap/implementation-spec.md)에서 확인합니다.

## 설치 및 확인

```powershell
python -m pip install -e packages/total-core --no-deps
python -c "import total_core; print(total_core.NECK_SOCKET_VERTEX_COUNT, total_core.ASSET_STATUSES)"
```
