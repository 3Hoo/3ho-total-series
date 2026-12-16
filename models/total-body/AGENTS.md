# TotalBody (`models/total-body`)

## 역할 및 불변식
- 상용 게임(ZZZ급) 납품 기준의 무마스터 올쿼드 바디(`Body`)와 `TotalHead + TotalBody` 7파츠 분리 전신 조립 산출물(`.blend`, `.glb`, `asset.json`, `bindings.json`)을 생성한다.
- **무마스터 & 모듈 격리**: 소스 메시의 쿼드 연결망·UV·버텍스 그룹·쉐이프키 재사용 `0%`를 강제하며, `total_head` 또는 `total_prop`을 직접 import하지 않고 `total_core`만 소비한다(전신 조립은 디스크 출고 매니페스트·`.blend`/`.glb` 경계로만 결합한다).
- **가변 짝수 소켓 규약**: 기본 인간형 목 소켓은 `16`정점(`NECK_SOCKET_VERTEX_COUNT = 16`)을 유지하되 임의 짝수 `N >= 8`(`16v`, `20v`, `24v` 등) 및 사지 관절 링 해상도를 모두 지원한다.
- **파츠 분리 & 54-본 UE5 스키닝**: `Body`는 `Head.Skin`·안구·속눈썹·구강·헤어와 절대 병합하지 않는다. 원점 `(0, 0, 0)` 무웨이트 단일 `root` 본, `scale == (1, 1, 1)`, 목 소켓 `neck_01 = 1.0` 고정, 전 프레임 비인접 자기교차 `0`건과 `clash_check.py` `0`건을 충족해야 한다.
- **상용 라이선스 & 품질 하한**: 기본 도형 변형 대역 메시 금지(테스트 포함). 모든 입력 소스는 `total_core.sockets.validate_license_gate` 통과가 필수이며 `allow_meshlib=False`를 기본값으로 둔다.
