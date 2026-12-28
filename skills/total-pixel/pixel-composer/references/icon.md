# 아이템 아이콘 · Pixel Composer

[제작 기준](../../../../recipes/pixel/icon.md)에 맞춰 Pixel Composer를 선택했을 때만 사용한다. 노드명·포트는 [설치본](../README.md)에서 확인한다.

- **실루엣 먼저.**
  - `Node_Shape`(Full Image 모드에서 점 좌표를 픽셀로)나 `Node_Shape_Polygon`으로 큰 덩어리를 2~4개 만든다.

- 입체 형태는 `Node_Normal_Light`나 3D 기본 도형 렌더로 명암을 얻은 뒤 팔레트로 고정할 수도 있다(⚠️ 미검증).
- **외곽선:** `Node_Outline`(✅). 너비 1, 안티앨리어싱 끔(6=False). 색은 세트 규칙을 따른다.
- **색 고정:** 마지막에 팔레트 `Node_Posterize`(2=True, 1=팔레트)를 둔다. 알파가 있는 그림이면 Alpha_Grey 마스크를 쓴다(`pitfalls.md`).

## 검사
```
check_sheet(icon, "pixel", max_colors=<세트 기준>)
```
