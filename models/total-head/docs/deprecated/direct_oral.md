# TotalHead Direct · 입술 닫기와 치열 위치 보정

[표정별 수정 전후 비교](../runs/direct/oral/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_oral.zip) · [검수 ZIP과 Blender 파일 8개](../runs/direct/dental/TotalHead_oral_review.zip)

## 단일 이미지 실행

실행 ZIP을 푼 경로 또는 저장소의 models/total-head에서 실행한다. $py에 Python 3.12 실행 파일을, $bl에 Blender 5.2 실행 파일을 지정한다. NumPy, SciPy, Pillow와 외부 인코더가 필요하다. TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth를 준비하고 해시는 ZIP의 README.txt에서 확인한다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --oral --blender $bl --out runs/direct/oral_result
~~~

눈과 입이 잘 보이는 정면 또는 약한 사선 이미지를 사용한다. runs/direct/oral_result/input 폴더가 이미 있으면 --out을 바꾼다. 연결 피부를 가진 head.blend와 위·아래 눈꺼풀, 홍채, 흰자, 눈썹, 속눈썹, 입술, 안쪽 구강, 위·아래 치열과 혀 등을 23개로 분리한 parts.blend를 출력한다. 숨긴 Rig.Welded는 경계 법선 전달용이다. Scene Custom Properties의 11개 채널을 0~1로 조절한다. JawOpen을 올리면 입이 열리고 Smile_L과 Smile_R은 양쪽 입꼬리를 독립적으로 올린다. 이 ZIP에서 --ocular로 이전 구강 형태를 선택할 수도 있다.

[눈과 두상 조립](direct_ocular.md), [이미지 특징 회귀와 RLOO 정책](direct_anime.md), [학습한 후두부와 루프 정책](direct_cranial.md)을 그대로 사용한다. 추가 변경은 리그와 추론 시 기하 보정이다. 이번 단계에는 재학습이나 H100이 필요하지 않았다. 얼굴 기준 원본은 [小倉小町 by keiichiisozaki](https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c), 후두부 대응점은 [Gabby, Blender Studio](https://studio.blender.org/characters/gabby/v3/)이며 두 원본은 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)이다. Coloso 자료와 외부 평가용 Blender-chan은 학습에 넣지 않았다.

## 작동 원리

[Disney Research의 얼굴 접촉 모델](https://studios.disneyresearch.com/2024/07/28/learning-a-generalized-physical-face-model-from-data/)에서 치아와 입술, 입술끼리의 접촉을 따로 다루는 방식을 참고했다. 여기서는 선형 표정 키의 변위에 직접 제약을 건다. 물리 시뮬레이션은 하지 않는다.

- [입술과 치열 보정](../total_head/direct/oral.py)은 36쿼드 띠 두 줄을 따라 위아래 입술의 대응 열 17쌍을 찾는다. 안쪽 경계를 기준으로 위 68%, 아래 32% 위치에 접촉선을 두고 수치상 작은 간격을 남긴다. 양 끝에서 변위를 감쇠하고 입꼬리 바로 안쪽에서는 좌우 방향을 보정한다. 주변 피부에는 에지 길이의 역수로 가중한 라플라시안으로 변위를 전파한다. 최대 개구 상태의 피부는 원래 좌표를 유지하고 좌우 미소의 변위는 기존의 80%로 줄였다.
- 아랫니 앞쪽 뿌리가 구강 바닥을 통과했다. 턱 열기와 좌우 미소 범위의 여덟 모서리에서 XY 투영의 삼각형 겹침을 검사한다. 투영된 정점과 에지 교점에서 필요한 높이를 계산해 약간의 여유를 두고 아래 치열 전체를 같은 거리만큼 올렸다. 48개 출력의 정규화된 Z 이동량은 0.03127~0.04264였다. 외부 입술과 혀, 윗니도 별도로 대조했다. 치아를 삭제하거나 교차 면을 숨기지 않았다.
- [연속 범위 검사](../total_head/direct/oral_bound.py)는 표정 키 좌표를 선형 결합하는 범위에서 삼각형별 이동 경계를 먼저 구한다. 후보 쌍은 제어 범위 중앙에서 두 면의 법선과 에지 외적 9개를 분리축 후보로 쓴다. 각 축에 정점 쌍의 상대 위치와 제어별 변위 차를 투영한다. 중앙값에서 변위 절댓값의 합을 뺀 하한 또는 더한 상한으로 전 구간의 분리 여부를 확인한다. 불확실하면 상대 이동량이 큰 제어 범위를 절반으로 나누고 깊이 18까지 확인한다. 허용 간격은 정규화 단위 0.00001이다. 결론을 내리지 못한 구간이 있으면 추론을 거부한다.
- [48개 입력의 검사 기록](../runs/direct/oral/audit.json)에서 피부·윗니·아랫니·혀 사이의 6개 조합과 입술 내부, 구강 내벽 내부, 입술과 내벽 사이의 총 9개 검사에 미확인 구간이 없었다. 같은 정점을 공유하는 삼각형은 제외했다. 면적 비율 하한의 최솟값은 0.00467이었다. 지정된 대각선으로 삼각분할한 제어망의 선형 보간 범위에만 적용한다. 모든 피부의 자체 교차, 세분화, 다른 대각선, 수정한 키나 외부 리타기팅은 이 보장의 범위를 벗어난다.

## 실제 결과

기존 51개 입력에서 근거 부족으로 거부된 3건을 제외했다. Inspector 7장, Blender-chan 3장, Komachi 7장, Gabby 31장이다. 같은 네 캐릭터의 다른 카메라 및 리그 설정을 포함한다. [일괄 검증](../total_head/direct/oral_audit.py)은 이전 예측을 고정해 전후를 비교했다.

|항목|이전|수정 후|
|---|---:|---:|
|치열과 내벽의 교차 삼각형 쌍 누계|112,520|0|
|치열과 혀, 상하 치열, 혀와 피부 사이 교차|0|0|
|피부 자체 교차 및 면 방향 반전|0|0|
|기본 표정의 입 안 노출 면적 중앙값|29.51%|1.14%|
|양쪽 미소의 입 안 노출 면적 중앙값|35.19%|2.10%|

[이전](../runs/direct/oral/before.json)과 [수정 후](../runs/direct/oral/after.json)는 Blender의 BVH로 입력별 101개, 총 4,848개 상태에서 검사했다. 같은 면 쌍도 상태별로 재집계했다. [가시성](../runs/direct/oral/visibility.json)은 정면과 좌우 35도에서 512×512로 입 주변을 투영해 보이는 내벽·치열·혀의 면적을 최대 개구 상태와 비교했다. 기본 표정의 최댓값은 1.49%, 미소는 2.85%였다. 144개 시점 모두 JawOpen 0, 0.25, 0.5, 0.75, 1 순서로 면적이 증가했다. 입술을 완전히 밀폐하지 않는다.

네 사례의 head.blend에서 모든 정점 키와 면 연결, 코너 UV를 다시 읽어 일치를 확인했다. 분리본의 76개 조합에서 경계 틈과 법선 차이는 0이고 연결본과 위치 차이는 9.24×10⁻⁸ 미만이었다. [독립 압축 해제](../runs/direct/oral/isolated.json)에서 Blender-chan 정면 이미지의 좌표 차이 최댓값은 5.97×10⁻⁷ 미만이었다. [독립 추론본의 표정 검사](../runs/direct/oral/cold.json)는 앞의 합계에 포함하지 않았다.

[눈 주변 추가 검사](../runs/direct/oral/eyes.json) 1,536상태에서 눈 파츠끼리 또는 피부와의 교차는 없었다. 속눈썹 내부와 하이라이트 내부의 겹침은 남는다. 이전 55도 시점의 눈 틈은 이번 단계에서 보정하지 않았다. 특히 Gabby의 과도하게 뾰족한 턱과 옆으로 늘어난 귀, 웃을 때 각진 입 모양이 남는다. 잇몸과 치열 연결이나 입력의 헤어·재질은 생성하지 않는다. 비교 화면의 눈 색상은 원작의 검수용 색상 맵이다. 상용 납품 기준은 아직 충족하지 못했다.

## 재현

저장소에서 [이전 단계](direct_ocular.md)의 validation과 네 기준 출력, 평가 이미지, Komachi 색상 맵을 사용한다. 가시성 검사에는 Numba가 필요하다.

~~~powershell
& $py tools/direct.py oral_audit
$dirs = @("runs/direct/oral/source_0","runs/direct/oral/inspector_0","runs/direct/oral/amarillo_front","runs/direct/oral/gabby_230")
$opts = @("-b","-t","4","--factory-startup","--disable-autoexec","--python-exit-code","1")
& $bl @opts -P tools/direct_blend.py -- @dirs
& $bl @opts -P tools/direct_parts.py -- --preview @dirs
& $bl @opts -P tools/direct_oral_views.py -- @dirs
& $bl @opts -P tools/direct_oral_contacts.py -- --baseline
& $bl @opts -P tools/direct_oral_contacts.py --
& $bl @opts -P tools/direct_oral_contacts.py -- --eyes
& $py tools/direct_oral_visibility.py
& $py tools/direct_anime_bundle.py --oral --verify
& $bl @opts -P tools/direct_oral_contacts.py -- --cold
& $py tools/direct_oral_report.py
~~~
