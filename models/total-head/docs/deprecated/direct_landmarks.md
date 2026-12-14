# TotalHead Direct · 얼굴 기준점과 입술 접촉

[보정 전후 비교](../runs/direct/landmarks/oral/review.html) · [Blender 7종과 측정 기록](../runs/direct/landmarks/oral/TotalHead_landmarks.zip) · [6종 학습 결과](../runs/direct/landmarks/oral/six/anatomy.npz)

## 현재 판정

두 캐릭터의 입술 위치, 눈 간격과 깊이가 개선됐다. 입꼬리는 중립에서도 웃는 모양이 남고 눈과 코, 턱의 생김새가 원본 리그에 가깝다. 헤어와 가려진 영역 복원, 텍스처 예측, 임의 캐릭터의 고유 토폴로지, 완전한 무관통 표정은 미해결이다. 평가용 작가 렌더 외의 실제 컨셉 일러스트로 일반화하는지도 확인해야 한다.

[17개 파츠 실행 환경](direct_parts.md)에서 이전 기본 모델을 유지하고 다음 명령으로 보정 모델을 선택한다. 하나의 이미지를 CPU에서 추론하고 Blender 5.2가 연결본과 분리본을 저장한다. 입력의 얼굴 전체가 보이는 정사각형 구도를 권한다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --anatomy runs/direct/landmarks/oral/six/anatomy.npz --out runs/direct/portrait_landmarks
~~~

`head.blend`는 연결된 피부가 있는 파일이다. `parts.blend`에는 선택 가능한 17개 파츠와 법선 전달용 숨긴 원본이 있다. Scene의 Custom Properties에서 표정을 조절한다. 두 파일 모두 외부 모델 없이 열 수 있다. `parts.png`의 색은 부위 구분용이다.

## 학습과 추론

- [학습 함수](../total_head/direct/fit_fiducials.py)는 기존 6종 296장의 DINOv2 특징과 다섯 개 검출점에서 측정한 간격·높이·비대칭 등 열 개 변수를 입력으로 사용한다. 중립 상태의 양쪽 눈과 눈썹, 코끝, 입술 중앙, 양쪽 입꼬리를 정준 좌표에서 추정한다. 소스별 정점과 부위 중심을 정하고 좌우를 대칭화했다. 입꼬리 등은 사람이 택한 대응점이어서 캐릭터별 정의 차이가 있다. 계보별 이미지 수의 -0.85승을 표본 가중치로 넣고 릿지 1.0을 적용했다.
- [변형 함수](../total_head/direct/fiducials.py)는 [얼굴 정합의 대응점 변형 연구](https://onlinelibrary.wiley.com/doi/10.1155/2009/609350)를 참고했다. 예측한 기준점과 1차 복원의 차이에 맞춰 가우시안 방사 기저 함수의 계수를 구한다. 동일한 공간 변형을 12가지 제어 상태에 적용한다. 치열에는 공통 평행이동만 추가한다. 주요 화면 비율이 학습 평균에서 표준화된 거리 3을 넘으면 보정량을 줄인다. 모든 상태의 면 방향 검사 후 [기존 지도학습 및 RLOO 정책](rings.md)이 루프를 선택한다. 이번에 다시 학습한 부분은 기준점 회귀기다.
- [입술 접촉 보정](../total_head/direct/lip_contact.py)은 입 둘레 네 줄과 구강 안쪽 두 줄의 삼각형을 XY로 투영한다. 교차하는 변과 내부 정점의 높이 차를 이용해 위아래 입술의 z 위치를 조정한다. 인접 정점의 상대 이동을 억제하고 면 방향 제약을 우선한다. 충족하지 못한 간격은 head.json의 lip_constraint_log에 상태별로 남긴다. 각 행은 보정 전 최대 부족량, 최대 이동량, 보정 후 최대 부족량이다. 최소 간격을 보장하지 않는다.
- 원본은 [이전 학습 계보와 크레딧](direct_parts.md)을 사용한다. 인물 제외 검사는 해당 인물의 7장을 뺀 5종 289장으로 비율 모델과 기준점 회귀기를 학습한다. 평가 인물의 3D 좌표는 오차 계산에만 사용한다. 개발 중 같은 표본을 반복해서 본 점에 유의한다. 콜로소 강의 자료는 사용하지 않았다.

## 검증

[Inspector와 Sam 각각 7시점](../runs/direct/landmarks/oral/held.json)에서 인물별 제외 모델을 기존 5종 조건부 비율 회귀기와 비교했다. 아래 오차는 정준 좌표 최대 변 길이 2에 대한 3D 거리 비율이다. 완성된 얼굴의 유사도 점수가 아니다.

| 항목 | 기존 | 기준점과 구강 보정 |
| --- | ---: | ---: |
| 8개 기준점 평균 | 8.91% | 5.01% |
| 눈 중심 | 11.22% | 7.18% |
| 눈썹 | 7.32% | 4.53% |
| 코끝 | 4.38% | 2.74% |
| 입술 중앙 | 9.76% | 4.18% |
| 입꼬리 | 10.05% | 4.86% |
| Sam 피부 P95 | 16.71% | 15.69% |

Inspector는 두피가 열려 있어 피부 전체 거리를 제외했다. 눈 구조가 다르면 안구와 시트형 눈의 정점 중심은 서로 다른 해부학적 위치일 수 있다. P95는 양방향 최근접 정점 거리의 95백분위 중 큰 값이다.

[기존 교정 15장과 원본 계보 36장](../runs/direct/landmarks/oral/six/audit.json)에서 51장 모두 예산·면 방향·UV 검사를 통과했다. 교정 5명의 피부 P95는 17.05%에서 16.73%, 눈 중심은 9.88%에서 9.10%가 됐다. 눈 중심 오차 감소는 Victoria 3장에 집중됐다. 나머지 12장에서는 오차가 증가했다. 다섯 명 모두 세 시점에서 같은 연결 구조를 선택했지만 15장 중 12장은 여전히 정답보다 학습 리그 평균에 가까웠다.

7개 정면 파일에 중립과 11개 단독 제어를 25%, 50%, 75%, 100%로 적용한 [315상태 BVH 검사](../runs/direct/landmarks/oral/contacts.json)에서 Skin의 비인접 자체 교차 면 쌍을 합산했다. 한 쌍이 여러 상태에서 겹치면 여러 번 센다. 눈꺼풀·입술·혀·입 안쪽까지 연결된 피부를 기준으로 측정했다.

| 조건 | 자체 교차 면 쌍 합계 |
| --- | ---: |
| 기존 조건부 비율 | 49,748 |
| 기준점 보정 | 49,900 |
| 기준점 + 입술 4줄 | 50,877 |
| 기준점 + 입술·구강 6줄 | 35,604 |

입술 4줄만 움직인 실험은 구강 안쪽 교차가 늘어 제외했다. 6줄 방식으로 7명 모두 감소했다. 상하 치열 간, 좌우 안구 간, 좌우 각막 간 교차는 0이었다. 피부와 치열, 눈꺼풀과 눈, 입술과 구강에는 교차가 남았다. 12개 단독 상태의 파츠별 regions.json에는 보정 후 새로 관찰된 윗입술 내부 교차와 윗입술·윗니 접촉도 있다. 면 쌍 개수는 침투 깊이나 실제로 보이는 결함 정도를 나타내지 않는다. 파츠 분리 시 7명 × 24상태에서 경계와 법선 차이는 0이고 코너 UV는 일치했다.

## 재현

[6종 학습 캐시](direct_parts.md)가 있는 PC에서 아래 순서로 실행한다. 평가 명령은 결과 폴더를 다시 쓴다. 이전 7개 정면 결과가 있어야 동일 인물의 BVH 수치를 비교할 수 있다.

~~~powershell
& $py tools/direct.py fit_fiducials
& $py tools/direct.py audit_fiducials
& $py tools/direct.py audit_fiducials --lips
& $py tools/direct.py audit_fiducials --oral
$root = "runs/direct/landmarks"
foreach ($ver in @("", "/lips", "/oral")) {
    $dirs = @("$root$ver/without_sam/unseen", "$root$ver/without_inspector/unseen")
    foreach ($id in "ellie","jay","phil","rex","victoria") {
        $dirs += "$root$ver/six/$($id)_front"
    }
    & $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- @dirs
    & $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_parts.py -- --preview @dirs
    & $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_contact_regions.py -- @dirs
    & $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_landmark_contacts.py -- @dirs
}
& $py tools/direct_fiducial_report.py --oral
~~~

`tools/direct_vincent_look.py -- --align-iris`는 정준 상태의 각막과 눈꺼풀 위치에 맞춰 Vincent 검수용 재질의 좌표를 조정한다. 이는 시선 학습이나 텍스처 생성과 별개의 표시 옵션이다. 이번 학습·평가는 로컬에서 끝났다. 현재의 작은 회귀기를 위해 H100을 대여할 필요는 없다. [대규모 학습 이전 점검](direct.md)은 원본 계보가 늘어날 때 적용한다.
