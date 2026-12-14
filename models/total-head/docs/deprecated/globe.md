# TotalHead Direct · Vincent 구형 안구 실험

## 확인한 범위

단일 336px RGB를 받아 5,596개 정점의 중립 형상과 11개 표정·시선 상태, 5,440개 면 및 정점 그룹 7개를 출력한다. 한 인물의 제작 리그를 학습했다. 이미지마다 두상 비율과 표정을 추정하되 연결 구조는 이 인물에 고정된다. 임의의 새 캐릭터에 맞춰 눈·입 루프의 개수나 배치를 설계하는 문제는 남아 있다.

- [Vincent v1](https://studio.blender.org/characters/vincent/v1/)은 Blender Cloud / Blender Foundation의 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 공개본이다. 리그 Juan Pablo Bouza, 게시 Andy Goralczyk. 원본 SHA-256은 `4b616d0f39c1e9b7547218d481c2b3486562005b35594ab8488735d47b2b79c0`이다. 공식 페이지와 파일은 `data/raw/direct_studio/vincent_v1.{html,blend}`에 보존했다. 기존 분할 스냅숏과 대조했다. 다른 프로젝트 파일은 읽기만 했다.
- 고해상도 원본의 Subsurf 이전 제어망을 사용했다. 피부는 2,888쿼드와 20삼각형이고 전체는 삼각형 환산 10,796개다. 피부, 좌우 눈썹, 위아래 각 16개 치아를 담은 치열, 좌우 안구 및 각막의 총 9개 오브젝트다. 위·아래 눈꺼풀 4개, 위·아래 입술과 혀는 원래 피부와 이어져 있어 분리 편집할 수 있는 정점 그룹으로 제공한다. 범위가 겹치는 원본 변형 그룹 가중치는 부위별로 합산 후 0~1로 제한했다. 원본의 독립 속눈썹 메시는 없다.
- Blender 5.2에서 자동 실행을 끄고 촬영했다. Blender 2.8용 리그의 입술 보조 드라이버 경고가 있다. 실제로 평가한 좌표만 보존했다. BlenRig 전체 또는 복합 표정의 동작이 재현된다는 보장은 없다. 각막에 UV가 없어 두 각막을 제외한 나머지에는 원본 코너 UV를 연결 일치 검사 후 사용한다. 검수용 재질과 텍스처도 원본이며 모델이 새로 생성하지 않는다. 헤어와 안경은 출력에 없다.

## 설계와 학습

[DECA 논문](https://arxiv.org/abs/2012.04012)의 정체성과 표정 분리 아이디어를 참고했다. DECA 코드, 모델 가중치 및 데이터는 사용하지 않았다.

1. 9개 실제 리그 변수로 두상 비율, 눈 간격·크기·높이, 턱, 코, 눈썹 위치를 바꾸고 중립과 Blink L/R, JawOpen, Smile L/R, LookLeft/Right/Up/Down, BrowUp L/R을 평가한다. 원본과 모든 상태는 동일한 좌표계로 정규화한다. 설정마다 조명·시점·헤어 가림이 다른 이미지 3장을 Cycles로 렌더링하고 한 설정 전체를 한 분할에 둔다.
2. 96개 설정 중 학습 72개, 검증 12개, 별도 점검 12개다. 학습은 원본 설정의 동일 표정별 면 방향과 내적이 모두 0.05보다 큰 26개만 사용했다. 원본 리그의 변형 자체에 이상이 있을 수 있어 검증과 점검은 불합격 표본도 포함해 집계한다. 첫 학습은 78장, 두 번째는 26개 설정의 빠진 나머지 9개 표정을 각각 촬영해 총 312장이다. 새 인물 312명이 아니다.
3. `Corners`는 96차원 면 임베딩과 LoRA 선형층으로 네 모서리의 파츠 로컬 인덱스를 64진수 두 자리씩 분류한다. 정점 그룹은 제곱 오차로 학습한다. 850스텝 중 마지막 130회는 면별 6개 행동을 샘플링해 모서리 및 면 전체 일치 보상을 RLOO에 사용했다. 원본과 한 면이라도 다르면 UV를 적용하지 않고 실패한다. 이 실험에서 5,440면 일치, 그룹 최대 절대오차 2.99×10⁻⁷ 미만이다.
4. `Globe`는 고정 DINOv2 ViT-L/14 reg4의 12번째와 23번째 블록에서 얻은 특징을 결합한다. 전역 특징으로 12상태를 함께 설명하는 20개 주성분 계수를 추정하고 얼굴 영역 특징으로 활성 표정을 판별한다. 평균과 기저는 통과한 학습 설정에서만 추정한다. 손실은 표정 CE, 부위 가중 좌표 MSE ×400, 제어 변위 MSE ×2,500, 시점 간 스킨 분산 ×200, 주성분 일관성 ×0.01, 계수 MSE ×0.07, 촬영 각도·형상 보조 MSE ×0.08이다.
5. 마지막 250/1,300회는 온도 2의 표정 분포에서 8개 행동을 뽑는다. 정답 표정과의 평균·최대 정점 거리와 표정 일치에 보상하고 나머지 행동의 평균을 기준으로 정책 경사 ×0.025를 더한다. 민감한 면에는 원본과의 방향 내적 여유 손실도 적용했다. 검증 점수로 선택한 900스텝은 이 표정 RL 이전이다. 최종 RL 가중치는 `last.pt`, 직전은 `sft.pt`다. 선택된 연결 디코더에는 앞 단계의 RL이 포함된다.

## 결과

| 같은 인물의 다른 설정 | 표정 판별 | 내보내기 | 중립 피부 오차 | 고정 평균 | 같은 표정의 다른 입력 |
|---|---:|---:|---:|---:|---:|
| 78장 학습, 검증 | 24/36 | 36/36 | 1.960% | 3.219% | 3.773% |
| 312장 학습, 검증 | 36/36 | 36/36 | 1.689% | 3.219% | 3.898% |
| 312장 학습, 별도 점검 | 34/36 | 35/36 | 1.691% | 3.357% | 3.781% |

표의 오차는 같은 인덱스의 정점 거리 P95를 정준 상자 장변 2로 나눈 뒤 이미지별 평균한 값이다. 점검 36장 중 34장은 고정 평균보다, 35장은 바꿔 끼운 입력보다 나았다. 264번은 방향 검사에서 거부했다. 271번은 중립을 오른쪽 시선으로, 283번은 눈썹을 반대편으로 판별했다. 총 432개 제어 상태에서 원본 설정과 점검 정답 간 면 방향 내적 0 이하가 324건, 예측과 점검 정답 사이에는 144건이었다. 이 수치가 모두 실제 관통을 뜻하지는 않는다. 내보내기 통과는 납품 판정이 아니다.

별도 [Sprite Fright](https://studio.blender.org/films/sprite-fright/) 5명 15장 교정셋은 정점 번호가 달라 양방향 최근접 정점 P95의 큰 값을 정준 장변 2로 나누었다. 중립 형상의 평균 오차는 19.59%로, 고정 평균 19.83%와 같은 시점의 다른 인물 이미지로 바꾼 대조군 20.59%보다 낮다. 11/15가 내보내기 검사를 통과했다. 15/15가 실제 인물보다 Vincent 평균에 더 가까웠다. 목 길이와 크롭 차이가 있고 여러 번 확인한 교정셋이므로 독립적인 일반화 성공으로 해석하지 않는다.

## 실행

모델 폴더에서 실행한다. Python 3.12, CUDA PyTorch 2.8, NumPy, Pillow, SciPy를 사용했다. 새 이미지 추론과 원본 이미지 특징 생성은 `TOTALHEAD_DINO_ROOT` 아래의 DINOv2 로컬 코드와 체크포인트가 필요하다. RGB 한 장에 머리와 목이 정면 또는 약 30도 사선으로 들어오는 구성을 학습했다. 모델은 한 장마다 전체 제어 형상을 출력하고 자동 활성화할 상태 하나를 선택한다. `--pose JawOpen`처럼 지정해 활성 상태만 바꿀 수 있다.

~~~sh
python tools/direct.py globe predict input.png --checkpoint runs/direct/portrait_v2/best.pt --out runs/direct/my_heads
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- runs/direct/my_heads/input
~~~

기본 파일은 `head.blend`와 `head.obj`다. Blender의 Scene Custom Properties에서 제어한다. 원본 PC에서만 아래 재질 확인과 별도 교정셋 검사를 추가로 할 수 있다. `review.blend`에는 원본 재질, 조명 및 표시용 Subdivision이 있고 `head.blend`에는 없다.

~~~sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_vincent_look.py -- runs/direct/my_heads/input
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_globe_review.py -- runs/direct/my_heads/input
python tools/direct.py globe calibrate --checkpoint runs/direct/portrait_v2/best.pt
~~~

원본 PC에서 다시 채집하려면 Blender를 자동 실행 없이 열고 아래 순서로 실행한다. 원본 파일은 수정하지 않는다. `--actions`는 학습 설정의 면 방향을 확인하고 통과한 경우만 별도로 촬영한다.

~~~sh
blender -b --factory-startup --disable-autoexec data/raw/direct_studio/vincent_v1.blend --python-exit-code 1 -P tools/direct_vincent.py -- --capture 96
blender -b --factory-startup --disable-autoexec data/raw/direct_studio/vincent_v1.blend --python-exit-code 1 -P tools/direct_vincent.py -- --actions
python tools/direct.py patches --folder runs/direct/vincent --count 288 --batch-size 2
python tools/direct.py patches --folder runs/direct/vincent/actions --count 234 --batch-size 2
~~~

## 원격 학습

로컬에서 `python tools/direct_globe_bundle.py`로 만든 `runs/direct/transfer/totalhead_globe.tar`와 `.tar.sha256`을 함께 이동한다. 데이터 및 캐시, 학습 코드, 기존 코너 가중치, 선택된 두상 모델이 들어 있다. 원본 blend와 재질, 교정셋, DINO 자체는 없다. 빈 폴더에서 다음과 같이 학습과 검사를 진행한다. 캐시 학습은 DINO를 불러오지 않는다.

~~~sh
sha256sum -c totalhead_globe.tar.sha256
tar -xf totalhead_globe.tar
python tools/direct.py globe topology --out runs/direct/globe_repro
python tools/direct.py globe train --balanced --out runs/direct/globe_repro
python tools/direct.py globe audit --checkpoint runs/direct/globe_repro/best.pt --fold dev
python tools/direct.py globe audit --checkpoint runs/direct/globe_repro/best.pt --fold test
~~~

`--balanced`를 생략하면 78장 기준 실험이다. 체크포인트를 고르는 데 test를 사용하지 않는다. 본 실험의 RTX 5070 Ti 두상 학습에서 PyTorch 최대 할당은 1,148 MiB였다. 이 값은 시스템 메모리, DINO 인코딩, Blender 사용량을 포함하지 않는다. 호스트 메모리가 부족해 동시 실행이 실패한 뒤 촬영과 학습을 순차 실행하고 통과한 표본만 특징 배열에 넣었다. 이 크기에서 H100 대여 필요성은 확인되지 않았다. 원격 장비 실기 검증은 하지 않았다. 독립적인 다수의 검수된 인물, 가변 연결 디코더와 접촉 보상으로 확장한 후 3090에서 처리량과 메모리를 측정한다. 12시간에 들어오지 않는 실험을 장기 실행하기 전에 재개 기능을 추가하고 H100을 비교한다.
