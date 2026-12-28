# 고정 시점의 원화 대조

[OpenCV 비교 예시](reference_diff.py)는 동일 크기·채널의 8비트 sRGB PNG 두 장을 원본 좌표로 비교한다. 정렬된 영상 프레임에도 쓸 수 있다. 영상 전체의 시간차·궤적은 별도 측정한다.

```powershell
uv run --no-project --with numpy --with opencv-python-headless python skills/shared/reference_diff.py reference.png candidate.png --out review/front
```

- **출력**: 새 폴더에 `metrics.json`과 `diff.png`를 쓴다. `null`은 측정 불가이며 실행 성공은 품질 판정이 아니다.
- **색과 윤곽**: RGB는 전체, RGBA는 양쪽 알파가 128 이상인 공통 전경에서 색차 ΔE76을 어두운색부터 노랑까지 표시한다. RGBA는 초과(빨강)·부족(청록)·IoU·양방향 윤곽 거리(px)도 측정한다.
- **알파 주의**: 불투명 배경에서는 별도 전경 마스크로 알파를 구성한다. 발광 등 데이터 채널을 불투명도로 해석하지 않는다. 반투명 효과는 이진 윤곽 외에 알파와 배경 합성 결과도 비교한다.
- `--region mask.png`로 같은 크기의 흑백 단일 채널 마스크(흰색=측정)를 지정할 수 있다. 원본 전체도 별도로 비교한다. [시각 비교 시트](review_sheet.py)는 설명용이며 축소된 시트에서 오차를 재지 않는다.
