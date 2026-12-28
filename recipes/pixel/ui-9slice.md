# UI 및 9-Slice 패널 제작 가이드

대화창·인벤토리 프레임·버튼·게이지 등 가변 UI는 늘린 고정 PNG가 아니라 **1× 크롭 마스터 PNG + 정수 슬라이스·콘텐츠 여백 매니페스트(`*.9slice.json`)**로 납품한다.

## 규격과 상태 설계
마스터 크기, 9-Slice 절단 경계(`border: L, T, R, B` 정수 px), 텍스트 안전 여백(`content: L, T, R, B` 정수 px — 장식 띠 안쪽 여백을 포함한 별도 영역)을 구분해 확정한다. 상태(`normal`/`focused`/`pressed`/`disabled`)와 외곽선(`black`/`tinted`/`lineless`)이 바뀌어도 `bounds`·`border`·`content`는 동일하게 고정해야 전환 시 문구가 흔들리지 않는다.

## 채움 방식과 제작 주의
- **코너 장식 수납**: 리벳·필리그리 등 모서리 장식은 네 코너 안에 완전히 넣어 확장 구간에 걸치지 않게 한다.
- **디더·무늬는 `mode="repeat"` 필수**: `scale`은 단색이나 단방향 평면에만 쓴다. Bayer 디더나 패턴 패널을 `scale`로 늘리면 1×1 도트가 긴 막대로 깨지므로 `mode="repeat"`를 쓰고, 중앙 크기(`W-L-R`, `H-T-B`)를 반복 주기의 정수배로 맞춘다.
- **크롭 마스터와 원본 동기**: `bake_9slice_bundle`로 순수 마스터(`bounds: [0, 0, w, h]`)와 정규화 UMG 마진(`L/w, T/h, R/w, B/h`)을 굽고, `.aseprite` 원본에도 9-Patch 슬라이스 센터·피벗을 보존한다.

## 검수와 실패 복구
`check_hd2d`(`check_9slice_bundle`)로 하드 알파·UMG 마진과 최소·원본·홀수·광폭·세로형 5종 확장 시 4코너 0px 일치를 검증하고, 1배율에서 상태 변주와 비트맵 폰트 문구가 `content` 안에 들어오는지 확인한다. 확장 시 패턴이 끊기면 중앙 크기를 주기의 정수배로 조정하고, 코너 장식이 늘어나면 `border`를 넓혀 수납한다. Pixel Composer `Node_9Slice`를 쓸 때만 [Pixel Composer 9-Slice 어댑터](../../skills/total-pixel/pixel-composer/references/ui-9slice.md)를 본다.
