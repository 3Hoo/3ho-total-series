# Relay Terrace · 수로 관측소

[CrossCode의 공식 플레이 스크린샷](https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/368340/ss_4a517a0780eaca5fa87c98ba5d1095812f415378.600x338.jpg)에서 내려다보는 인물, 발밑으로 읽히는 지형 높이, 청록 수면과 밝은 풀의 대비를 참고한다. 캐릭터·식생·기기는 자체 도안이다. 원작의 세밀한 묘사보다는 작은 화면의 명도 분리에 집중한 샘플이다.

- `style.png`: 1× 기준 시트. 호박색 헬멧, 옅은 칼라, 청록 작업복, 어두운 부츠. 머리 약 12×11px, 좌상단 조명. 환경은 피부·헬멧보다 채도를 낮추고 식생 끝과 단말기 화면에만 밝은 점을 둔다.
- `courier.aseprite`: 그림자/부츠/작업복/헬멧 레이어. `courier.png`는 **행=S,E,N,W / 열=idle, walk 1..4**. 셀 32×32, 피벗 (16,27), `courier.json`의 태그 범위는 **0 기반 양끝 포함**, 시간은 ms. 이동량은 런타임 소유.
- `tiles.png`: 16×16 셀, 4열. 행마다 풀·포장석·물·남쪽 석축 변형 4개. 범용 오토타일 세트가 아니다. `terrace.json`의 타일 ID는 좌상단부터 0 기반 행 우선. 소품 `xy`는 맵 기준 좌상단 픽셀이다.
- `relay.png`, `fern.png`: 투명 배경의 관측 단말기와 식생. `terrace.gif`는 12×8 타일 테스트 맵에서 네 방향을 순환하는 3× 정수 확대 프리뷰이며 `terrace.png`는 정지 미리보기다. 게임에서는 nearest 샘플링을 사용한다.
