# TotalHead Direct · 치열 조립과 구강 접촉

[로컬 추론 ZIP](../runs/direct/dental/TotalHead_local.zip) · [Blender 7종과 검수 기록](../runs/direct/dental/TotalHead_dental_review.zip) · [턱 열기와 치열 비교](../runs/direct/dental/review.html)

## 실행

로컬 추론 ZIP에 6종 비율·기준점 모델, Vincent 기반 제어망과 가중치, 치아와 루프 정책, 추론 코드가 들어 있다. DINOv2 인코더와 Blender는 별도로 필요하다. 이 PC에서 검증한 환경은 Python 3.12, NumPy, SciPy, Pillow, Blender 5.2다. ZIP을 풀고 아래 명령을 실행한다. 저장소에서도 동일하게 실행한다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --dental
~~~

다른 PC에서는 Python 실행 파일을 `$py`에 지정하거나 `python`을 쓴다. `BLENDER_EXE` 또는 `--blender`에 Blender 실행 파일을 지정할 수 있다. `TOTALHEAD_DINO_ROOT` 아래에 `checkpoints/dinov2_vitl14_reg4_pretrain.pth`가 있어야 한다. 인코더 해시와 출처는 README.txt와 CREDITS.txt에 있다. 원본 자료와 평가 이미지는 실행 ZIP에 넣지 않았다. 출력은 `runs/direct/parts/input` 아래에 저장한다. 재실행할 때는 새 `--out` 폴더를 지정한다.

연결본은 head.blend, 17개 오브젝트로 분리한 버전은 parts.blend다. 치아는 윗니와 아랫니 두 오브젝트이며 각 안에 서로 연결되지 않은 16개 치아가 있다. Blender Scene의 Custom Properties에서 JawOpen, Smile_L, Smile_R 등을 조절한다. 숨겨진 Rig.Welded는 원래 피부 법선을 전달하므로 유지한다. 색은 파츠 식별용이다. 비교 페이지는 작가의 기존 Vincent 재질을 사용한다.

[독립 압축 해제 시험](../runs/direct/dental/isolated.json)에서 Ellie 정면 입력으로 추론과 Blender 저장, 재개방 검사를 실행했다. 기존 패치 캐시 경로와 면 연결이 일치하고 12개 제어 상태의 최대 좌표 차이는 0.00000176 이하였다.

## 설계와 학습

[이전 얼굴 기준점 모델](direct_landmarks.md)은 구강을 변형하면서 치열에는 평균 이동량만 적용했다. 그 결과 잇몸과 치아 사이에 틈이 생기거나 치아 끝이 구강 안쪽을 뚫었다. [원본 Vincent v1](https://studio.blender.org/characters/vincent/v1/)의 각 치아는 뿌리 경계가 8개 정점으로 열린 구조다. 원본 중립 상태부터 뿌리가 구강에 묻혀 있다. 이를 구별하기 위해 열린 경계에서 몇 개의 에지를 지나야 각 면에 도달하는지 계산했다. 아래의 뿌리와 끝 구분은 이 메시를 위한 측정 기준이다.

1. [조립 코드](../total_head/direct/dentition.py)는 구강과 치아에 같은 공간 변형을 적용한 뒤, 치열별로 이웃하는 15쌍의 맞닿는 면을 조정한다. 각 치열 내의 120쌍과 위아래 256쌍을 분리 축으로 확인한다. 상하 교합은 위치에 따라 다른 축을 쓴다. 한 쌍에는 12개 제어 상태에 공통인 축을 사용하므로 제어 상태의 볼록 결합에서도 그 축의 간격이 유지된다. 여러 표정을 가산할 때에는 별도의 검사가 필요하다.
2. 뿌리의 이동을 원본 중립·턱 열기·좌우 미소에서 관측한 거리로 가중해 구강 안쪽에 전달한다. 혀끝은 아래 앞니의 위치에 맞춰 조정한다. 입술 안쪽 띠와 치아 끝의 투영이 겹치면 국소적인 깊이 차를 구해 필요한 부분만 보정한다. 입술과 치아의 충돌을 다룬 [Phace 논문](https://doi.org/10.1145/3072959.3073664)을 참고했다. 변형 후 모든 제어 상태의 면 방향, 정준 범위와 치열 쌍별 분리 조건을 확인한다.
3. [학습 함수](../tools/direct_dental_train.py)는 치열의 폭·높이·간격 등 12개 입력으로 치아 압축 한도, 이웃 치아 조정 폭, 잇몸 전달 강도의 조합 12개 중 하나를 선택한다. 기존 Vincent 학습 설정 26개에서 중립·턱 열기·좌우 미소를 Blender BVH로 검사해 행동별 보상을 계산했다. 탈락 조건은 치아 사이의 교차, 구강 접촉을 잃은 치아, 면 방향 오류다. 먼 쪽 치면의 구강 접촉, 혀와 입술의 교차, 늘어난 피부 자체 교차, 큰 이동에 불이익을 준다.
4. 최고 보상 행동으로 지도학습 120회 후 정책에서 매번 8개 행동을 뽑아 나머지 7개의 평균을 기준으로 RLOO 400회를 실행했다. 실제 측정한 보상 표를 재사용했다. [학습 기록](../runs/direct/dental/learning.json)의 검증 평균 보상은 지도학습 –0.718103, 강화학습 후 –0.717999, 학습 집합에서 선택한 고정 행동 –0.714336이다. 높을수록 좋다. 개발용 12개 중 7개는 보정 전부터 면 방향 검사를 통과하지 못해 제외했다. 검증 5개에서 **고정 행동이 가장 좋았다**. 아래 결과는 전체 조립 방식의 효과이며 강화학습만의 개선으로 볼 수 없다. 치아 정책을 탑재한 새 버전은 실험용으로 선택한다.

## 검증 결과와 한계

[동일 7명 비교](../runs/direct/dental/comparison.json)는 인물당 중립과 11개 제어 각각 25·50·75·100%를 검사했다. [확대 검사](../runs/direct/dental/stress.json)는 65장 각각에 위 45가지와 턱 열기·좌우 미소를 조합한 4가지를 적용했다. 65장은 기존 교정 5명 15장, 미학습 작가 2명 14장, 원래 리그의 제외 설정 36장이다. 같은 인물과 면 쌍이 여러 상태에서 반복 집계된다.

| 항목 | 기존 315상태 | 보정 315상태 | 보정 3,185상태 |
| --- | ---: | ---: | ---: |
| 같은 치열 내 다른 치아 사이 | 198,735 | 0 | 0 |
| 위아래 치열 사이 | 0 | 0 | 0 |
| 치아와 혀 | 5,011 | 0 | 0 |
| 치아와 입술 | 717 | 0 | 0 |
| 구강 접촉을 잃은 치아 수 | 376 | 0 | 0 |
| 뿌리에서 두 줄 이상 떨어진 치면과 구강 | 93,462 | 10,690 | 102,606 |
| 그중 세 줄 이상 떨어진 치면과 구강 | 37,912 | 0 | 0 |

위아래 치열 사이는 삼각형 쌍, 그 밖의 교차는 원래 면 쌍 기준이다. 외곽 두 줄 이상에서 남은 교차는 두 번째 줄에 집중됐다. 뿌리 부착을 유지했는지는 구강 면과의 접촉 유무로 확인했으며 해부학적 적합성을 보장하지 않는다. 이 검사는 제어망을 대상으로 한다. 표시용 세분화와 모든 복합 표정에서의 무관통은 입증되지 않았다. 피부 자체 교차는 7명 315상태에서 35,604건에서 31,010건으로 감소했다.

인물별 전 시점 제외 모델의 8개 기준점 평균 오차는 5.01%였다. 기존 교정 15장에서는 피부 P95 16.73%, 눈 중심 9.10%다. 12장은 여전히 목표보다 원래 리그 평균에 가깝다. 머리와 코의 개인차, 시선, 눈꺼풀 접촉, 피부 자체 교차, 헤어 및 텍스처 예측이 미해결이다. 모델 입력에서 기대한 작가 수준의 독립적인 캐릭터 복원과 상용 게임 납품은 아직 달성하지 못했다.

## 재현

원작 검수와 6종 비율 학습을 마친 기존 폴더에서 실행한다. 원본 자료와 학습 캐시를 보유한 작업용 명령이며 실행 ZIP에는 훈련 자료가 없다.

~~~powershell
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_dental_train.py
& $py tools/direct.py dentition
& $py tools/direct.py audit_fiducials --dental
$dirs = @("runs/direct/dental/without_sam/unseen", "runs/direct/dental/without_inspector/unseen")
foreach ($id in "ellie","jay","phil","rex","victoria") {
    $dirs += "runs/direct/dental/six/$($id)_front"
}
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_dental_compare.py -- @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_dental_compare.py -- --stress
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_parts.py -- --preview @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_contact_regions.py -- @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_landmark_contacts.py -- @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_vincent_look.py -- --align-iris $dirs[0] $dirs[1]
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_dental_view.py -- $dirs[0] $dirs[1]
& $py tools/direct_dental_report.py
& $py tools/direct_dental_bundle.py
~~~

비교 렌더에는 이전 두 인물의 aligned.blend도 필요하다. 기존 학습 결과가 있으면 학습 명령 끝에 `-- --cached`를 붙여 보상 표를 다시 사용할 수 있다. 이 단계는 로컬 CPU와 Blender에서 실행했다. H100 대여는 하지 않았다.
