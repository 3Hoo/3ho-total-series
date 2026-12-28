# 이펙트 (스킬 VFX) · Pixel Composer

[제작 기준](../../../../recipes/pixel/vfx.md)에 맞춰 Pixel Composer를 선택했을 때만 사용한다. 노드명·포트는 [설치본](../README.md)에서 확인한다.

- **레이어:** 파티클 층(`Node_Particle`)과 도형 층(`Node_Shape`)을 BG 입력으로 차례로 쌓는다. 파티클은 74번, 도형은 1=2와 46번 입력이다.

- **출력 꼬리** (그래프의 마지막 처리 순서):
  - 일러스트: Bloom → Level(알파 4% 미만 자르기) → 시트와 GIF
  - 픽셀: Threshold(알파) → Alpha_Grey 마스크 → 팔레트 Posterize → De-Stray → 시트(2프레임마다 1장)와 GIF
- **불·연기 형태가 필요하면:** `Node_MK_Flame`, `Node_MK_Smoke`를 먼저 시험해 본다. 둘 다 흑백으로 나오므로 `Node_Colorize`로 색을 입힌다.

## 검사
```
check_sheet(sheet, "pixel", frame_w, frame_h, frames=N, ground_y=G,
            peak_height=[lo, hi], peak_window=[f0, f1], edges=True)
```
- 이펙트 규칙은 인터뷰에서 정한 수치로 넣는다.

- 파티클 시드가 고정되지 않아, 다시 빌드할 때마다 최고 높이가 몇 px씩 달라진다. 빌드할 때마다 다시 검사한다.

## 흔한 실패
- 요청에 없는 층을 덧붙임(화면 번쩍임, 잔류 효과 등). 넣기 전에 먼저 제안한다.
- 파티클이 한 덩어리로 떠오르거나 가장자리에 닿음. 속도와 방향 범위를 조정한다.
- 픽셀 버전 외곽에 어두운 점선이 생김. `pitfalls.md`의 Threshold 항목을 본다.
