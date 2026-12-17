# TotalHead Direct · 눈꼬리와 속눈썹 조립

[입력 4개와 시점별 비교](../runs/direct/canthus/review.html) · [로컬 실행 ZIP](../runs/direct/dental/TotalHead_canthus.zip) · [Blender 파일 8개와 검사 기록](../runs/direct/dental/TotalHead_canthus_review.zip)

## 이미지 한 장에서 실행

실행 ZIP을 푼 폴더나 저장소의 models/total-head에서 실행한다. Python 3.12와 NumPy, SciPy, Pillow, Blender 5.2를 사용했다. $py와 $bl은 각 실행 파일의 경로다. 외부 DINOv2 가중치 파일은 TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth에 둔다. 해시는 실행 ZIP의 README.txt에 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --canthus --blender $bl --out runs/direct/canthus_result
~~~

정면 또는 약한 사선에서 눈과 입이 보이는 얼굴 이미지를 권한다. 새 출력 경로를 사용한다. runs/direct/canthus_result/input의 head.blend는 피부가 연결된 리그이고 parts.blend는 23개 편집 부위가 있다. 눈꺼풀 상하, 위아래 속눈썹, 흰자, 홍채, 하이라이트, 눈썹, 위아래 입술, 구강 내벽, 치열과 혀를 구분한다. 분리본의 숨긴 Rig.Welded는 법선 전달에 사용한다. Scene Custom Properties에 표정 제어 11개가 있다. 각 값은 0~1이다. 목 아래 경계는 몸체 연결용으로 열려 있다.

## 모델과 조립

[얼굴과 다층 눈](direct_anime.md), [뒤통수 형상과 루프 선택](direct_cranial.md), [입과 치열](direct_oral.md), [윤곽](direct_contour.md), [얼굴 단면](direct_profile.md), [눈의 노출 크기와 기울기](direct_aperture.md)를 이어서 사용한다. DINOv2의 이미지 특징으로 형상을 예측하고 제작자가 만든 기준 토폴로지에 적용한다. 뒤통수는 지도학습 뒤 RLOO로 학습한 루프 선택 정책을 쓴다. 이번 단계는 학습된 예측에 기하 제약을 적용한다. 추가 가중치 학습이나 H100 대여는 없었다. 임의의 연결 구조를 처음부터 생성하는 능력은 검증하지 않았다.

- [흰자 경계](../total_head/direct/canthus.py)는 60° 회전 시 먼 쪽 눈의 안쪽이 비지 않도록 한쪽당 11개 정점의 깊이를 조정한다. 8개 눈 감기 값과 9개 시선에서 피부·홍채와의 깊이 순서, 면 방향 및 내부 겹침에 제약을 둔다.
- [윗속눈썹](../total_head/direct/lash_roots.py)은 한쪽씩 다섯 가닥의 열린 뿌리를 띠에 연결한다. 각 연결부는 쿼드 3개와 삼각형 1개다. 접히는 끝부분은 대각선을 복구했다. 뿌리 주변 세 줄에 걸쳐 변형을 전달하고 자유 길이에 0.76을 곱했다. 오른쪽 하이라이트 일부를 정면 방향으로 0.00012 옮겼다. 연결본 Lash.L과 Lash.R의 Root.01~05를 선택하면 편집할 수 있다.
- [아래 눈꺼풀](../total_head/direct/lid_margin.py)은 양쪽에 각 9개 정점과 10개 면을 추가했다. 흰자·홍채·하이라이트까지의 여유에 따라 두께를 바꾸고 눈을 감는 키에 별도 깊이를 지정한다. Skin의 Margin.L과 Margin.R이 안쪽 정점이다. 새 UV는 Komachi 기준 눈꺼풀 호의 길이를 따라 UDIM 1002에 고정했다.
- [연속 구간 검사](../total_head/direct/oral_bound.py)는 선형 키 변형의 공통 이동량을 빼고 같은 평면의 삼각형을 구별하는 축을 추가했다. [48개 결과](../runs/direct/canthus/audit.json)에서 윗속눈썹과 흰자 각각의 내부, 오른쪽 하이라이트 중 두 조각 사이, 새 두께 면과 피부·흰자 사이에 미해결 구간이 없었다. 정점을 공유하는 면 쌍은 제외했다. 다른 조합과 세분화 이후까지 보증하지 않는다.

## 측정 결과와 한계

이전 단계의 51개 입력 중 승인된 48개에 적용했다. Komachi ±64°와 gabby_243은 앞 단계에서 거부됐다. 네 캐릭터의 여러 시점과 설정을 반복 측정했다. 검수 중 이 사례를 보면서 조정했으므로 독립적인 일반화 시험으로 해석할 수 없다.

|눈높이 좌우 회전|이전 누적 픽셀|수정 누적 픽셀|수정 후 화면당 최대|
|---|---:|---:|---:|
|35°|0|0|0|
|45°|2,291|0|0|
|50°|6,460|0|0|
|55°|15,001|53|9|
|60°|16,920|297|43|

[1024×1024 검사](../runs/direct/canthus/sweep.json)는 눈꺼풀 투영 영역에 피부 뒷면이 드러난 픽셀을 센다. 각 행은 48개 입력 × 양방향 × 눈 감기 0·0.5·1이다. 정면과 수직 기울기 ±10°까지 모두 포함한 4,752화면에서 검출 화면 수는 1,912개에서 324개로 줄었다. 수직 기울기가 있으면 35°에서도 일부 드러났다. [512×512 검사](../runs/direct/canthus/visibility.json)에서 정면과 좌우 25°로 눈을 감았을 때 열린 눈 대비 남은 노출은 최대 0.129%였다.

[정면 눈 윤곽 IoU](../runs/direct/canthus/metrics.json)는 눈 중심과 간격을 맞춘 뒤 원본과 출력의 노출 영역을 비교한다. 48개 단순 평균은 72.54%에서 70.98%로 하락했다. 47개에서 낮아졌고 한 개에서 높아졌다. 속눈썹에 가리는 비율은 평균 21.27%에서 19.88%로 줄었다. 연결 상태를 유지하면서 눈매를 복원하는 과제가 남았다.

|계보|입력|이전 IoU|수정 IoU|
|---|---:|---:|---:|
|Blender-chan|3|83.09%|82.27%|
|Inspector|7|80.07%|79.26%|
|Gabby|31|65.00%|63.85%|
|Komachi|7|93.87%|89.44%|

- Blender에서 [일반 표정 4,848상태](../runs/direct/canthus/eyes_regular.json)와 [대각선 시선 1,536상태](../runs/direct/canthus/eyes.json)를 검사했다. 기존 상태당 윗속눈썹 내부 96쌍과 하이라이트 내부 4쌍의 교차가 사라졌다. 검사한 눈 파츠 사이와 피부 사이 교차도 0이었다. [구강과 피부](../runs/direct/canthus/after.json) 4,848상태에서도 검사 항목에 이상이 없었다.
- [새 눈꺼풀 두께 면 검사](../runs/direct/canthus/grid.json)에서 65단계 눈 감기와 가로·세로 7단계 시선의 조합으로 홍채와 하이라이트 교차를 확인했다. 48개 입력 총 152,880개 조합에서 0건이다. 고정 흰자는 눈 감기만 바꿔 검사했다.
- [Blender-chan 독립 실행](../runs/direct/canthus/isolated.json)에서 검수본과 좌표 차이는 최대 6.56×10⁻⁷ 이하였다. [Gabby 재현](../runs/direct/canthus/replication.json)은 원본 이미지로 ZIP과 저장소에서 각각 추론한 결과가 일치했다. 저장된 특징을 쓴 검수본과는 최대 0.001670 차이가 났다. 두 입력 모두 면, 코너 UV, 눈꺼풀 배열은 일치했다.
- 연결본 네 개의 표정 키, 면, 코너 UV를 저장 후 재확인했다. 분리본 네 개 각각 76상태에서 측정한 경계 틈과 법선 차이는 0이었다. 삼각형 환산 13,376~13,488개다. 헤어와 입력 색상은 생성하지 않는다. 비교 렌더의 눈 색상은 Komachi 원작 맵이며 피부는 검수용 재질이다. 기준 원본의 각진 눈매와 얼굴형이 강하게 남는다. 상용 납품 기준은 아직 충족하지 못했다.

## 저장소에서 재현

[이전 단계](direct_aperture.md)의 특징 캐시와 평가 파일, 원본, 네 개의 예시 리그를 준비한 환경에서 실행한다. 평가용 Numba와 OpenCV가 필요하다. 실행 ZIP에는 평가용 원본이 포함되지 않는다.

~~~powershell
& $py tools/direct.py canthus_audit
$dirs = 'inspector_0','amarillo_front','gabby_230','source_0' | ForEach-Object { "runs/direct/canthus/$_" }
$opts = '-b','--factory-startup','--disable-autoexec','--python-exit-code','1'
& $bl @opts -P tools/direct_blend.py -- @dirs
& $bl @opts -P tools/direct_parts.py -- --preview @dirs
& $bl @opts -P tools/direct_canthus_views.py -- @dirs
& $bl @opts -P tools/direct_oral_contacts.py -- --canthus
& $bl @opts -P tools/direct_oral_contacts.py -- --canthus --eyes
& $bl @opts -P tools/direct_oral_contacts.py -- --canthus --eyes --regular
& $bl @opts -P tools/direct_canthus_motion.py
& $py tools/direct_canthus_metrics.py
& $py tools/direct_canthus_sweep.py
& $py tools/direct_ocular_visibility.py --canthus
& $py tools/direct_anime_bundle.py --canthus --verify
& $py tools/direct_profile_replay.py --canthus
& $bl @opts -P tools/direct_oral_contacts.py -- --canthus --cold
& $bl @opts -P tools/direct_oral_contacts.py -- --canthus --cold --replication
& $py tools/direct_canthus_report.py
~~~
