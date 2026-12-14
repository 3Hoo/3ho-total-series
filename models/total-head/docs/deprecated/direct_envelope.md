# TotalHead Direct · 이미지에서 두상 단면 예측

[원본과 보정 전후의 윤곽](../runs/direct/envelope/relief/review.html) · [실행 ZIP](../runs/direct/dental/TotalHead_relief.zip) · [7명 Blender 파일과 검사 기록](../runs/direct/dental/TotalHead_relief_review.zip)

## 사용 방법

기존 [치열 모델](direct_dental.md)의 환경에 PyTorch, Transformers, safetensors를 추가한다. 이 PC에서는 Python 3.12, Transformers 5.2, Blender 5.2에서 단일 이미지로 실행했다. DINOv2와 [Depth Anything V2 Small](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf)은 외부 가중치다. 두 인코더의 파일은 ZIP에서 제외했다. 현재 작업 PC에는 두 파일이 준비되어 있다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png --relief --out runs/direct/relief_output
~~~

다른 컴퓨터에서는 실행 ZIP의 README.txt에 따라 DINOv2의 상위 폴더를 TOTALHEAD_DINO_ROOT로 설정하고, 압축 해제 위치에서 다음 명령으로 깊이 인코더를 준비한다. 파일을 이미 가지고 있으면 config.json과 model.safetensors가 있는 폴더를 TOTALHEAD_DEPTH_ROOT로 지정한다.

~~~powershell
hf download depth-anything/Depth-Anything-V2-Small-hf --revision 5426e4f0f36572d16453bbda7a8389317b1bef99 --local-dir data/raw/direct_depth --include "config.json" --include "model.safetensors"
~~~

`--dental`은 기존 모델, `--relief`는 단면과 깊이를 추가한 실험 모델이다. 얼굴 전체와 목 윗부분이 보이는 정사각형 구도를 권한다. head.blend는 연결된 리그, parts.blend는 17개 오브젝트로 나눈 편집본이다. Scene의 Custom Properties에서 표정을 조절한다. 오브젝트 색은 영역 표시용이며 헤어와 텍스처는 생성하지 않는다. [별도 폴더 실행 검증](../runs/direct/envelope/relief/isolated.json)에서 Phil의 정면 이미지를 새로 인코딩했다. 캐시 경로와 면 연결은 동일했고 제어 좌표 최대 차이는 0.000107 미만이었다.

## 학습과 추론

[학습 함수](../total_head/direct/fit_envelope.py)는 앞서 사용한 6종 296장의 DINOv2 특징과 화면 기준점 열 개, [고정된 깊이 인코더](../total_head/direct/depth_signal.py)의 상대 깊이 특징을 사용한다. 각 깊이 맵의 4·98백분위로 정규화한 뒤 좌우 평균, 가로·세로 변화량을 추출한다. 표준화 계수와 회귀 가중치를 학습 분할별로 따로 구한다. Inspector와 Sam은 각 본인의 모든 시점을 뺀 289장으로 각각 학습한 모델로 평가한다.

[두상 변형 코드](../total_head/direct/envelope.py)는 중립 피부의 높이 15곳과 방향 9개에서 135개 값을 예측한다. 단면의 정점이 드문 경우를 위해 방향 투영값에서 높이 차이 제곱에 5.5를 곱한 값을 빼고 최댓값을 사용한다. Inspector와 Komachi는 두피가 열려 있어 뒤쪽과 상단 측면의 감독에서 제외한다. 화면 비율이 학습 분포에서 멀어질수록 관측한 얼굴 폭과 중심 깊이 차이를 더 반영한다. 목 경계는 입 아래의 깊이 변화와 폭 감소를 함께 사용한다. 정규화와 가중치 일부는 직접 정한 휴리스틱이다.

[Coherent Point Drift의 커널 기반 정합](https://proceedings.neurips.cc/paper/2006/file/3b2d8f129ae2f408f2153cd9ce663043-Paper.pdf)을 참고해 가우시안 커널로 매끄러운 변형을 구했다. 실제 피부의 방향별 극점과 회귀 목표의 차이를 줄이면서 이미 맞춘 얼굴 기준점과 위아래 끝의 이동을 제한한다. 같은 공간 변형을 12개 제어 상태와 각 파츠에 적용한다. 면 방향이 바뀌거나 예상 단면 오차가 커지면 이동량을 낮춘다. 그 후 기존 안구·입술·치아 보정과 강화학습 루프 정책을 사용한다. 단면 모듈은 지도학습으로 훈련했으며 기존 정책을 이번에 다시 학습하지 않았다.

## 결과

[측정 코드](../total_head/direct/audit_envelope.py)는 생성한 중립 피부와 원본 피부를 같은 정준 좌표에서 정면·측면으로 직교 투영한다. 192×192 픽셀에서 가장 가까운 삼각형 깊이를 구한다. 실루엣 IoU는 영역의 교집합을 합집합으로 나눈 값이며 깊이 오차는 겹친 영역에서만 계산한다. P95는 양방향 최근접 정점 거리의 95백분위 중 큰 값이다. 거리 오차는 정준 최대 변 길이 2에 대한 비율이다.

| 개발용 5명 15장 | 정면 IoU ↑ | 옆면 IoU ↑ | 정면 깊이 오차 ↓ | 피부 P95 ↓ | 눈 중심 오차 ↓ |
| --- | ---: | ---: | ---: | ---: | ---: |
| 기존 치열 모델 | 76.57% | 66.92% | 14.02% | 16.73% | 9.10% |
| [단면만 추가](../runs/direct/envelope/audit.json) | 77.11% | 62.88% | 14.02% | 16.94% | 10.62% |
| [단면과 깊이 보정](../runs/direct/envelope/relief/audit.json) | 82.53% | 68.66% | 12.26% | 15.40% | 9.70% |
| [안구 표면과 목 경계 제약 추가](../runs/direct/envelope/preserved/audit.json) | 82.01% | 68.54% | 12.42% | 15.61% | 9.31% |

깊이 보정 실험에서 정면 IoU는 15장 모두, 피부 P95는 13장, 옆면 IoU는 9장, 눈 중심 오차는 6장에서 개선됐다. 눈 중심 오차는 나머지 9장에서 증가했다. Jay는 시점에 따라 두 가지 연결 구조가 선택됐다. 여전히 12장에서 목표보다 기존 학습 리그 평균이 가깝다. 정면 모양이 비슷해져도 개인의 특징이 충분히 재현됐다고 볼 수 없다. 같은 개발 표본을 반복 검토해 모델을 선택했다.

| 인물별 학습 제외 | 정면 IoU 기존 → 보정 | 정면 깊이 오차 기존 → 보정 | 8개 기준점 오차 기존 → 보정 |
| --- | ---: | ---: | ---: |
| Inspector 7시점 | 74.97% → 86.60% | 10.79% → 6.83% | 5.75% → 4.87% |
| Sam 7시점 | 80.16% → 85.46% | 11.14% → 8.22% | 4.26% → 4.37% |

[치열 검사](../runs/direct/envelope/relief/stress.json)에서 65장마다 49개 상태를 확인했다. 치아 간, 치아와 혀·입술 간 교차, 치아 끝과 구강 간 교차 및 구강에 닿지 않는 치아는 검출되지 않았다. 뿌리에서 두 줄 떨어진 치면의 구강 접촉은 104,966건 남았다. [7명 315상태의 피부 자체 교차](../runs/direct/envelope/relief/contacts.json)는 31,010건에서 32,082건으로 늘었다. 같은 면 쌍이 상태마다 반복 집계된다. 분리본 7개 각각 24가지 제어 조합의 경계 틈과 법선 차이는 0이었다. 원래 리그의 제외 설정 36장에서는 정점과 면이 이전 추론과 같았다. 이 결과는 실험용으로 유지한다.

## 재현

이전 학습 원본, 학습과 검증 특징 캐시, 치열 실험 폴더가 있는 작업 PC에서 실행한다. 상대 깊이 캐시 생성에 로컬 CUDA를 사용했다. 가중치 두 파일의 SHA-256을 검사하며 추론은 로컬 오프라인 모드로도 가능하다.

~~~powershell
& $py tools/direct.py fit_envelope
& $py tools/direct.py depth_signal
& $py tools/direct.py fit_envelope --depth
& $py tools/direct.py audit_envelope
& $py tools/direct.py audit_envelope --depth
& $py tools/direct.py audit_envelope --preserve-globes
$root = "runs/direct/envelope/relief"
$dirs = @("$root/without_sam/unseen", "$root/without_inspector/unseen")
foreach ($id in "ellie","jay","phil","rex","victoria") { $dirs += "$root/six/$($id)_front" }
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_dental_compare.py -- --stress --depth
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_parts.py -- --preview @dirs
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_vincent_look.py -- --align-iris $dirs[0] $dirs[1]
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_landmark_contacts.py -- @dirs
& $py tools/direct_dental_bundle.py --runtime --relief
~~~

검수 ZIP에는 해당 실험의 isolated.json도 포함된다. 실행 ZIP 검증 후 `tools/direct_envelope_report.py`로 비교 페이지와 검수 ZIP을 생성한다. H100은 임대하지 않았다. 데이터 확장과 12시간 세션 측정은 [원격 학습 절차](direct.md)를 따른다.
