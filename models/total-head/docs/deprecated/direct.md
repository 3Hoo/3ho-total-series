# TotalHead Direct 실험 기록

[눈썹 곡선과 이마 움직임](direct_brow.md)에서 `--brow` 실행 ZIP, 23개 편집 부위와 표정별 비교, 눈썹 영역 평가와 대조군을 확인할 수 있다.

[코와 입, 턱의 깊이 학습](direct_sagittal.md)에서 `--sagittal` 실행 ZIP, 편집 가능한 Blender 파일과 원본·수정 전·수정 후의 윤곽 비교를 확인할 수 있다.

[얼굴 너비 기준 눈 간격과 크기 학습](direct_orbital.md)에서 `--orbital` 실행 ZIP과 23개 편집 부위, 4개 원본 비교, 학습 평균 대조 결과를 확인할 수 있다.

[눈꼬리와 속눈썹 조립](direct_canthus.md)에서 `--canthus` 실행 ZIP, 23개 부위 편집본, 50°·55° 확대 비교와 정면 눈매 일치도 변화를 확인할 수 있다.

[눈의 노출 크기와 기울기 학습](direct_aperture.md)에서 `--aperture` 실행 ZIP과 23개 부위 편집본, 원본 눈 윤곽과 표정 비교를 확인할 수 있다.

[얼굴 단면 예측과 조립](direct_profile.md)에서 `--profile` 실행 ZIP, 23개 편집 부위, 시점별 비교, 원본 너비와 평균형의 대조 결과를 확인할 수 있다.

[이미지에서 턱선과 귀 비율 학습](direct_contour.md)에서 `--contour` 실행 ZIP, 23개 편집 부위, 이전·수정 렌더와 47개 단면의 원본 비교, 학습 평균 대조를 확인할 수 있다.

[입술 닫기와 치열 위치 보정](direct_oral.md)에서 `--oral` 실행 ZIP, 23개 편집 부위, 같은 카메라로 본 수정 전후와 표정 범위 검사를 확인할 수 있다.

[눈 깊이와 아래 눈매 분리](direct_ocular.md)에서 `--ocular` 실행 ZIP, 23개 편집 부위, 4개 사례의 표정 비교와 6,384개 상태의 교차 검사를 확인할 수 있다.

[뒤통수와 목을 포함한 애니메풍 헤드](direct_cranial.md)에서 `--cranial` 실행 ZIP과 21개 편집 부위, 4개 예시의 측면·후면·표정을 확인할 수 있다.

[애니메풍 다층 눈과 표정 리그](direct_anime.md)에서 `--anime` 전용 추론과 21개 부위 편집본을 확인할 수 있다. 헤어 경계가 열린 얼굴 모듈이다.

[눈 간격과 얼굴 비율 학습](direct_framing.md)에서 단일 이미지 실행 ZIP, 7명의 눈 간격·깊이 비교 및 표정 검사를 볼 수 있다.

[피부 교차와 혼합 표정](direct_tissue.md)에 최신 선택형 실행 ZIP과 Blender 검수 파일, 인물 재현 오차를 정리했다.

[두상 단면과 깊이 보정](direct_envelope.md)에서 입력별 윤곽 비교와 선택형 로컬 실행 패키지를 볼 수 있다.

[치아별 조립과 구강 접촉](direct_dental.md)에 최신 로컬 실행 묶음과 추가 강화학습 결과가 있다.

[17개 파츠 분리본과 한 장 추론 사용법](direct_parts.md)에서 최신 Blender 결과와 인물별 교차 검사를 볼 수 있다.

## 이미지별 루프와 파츠 검수

[조건부 루프 학습과 조립 검사](rings.md)에서 Vincent 제어망의 부분 분할, 눈과 치열 분리, CPU 추론 패키지 및 [8개 출력의 3D 검수](../runs/direct/local_eval/review.html)를 확인할 수 있다. 이 단계에서 다룬 연결 변화는 닫힌 쿼드 띠 안으로 제한된다.

## 구형 안구와 구강 제어

[Vincent 단일 이미지 실험과 실행 절차](globe.md)에 구형 안구용 별도 디코더, 12상태와 7개 정점 그룹, 별도 인물 결과를 기록했다. 아래 3개 계보의 자동 선택과 독립된 체크포인트다.

## 목표와 판정

한 장의 RGB에서 정준 좌표의 미드폴리 정점, 면 인덱스, 파츠, 표정 제어를 직접 생성한다. 실험은 `total_head/direct`와 `runs/direct` 안에서 기존 AR, M5와 분리했다. **현재 새 캐릭터의 형상과 토폴로지 일반화에 실패했다.** 제작 원본 3개와 그중 Gabby의 리그 변형을 사용한 연구용 모델이다. 얼굴을 학습 원본과 비슷하게 복원할 수 있으므로 예측 결과에도 크레딧과 변경 내역을 동봉한다.

## 한 장으로 두상과 파츠 위치 예측

**로컬 권장 실험본**은 `artist_v1/latest.pt`와 `shape_supervised/brow.pt`의 조합이다. 전자는 파츠 수·면 코너·초기 좌표를, 후자는 이미지에 따른 두상·표정·피부와의 간격을 맡는다. 두 경로 모두 `runs/direct/` 기준이다. 후자는 학습된 3개 연결 구조 중 하나에 좌표를 합성한다. `--complete`는 부분 조립과 예산 초과 후보를 거르며 현재 Gabby만 남는다. 실제 검수 통과를 의미하지 않는다. Gabby는 2,816 피부 쿼드와 전체 11,126 삼각형 환산, 10개 오브젝트다. 눈·눈썹·속눈썹·입은 분리되어 있다. 독립 눈꺼풀, 구강 내부, 시선 리그, 텍스처가 없고 MouthOpen은 입 표면 변형이다.

1. 실제 [Gabby 제작 리그](https://studio.blender.org/characters/gabby/v3/)에서 폭, 높이, 앞뒤 두께, 상하 비율, 귀, 표정 제어를 조합했다. 원래 스킨과 법선 내적 0.1 이하인 설정은 채집 전에 제외했다. 같은 설정의 정면과 사선 2장을 묶어 96/16/16개 설정으로 나눴다. 192/32/32장이며 한 캐릭터다. 이전 학습용 제어 160개를 재사용하고 Einar 5장과 Komachi 7장은 공통 머리 비율 학습에만 추가했다.
2. [PIFu의 이미지 위치와 형상 특징 대응](https://openaccess.thecvf.com/content_ICCV_2019/papers/Saito_PIFu_Pixel-Aligned_Implicit_Function_for_High-Resolution_Clothed_Human_Digitization_ICCV_2019_paper.pdf)을 참고했다. 여기서는 DINOv2 패치, 얼굴 랜드마크, 투영 실루엣, 카메라 방향을 이용해 48개 PCA 잔차 계수와 7개 높이별 폭·깊이·중심 21개 값을 추정한다. 동일한 변환을 파츠와 제어에 적용한다. 추론 입력은 한 장이며 정답 메시와 카메라는 필요 없다.
3. 지도학습 손실은 파츠 가중 좌표 MSE ×300, 시점 간 일관성 ×100, 외곽 크기 ×12, 랜드마크 ×20, 히트맵 KL ×0.2, 시점 ×0.2, 마스크 BCE ×0.3, 표정 CE ×0.13, 단면 Smooth L1 ×6, 법선 손실 ×5를 합산한다. 매 두 번째 스텝에는 다른 두 계보 단면 손실 ×1.5를 추가한다. 2,600회 중 마지막 400회는 표정 행동 8개를 샘플링해 그룹 내 나머지 보상을 기준으로 정책 경사(RLOO)를 적용했다. 검증 기준 선택은 추가 표정 RL 이전 1,800회다. 자동 판별은 중립, 좌우 눈 감기, 입 열기, 좌우 미소의 6종이다. Blender에서 양쪽 눈썹 제어까지 8상태를 편집할 수 있다.
4. 별도 `shape_rl`은 이미지당 69차원 정규분포 행동 6개를 샘플링한다. 보상은 피부 대응 정점 거리 P95 ×−10, 파츠별 표본 평균 오차 최댓값 ×−5, 민감한 면의 방향 이상 ×−0.4, 최소 코사인 여유 부족분 ×−0.1이다. 좌표 지도 손실, 초기 예측과의 편차, 시점 일관성에 RLOO ×0.002를 더했다. 학습된 부착 깊이는 이 보상 계산 뒤 추론에서 적용한다.
5. `layers`는 학습 설정 96개의 피부에 광선을 쏴 눈·입·주근깨의 양수 간격을 로그 공간에서 릿지 회귀한다. `--anchors`는 좌우 눈썹별 깊이 차이의 하위 10% 분위수를 예측해 파츠 전체를 깊이 방향으로 이동한다. 코까지 이동시킨 시험은 원래 피부와 접촉한 24상태에서 접촉을 잃어 제외했다.

### 측정 결과와 선택 이유

동일한 시작 가중치에서 두상 추가 학습을 각 400회 실행했다. 50회마다 측정한 검증 보상으로 두 실험 모두 50회 시점을 골랐다. 한 시드 결과라 작은 차이에 유의성을 부여하지 않는다. 피부 오차는 두 방향 최근접 정점 거리 P95 중 큰 값을 정준 박스 장변 2로 나눈 뒤 평균한다. ICP를 쓰지 않으며 거부된 예측도 포함한다.

|추가 학습|검증 보상 ↑|같은 리그 32장 피부 오차 ↓|내보내기|별도 5명 15장 자동 선택 피부 오차 ↓|
|---|---:|---:|---:|---:|
|없음|−0.59907|1.662%|30/32|19.580%|
|지도 + 연속 RL|−0.58583|1.648%|30/32|19.594%|
|지도만|−0.58473|1.649%|32/32|19.584%|

내보내기와 검증 보상으로 마지막 행을 채택했다. 표의 두상 추가 학습과 기초 모델의 표정 RL은 구분한다. 같은 리그에서 정적 원본 10.692%, 같은 표정의 다른 설정으로 특징을 바꾼 대조군 6.558%였고, 입력 폭 상관 0.988, 표정 32/32였다. 가림이 있는 14장의 오차는 1.467%였다. 별도 Sprite Fright 5명은 반복 점검한 교정셋이다. 자동 선택에서 정적 원본 23.492% 대비 개선됐지만 부분 조립 8장, 완전한 범위와 예산 및 내보내기 조건을 함께 충족한 경우는 5장이었다. `--complete`에서 18.474%, 내보내기 11/15다. **두 모드 모두 15/15가 실제 대상보다 학습 원본에 가까웠다.** 새 인물의 연결 구조, 얼굴 정체성 및 상용 조립 품질은 미달이다.

### 접촉과 방향 검사

`shape_supervised/brow.calibration.json`과 `brow.contacts.json`은 32장 × 8상태를 평가한다. 눈·입·주근깨 1,089정점에서 피부 뒤 또는 표면에 놓인 횟수는 깊이 보정 전 7,912건에서 0건, 간격 MAE는 정준 단위 0.000782다. Blender BVH에서 각 쿼드를 0–2 대각선으로 나눠 서로 다른 파츠 45쌍을 검사했다. 같은 네 파츠와 피부의 교차는 0건이다. 원본에 있던 눈썹과 피부 사이 교차가 사라진 횟수는 `best.pt`에서 좌우 48+47건, `brow.pt`에서 0건이다. 정점 수와 삼각형 쌍 수, 접촉 유무가 달라진 파츠 쌍·상태 수는 서로 다른 단위다.

원본에 없던 교차는 눈·속눈썹 및 코 주변에 24건, 사라진 교차는 코 주변에 41건 남았다. 실제 원본 대비 면 방향 내적이 0 이하인 경우는 속눈썹에만 왼쪽 820, 오른쪽 886건이다. 학습 평균 방향을 기준으로 검사하는 내보내기와 별개다. 교차가 모두 결함이라는 뜻은 아니며 파츠 내부 자체 교차, 키 사이 보간과 복합 표정, 엔진 임포트는 미검증이다. 결과를 납품본으로 쓰지 않는다.

### 로컬과 오프라인 재현

새 입력은 머리가 충분히 보이는 정면 또는 사선 RGB 한 장을 사용한다. DINO 경로는 `TOTALHEAD_DINO_ROOT`로 지정한다. 두 검수본의 입력은 `identity_clean/frame_0228.png`와 `frame_0254.png`, 출력은 `shape_supervised/wide_brow`와 `tall_brow`다. 아래 명령은 모델 디렉터리에서 실행한다.

~~~sh
python tools/direct.py infer runs/direct/artist_v1/latest.pt input.png runs/direct/example --device cuda --controls runs/direct/shape_supervised/brow.pt --complete
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- runs/direct/example
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_review.py -- runs/direct/example --wire
~~~

학습 PC에서 `python tools/direct_bundle.py --identity`로 `runs/direct/transfer/totalhead_identity.tar` 및 `.tar.sha256`을 만든다. 3개 학습 계보의 가공 데이터, 검증용 리그 변형, 제어 학습 자료, 패치 캐시, 모델 가중치, 크레딧을 포함한다. 강의 자료, 제작 원본 파일, Sprite Fright 교정셋과 DINO 자체는 제외한다. 캐시 학습에는 Python 3.12, CUDA PyTorch 2.8 환경과 numpy, Pillow, scipy, opencv-python-headless를 사용하며 깊이 검사에는 open3d가 필요하다. 원격 Linux에서 두 파일을 같은 빈 작업 폴더에 놓고 다음을 실행한다.

~~~sh
sha256sum -c totalhead_identity.tar.sha256
tar -xf totalhead_identity.tar
python tools/direct.py identity --regional --orientation 5 --out runs/direct/regional_repro
python tools/direct.py layers runs/direct/regional_repro/best.pt runs/direct/regional_repro/layered.pt
python tools/direct.py shape_rl runs/direct/artist_v1/latest.pt runs/direct/regional_repro/layered.pt runs/direct/policy_repro
python tools/direct.py shape_rl runs/direct/artist_v1/latest.pt runs/direct/regional_repro/layered.pt runs/direct/supervised_repro --rl-weight 0
python tools/direct.py layers runs/direct/supervised_repro/best.pt runs/direct/supervised_repro/brow.pt --anchors
python tools/direct.py audit_identity runs/direct/artist_v1/latest.pt runs/direct/supervised_repro/brow.pt --contacts
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_contacts.py -- runs/direct/supervised_repro/brow.contacts.npz
~~~

학습을 다시 하지 않고 검사할 때는 마지막 두 명령에서 `supervised_repro`를 `shape_supervised`로 바꾼다. 원본 PC의 별도 교정셋과 DINO가 있을 때만 검사에 `--calibrate`를 추가한다. 향후 다시 채집할 때는 `tools/direct_identity_views.py -- --stable 256`으로 원본 리그에서 채집하고 `patches --folder runs/direct/identity_clean --count 256`, `identity_inputs` 순으로 캐시를 갱신한다. 이전 `identity_views`는 귀 뿌리의 방향 문제로 제외했다.

**H100 판단**은 보류한다. 이번 지역별 두상 학습의 PyTorch 최대 할당은 5,000 MiB다. 이 수치는 DINO 재추론과 실시간 렌더를 합친 전체 GPU 사용량이 아니다. 3090·H100 실기는 미검증이다. 다음 단계는 학습 허가와 제작 검수를 통과한 별도 인물의 완전한 후두부, 눈꺼풀, 구강 리그 자료를 확보하고 계보별로 분리하는 일이다. 이후 가변 연결 구조 디코더와 파츠 간 접촉 손실을 비교한다. 먼저 3090에서 확장 모델의 처리량과 메모리를 재고 12시간 한도를 초과할 때만 H100을 비교한다. 이 두상 학습 루프는 최적화 상태를 재개하지 않으므로 장기 실험 전에는 옵티마이저, 스케줄러, RNG, 샘플 순서의 재개 검증을 추가한다.

## 세 번째 제작 원본과 일반화 검증

[小倉小町 원본](https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c)은 keiichiisozaki의 CC BY 4.0 공개본이다. 원본 GLB SHA-256은 `99240161060510cbefaa03e19b63ab28c3bd23356316c0edfb493b39a65a6cc1`이다. 게시자의 2026-12-13 API 스냅숏, 작가, 파일 내 출처와 라이선스, NoAI 태그 및 분할 목록을 대조했다. 작가의 다른 캐릭터 八咫みるく는 기존 자동 추출본의 탈락 기록과 원본 구조만 확인했고 훈련에 넣지 않았다.

**얼굴 조립 전용.** Komachi는 작가가 헤어로 가리는 뒤통수 부분이 열린 모델이다. 원본의 56정점 헤어 경계, 32정점 목 경계와 양쪽 28정점 눈 경계가 있다. 정적 얼굴 원본의 연결·UV 지도에만 사용한다. 원본의 얼굴과 눈 두 메시에서 모든 연결 성분을 보존했다. 좌우 눈 표면, 홍채, 하이라이트, 속눈썹, 눈썹, 위아래 치열, 혀, 피부 총 14개 파츠다. 위·아래 눈꺼풀은 내안각·외안각에서 나눈 피부 경계의 4개 정점 그룹이다. 구동 가중치나 눈꺼풀 본까지 학습한 결과는 아니다. 이 레이아웃은 `partial_assembly`로 표기한다.

원본 GLB는 삼각형이다. 같은 UV를 가진 연속 삼각형이 역방향 모서리를 공유하며 볼록성 검사를 통과하면 한 쿼드로 묶었다. 원래 대각선으로 다시 나눠 삼각형 전부의 방향과 UV를 비트 단위로 대조했다. 작가의 내보내기 전 쿼드 배치는 알 수 없다. 피부 2,184Q + 208T, 총 12,146 tris다. 정면·34도·64도·후면 135도 렌더를 확인했다. 작가의 원본 텍스처는 입력과 UV 대조 렌더에만 사용했다.

- `artist_v1`은 15,922,678 파라미터, 5,100 + 600스텝이다. Komachi 7개 학습 뷰, ±64도 별도 뷰 및 이전 두 원본까지 총 23장에 대해 면 연결 오류와 기준 대비 면 방향 반전은 0개였다. Komachi 코너 UV는 9뷰 최대 절대 오차 0.000106 미만, 면 단위 방향 반전과 0면적 0개였다. 예측 정점·코너 UV로 생성한 Blender 파일을 재열어 확인했다. Freestyle 렌더러에 중복 에지 보정 경고가 표시됐으며 별도로 저장한 원본 및 출력 면 배열의 정점 순서, 인덱스와 UV를 검증했다. 정면 색상 검수본은 모델이 추정한 UV에 원본 맵을 입혔다.
- `artist_controls_v1`은 위 체크포인트에 Gabby 연속 제어를 연결한다. 기존 72장 점검을 반복했을 때 표정 70/72, 내보내기 검사 72/72, P95 평균 0.00896이었다. 이전 실험에 쓰인 동일 입력이므로 추가 독립 표본은 아니다. 이 72장에서 실제 활성 상태 원본 대비 면 법선 불일치 120건은 모두 속눈썹에 있다.
- `generalization`은 분리한 Sprite Fright 5명 × 3뷰의 실제 피부 정점에 대해 최근접 양방향 P95 중 큰 값을 정준 박스 장변으로 나눈다. 가림·머리 절단부 및 카메라 차이가 있어 표면 오차나 납품 통과 수치로 쓰지 않는다. 연속 분기의 피부 기저 및 포즈에 따른 피부 변위가 0에 가까운지 검사하고 정적 피부만 재생한다. 두 원본 실험에서 19.65%, 세 원본에서 23.49%였다. 15/15가 학습한 캐릭터의 피부에 더 가까웠으며 세 원본 실험의 8/15는 부분 조립을 골랐다. 동일 인물의 세 시점에서 구조가 일치한 비율도 4/5에서 2/5로 하락했다. **범용 체크포인트로 선택하지 않는다.** 새로운 두상에 대한 피부 조건화와 완전한 후두부 훈련 자료가 필요하다.

~~~powershell
$py='D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install/python_embeded/python.exe'
$bl='C:/Program Files/Blender Foundation/Blender 5.2/blender.exe'
& $py tools/direct.py komachi
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_komachi.py
& $py tools/direct.py komachi --admit
& $py tools/direct.py train --joint runs/direct/gabby_mid runs/direct/einar_groom runs/direct/komachi --width 128 --sft 5100 --rl 600 --out runs/direct/artist_repro
& $py tools/direct.py evaluate runs/direct/artist_repro runs/direct/komachi
& $py tools/direct.py infer runs/direct/artist_v1/latest.pt runs/direct/komachi/view_64.png runs/direct/uv_repro
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- runs/direct/uv_repro
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_komachi.py -- --prediction runs/direct/uv_repro
& $py tools/direct.py continuous --joint runs/direct/artist_v1/latest.pt --facial --steps 3200 --rl 500 --orientation 2 --out runs/direct/artist_control_repro
& $py tools/direct.py generalization runs/direct/artist_v1/latest.pt runs/direct/artist_controls_v1/best.pt
~~~

앞 세 개 명령은 원본 GLB, `data/raw/direct_review/0e89f327.json`, 분할 스냅숏이 있는 이 PC에서만 실행한다. 준비된 학습 묶음에는 세 계보의 pack과 사용 내역을 포함했다. 원본·스냅숏·교정셋과 원본 텍스처는 넣지 않았다. 연속 제어용 tar에는 `artist_v1`과 `mid_v2` joint 체크포인트가 있다.

## 후속 실험 facial_v1

`runs/direct/facial_v1`은 중립, 좌우 깜빡임, 좌우 눈썹 올림, 입 벌리기, 좌우 미소까지 8개 상태를 출력한다. 저장한 Blender 파일은 **Scene Properties → Custom Properties**의 7개 채널로 움직인다. 입 표면 개폐를 의미하는 MouthOpen은 JawOpen 본이나 구강 생성이 아니다. Gabby의 실제 눈 시트와 속눈썹이 닫히며 별도 눈꺼풀은 없다. 세 방향의 시선이나 홍채 텍스처는 복원하지 않는다.

- `mid_v2`가 학습한 8차원 코드에서 두 원본의 학습 뷰별 코드를 평균해 연결 예측용 코드 두 개를 고정했다. 추론 이미지와 가장 가까운 코드를 수량·면·기본 좌표 디코더에 준다. 이 실험에서 연결은 사실상 두 가지로 한정된다. 연속 제어는 Gabby 타입에만 적용한다. Einar에는 기존 제어가 남는다.
- Gabby 오리지널 리그에서 눈 간격, 눈 높이·세로 크기, 눈썹 양쪽 위치, 입 위치와 세로 크기를 조절해 224개 조건을 만들었다. 실제 원본과 모든 파츠의 면 배열이 일치하는 샘플만 받는다. 각 조건을 중립·한쪽 눈 감기·입 동작으로 렌더했다. `controls`는 초기 눈 감김 실험이며 최종 `--facial`은 `closed`, `facial` 및 중립을 쓴다. 최종 학습 160조건 480장, 체크포인트 선택 32조건 96장, 개발 중 진단 32조건 96장이다. 각 조건에서 8개 정점 상태를 샘플링한다. 나머지 24조건 72장은 별도 난수 시드 349507부터 생성한 새 점검셋이다. 모두 **한 계보**다.
- 고정된 DINOv2 ViT-L/14 reg4의 12·23번째 블록에서 24×24 위치 특징을 뽑는다. [Deep ViT Features as Dense Visual Descriptors](https://arxiv.org/abs/2112.05814)의 국소 대응 아이디어를 참고했다. 5부위 투영 중심의 확률분포, 입 주위 3×3 특징과 전역 정보를 이용한다. 학습 조건에서만 산출한 32성분 선형 기저에 대한 계수를 예측하고 기본 좌표와 더해 8개 상태를 동시에 출력한다. 이 경로는 학습한 두개골 형태를 바꾸지 못한다.
- `loss = 1200 × 정점 MSE + 25 × 중심 MSE + 0.2 × 히트맵 KL + 0.15 × 표정 CE + 2 × 법선 손실`을 썼다. 법선 손실은 훈련 중 방향이 민감한 면에서 평균 단위 법선과 예측 방향의 내적이 0.4보다 작을 때 제곱 벌점을 준다. 마지막 500스텝에는 후보 표정의 가중 정점 RMSE에 -20을 곱해 8회 샘플링하고 RLOO 손실 ×0.02를 더했다. 기존 `mid_v2`에는 이미 연결·수량 RL이 적용돼 있다. 추가 제어 학습의 dev 선택은 2,000스텝 `best.pt`였으며 제어 RL 전이다. 제어 RL까지 마친 3,200스텝은 `last.pt`다.

### 검증 결과와 해석

- 새 72장 `best.fresh.json`에서 72장 모두 면 인덱스와 길이가 이 캐릭터의 원본과 일치했다. 표정은 70장, 실제 내보내기 검사도 70장, 둘 다 통과한 입력은 **68장**이다. 두 건의 오분류는 오른쪽 깜빡임을 왼쪽으로, 오른쪽 미소를 중립으로 읽은 결과다. 다른 두 건은 속눈썹 법선 방향이 학습 평균과 반대여서 차단했다. 입력별 예측 표정의 원본 대비 방향 불일치는 총 118면이다. 이 수치는 학습 평균 대비 방향 검사와 다르며 자체 관통이나 모든 면 접힘 검사를 대신할 수 없다.
- 움직이는 8부위에서 대응 정점 L2 거리 P95를 부위별로 구한 뒤 입력과 부위에 동등한 가중치를 줬다. 활성 상태는 기존 0.07058 → 0.00930이다. 중립·가동 8개 상태 전체는 0.00806, 같은 종류의 표정을 유지하며 다른 조건의 이미지 특징으로 바꾼 대조군은 0.06456이다. 정준 좌표 단위이며 얼굴 높이로 나눈 수치가 아니다. 눈 감김 시 최대 세로 폭 / 중립 가로 폭 0.0141, 반대쪽 눈 세로 폭 상대 변화 최대 1.2e-7, 입을 벌린 상태의 세로 폭 오차 최대 1.37%다. 셰이더 및 레이어 관통 검증은 남아 있다.
- 추가 RL이 끝난 `last.fresh.json`은 표정 71/72, 평균 정점 P95 0.00804이나 학습 평균 대비 방향 이상 7건이 4장에 걸쳐 발생했다. 같은 시점까지의 지도 전용 대조군이 없는 비교이므로 RL의 인과 효과로 해석하지 않는다.
- 다른 계보의 Ellie, Phil, Rex, Victoria 4개 정면 이미지에서 동일 고정 카메라로 투영한 눈·눈썹·입 중심과 수동 표시 위치의 평균 거리는 약 37.38 → 30.06 px였다. 448 px 기준이며 카메라 정렬 오차도 포함한다. Jay는 Einar 레이아웃이 선택되어 연속 제어 평가에서 제외했다. `best.audit.json`에 5개 사례를 모두 기록했다. 같은 토폴로지 예측에 성공해도 새 인물의 닮음과 새 위상 생성은 통과하지 못했다.
- `neutral`, `blink`, `mouth`는 새 조건 0번의 서로 다른 세 입력에서 생성했다. 각 `head.blend`에서 면과 제어 좌표를 다시 읽고, 7채널을 각 0.25·0.5·0.75·1로 바꿔 중립 포함 29번 재생했다. `driver_replay.json`에 평가 정점과 의도한 보간의 최대 차이를 기록한다. `neutral/wire.png`는 Blender에서 실제 모서리를 마킹해 렌더한 결과다.

### 실행

~~~powershell
$py='D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install/python_embeded/python.exe'
$bl='C:/Program Files/Blender Foundation/Blender 5.2/blender.exe'
$joint='runs/direct/mid_v2/latest.pt'
$control='runs/direct/facial_v1/best.pt'
& $py tools/direct.py infer $joint runs/direct/native_views/fresh/closed/frame_0000.png runs/direct/example_blink --device cuda --controls $control
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- runs/direct/example_blink
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_review.py -- --wire runs/direct/example_blink
& $py tools/direct.py audit_controls $joint $control --fresh
~~~

DINO 경로는 `total_head/geometry.py`의 `TOTALHEAD_DINO_ROOT`와 SHA-256으로 확인한다. 오프라인 재학습은 `python tools/direct_bundle.py --continuous`로 만든 `totalhead_continuous.tar` 및 체크섬을 이용한다. 기본 전송본과 달리 이 확장 전송본에는 joint 체크포인트, Gabby 제어 샘플, 패치 캐시가 있다. 새 점검셋과 별도 계보·원본 blend는 없다. 원격에서 빈 디렉터리에 풀고 `python tools/direct.py continuous --facial --steps 3200 --rl 500 --orientation 2 --out runs/direct/facial_repro`를 실행한다. 캐시만 쓰는 학습에는 DINO 설치가 필요하지 않다. 새로운 이미지 추론과 `--fresh`는 DINO가 필요하다. 이 짧은 추가 학습에는 중간 재개가 없으며 아래 재개 옵션은 joint 학습용이다. H100 실행은 확인하지 않았다.

원본에서 캐시를 재생성할 때는 아래의 Gabby 제어망 추출을 먼저 끝낸 뒤 같은 Blender 실행 옵션에서 `-P tools/direct_native_views.py -- 224`, `-- --controls 224`, `-- --closed 224`, `-- --facial 224`, `-- --fresh 24` 순서로 실행한다. `tools/direct.py patches --folder`로 `runs/direct/native_views` 및 그 아래 controls, closed, facial 각각을 처리한다. 훈련 및 검증 폴더를 섞지 않는다.

## 실제 학습 자료

| 계보 | 사용한 자료 | 용도 |
|---|---|---|
| [Gabby v3](https://studio.blender.org/characters/gabby/v3/) | Gabby (Settlers), Blender Studio / Blender Foundation, published by Demeter Dzadik. CC BY 4.0 | 승인된 인테이크에서 정면과 좌우, 양쪽 Blink와 BrowUp 각 한 장을 학습. 74도 측면 한 장은 뷰 검증 전용. 양쪽 속눈썹만 원본 Subsurf 직전 제어망으로 다시 평가. 나머지 부분은 5개 상태에서 기존 좌표와 대조 |
| [Einar v1](https://studio.blender.org/characters/einar/v1/) | Einar Rig (CC-BY) Blender Foundation \| studio.blender.org | 공식 Charge 파일을 내려받아 정면과 ±33도, 좌우 Blink를 학습. 64도 한 장은 뷰 검증 전용. 머리와 구강, 눈 관련 제어망, 모발 곡선과 굵기, 원본 DEF-Eyelid 그룹을 분리. 모발은 각 가닥의 첫 점을 기준으로 좌우 구분 |
| [Ellie v1](https://studio.blender.org/characters/ellie/v1/) | Ellie (Sprite Fright), Blender Studio, CC BY 4.0 | TotalHead에서 훈련 금지된 다른 계보. 별도 교정 전용. 전송 파일에서 제외 |

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 출처와 변경 기록은 각 pack의 source.json 및 전송본 CREDITS.txt에 있다. 원본과 렌더를 외부로 전송하지 않았다. Einar는 Blender 5.2에서 자동 실행을 끄고 열 때 원본 속성·보조 드라이버 경고가 있다. 얼굴 텍스처와 displacement를 압축에서 풀어 재렌더한 결과만 사용했다. 팔·도구 관련 누락 경고는 남는다.

`D:/coloso강의자료`에서 Mint 단계별 파일, StyleA, StyleC를 확인했다. 박상우·minust 동봉 PDF 21개 텍스트 검색에서 별도 모델 학습 허가를 찾지 못했다. [콜로소 FAQ](https://coloso.co.kr/info/faq)의 강의 자료 사용 범위, 기존 OQ-05의 마스터 용도, StyleC의 dev 지정을 구분한다. 이번 학습과 전송본에 포함하지 않았다. [StyleA 안내문이 연결한 원출처](https://studio.blender.org/training/stylized-character-workflow/base-meshes/)는 제작용 베이스 메시이며 완성된 독립 캐릭터 정답으로 세지 않았다. Anna의 게임 추출물, Rain, Snow, Amarillo 등은 제외했다.

## 구조

- `JointHead`는 192×192 RGB를 공간 배치를 유지한 CNN과 LoRA 선형층으로 인코딩한다. 8차원 연속 코드와 표정 분포를 출력한다. 코드와 표정 one-hot의 외적으로 절대 좌표를 예측한다. 추론 입력에 원본 정점, 고밀도 메시, 포인트클라우드, 템플릿 피팅을 쓰지 않는다.
- 슬롯마다 정점 수·면 수를 2바이트 분류로 예측한다. 길이 0으로 없는 파츠를 표현한다. 슬롯별 한도는 학습 코퍼스 최대치다. 학습하는 면 쿼리에 이미지 코드로 채널별 배율·편향을 적용한 뒤 코너 네 개 각각의 로컬 정점 번호를 두 자리 분류로 예측한다. 0번 코드는 삼각형의 빈 네 번째 코너다. 모든 면은 병렬로 생성하며 정점과 면 순서에 민감하다.
- 부품 길이가 학습 레이아웃과 일치하면 체크포인트의 파츠 순서, 지원 제어, 가닥 경계, 정준 변환과 출처를 사용한다. 가닥 경계를 새로 만들지 못한다. 신규 메시 레이아웃은 Neutral만 허용하고, 필수 슬롯 누락이나 잘못된 포인터는 출력 전에 거부한다. 연결 자체의 다양체성은 구조적으로 보장되지 않는다.
- 피부와 공유하는 눈꺼풀은 네 개의 정점 그룹으로 예측한다. Einar의 눈썹·속눈썹은 곡선 위치와 굵기를 회귀한다. Gabby에는 별도 눈꺼풀이 없고 눈 시트와 속눈썹이 함께 닫힌다. 눈동자는 원본 셰이더의 일부로, 이 모델이 생성하지 않는다.
- 지도 손실은 파츠별 동일 가중 좌표 MSE ×100, 코너·파츠 길이·표정 CE, 동일 계보 이미지 코드의 분산 ×0.2, 가능한 경우 눈꺼풀 가중치 MSE ×100과 굵기(×1000) MSE의 합이다.
- [QuadGPT](https://arxiv.org/abs/2509.21420)의 네이티브 면 생성 및 위상 보상 문제를 참고했다. 구현한 RL은 [REINFORCE leave-one-out](https://arxiv.org/abs/2402.14740)이다. 지도 손실에 정책 손실 ×0.05를 더한다. 온도 2에서 같은 관측당 8개 행동을 뽑고 각 샘플의 다른 7개 보상 평균을 baseline으로 뺀다. 표정은 파츠 균등 정점 거리와 미지원 동작 벌점, 면은 512개 행에서 정답 유향 모서리 비율과 네 코너 일치, 길이는 슬롯별 두 길이 일치를 보상한다. RL 구간에서 이미지 코드와 인코더를 고정한다. 전역 루프 연속성과 관통, 리그 품질을 독립적으로 판정하는 보상은 아직 없다.

## 결과

RTX 5070 Ti, PyTorch 2.8.0+cu128, seed 73, 12,495,628 파라미터. `mid_v2`는 3,200 지도 + 500 지도·RL, 학습 루프 약 49초, PyTorch peak allocated 669 MiB였다. `mid_ablation`은 동일 모델과 총 3,700스텝의 지도 전용 대조군이다. 12개 학습 이미지와 2개 뷰 검증에서 두 실행 모두 면 인덱스 오답 0, 원본 대비 면 법선 방향 반전 0, 제어 분류 14/14다.

| 미학습 시점 | 최대 정점 오차 지도 → RL 혼합 | 기대 면 보상 지도 → RL 혼합 | 파츠 / 메시 예산 |
|---|---|---|---|
| Gabby | 0.000756 → 0.000670 | 1.95265 → 1.97068 | 10개, Skin 2,816Q, 합산 11,126 tris |
| Einar | 0.001003 → 0.000789 | 1.92863 → 1.95398 | 16개, Skin 4,522Q, 모발 곡선 제외 30,428 tris, 예산 초과 |

정점 오차는 정준 좌표에서 일대일 L2 최대값이다. 기대 면 보상은 온도 2의 코너 확률로 계산하며 최대 2다. 각 `audit_*.json`의 latest끼리 비교한다. 단일 seed에서 마지막 500스텝의 인코더 동결 효과와 RL 효과를 분리할 수 없다. Blender 5.2로 예측 NPZ만 읽어 저장한 뒤 재열어 면, 곡선, 제어 정점과 눈꺼풀 그룹을 확인했다. `roundtrip.json` 및 `clay.png` 참고. 미세 삼각형 접힘, 슬롯 간 관통, UV, 텍스처, 전 채널 동작, 엔진 검증, 아티스트 승인은 미확인이다.

Ellie의 세 시점은 전부 Gabby 레이아웃으로 분류했다. 정면·좌·우 피부 정점 최근접 거리의 양방향 P95 중 큰 값 / 정준 박스 장변은 각각 지도 전용 12.21%, 10.82%, 13.68%, RL 혼합 15.91%, 11.08%, 13.53%였다. 이는 표면 거리나 AC-01 통과 수치가 아니다. 포즈 오분류는 줄었지만 형상 일반화는 개선되지 않았다. `ellie_calibration.json`은 본학습 중 선택에 쓰지 않았다.

## 실행

작업 위치는 `models/total-head`다. Windows에서는 아래 Python으로 실행했다. 일반 Python에서는 `python tools/direct.py ...`도 동작한다. 정사각형에 머리가 중심에 오도록 자른 RGB를 사용한다. 임의 원화에는 과적합 위험이 크다.

~~~powershell
$py='D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install/python_embeded/python.exe'
$bl='C:/Program Files/Blender Foundation/Blender 5.2/blender.exe'
& $py tools/direct.py infer runs/direct/mid_v2/latest.pt runs/direct/einar/N_64.png runs/direct/example
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- runs/direct/example
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_review.py -- runs/direct/example
~~~

기존 인테이크와 추출 원본이 있는 이 PC에서 pack을 다시 만드는 명령이다. 원본을 수정하지 않는다. `tools/direct_einar.py`는 공식 ZIP의 blend와 textures 폴더를 `data/raw`에 함께 푼 상태를 전제로 한다. 기존 pack을 재작성하면 hash가 달라질 수 있어 실행 재개에는 기존 pack을 보존한다.

~~~powershell
& $bl -b --factory-startup --disable-autoexec ../rig-graph-head/runs/sheet-eye-intake/sources/studio-gabby.blend --python-exit-code 1 -P tools/direct_gabby.py
& $py tools/direct.py data --mid
& $bl -b --factory-startup --disable-autoexec data/raw/einar_release_v1.blend --python-exit-code 1 -P tools/direct_einar.py
& $bl -b --factory-startup --disable-autoexec data/raw/einar_release_v1.blend --python-exit-code 1 -P tools/direct_einar.py -- --render
& $py tools/direct.py data --einar
& $py tools/direct.py calibration runs/direct/mid_v2/latest.pt
& $py tools/direct_bundle.py
~~~

학습을 재현할 때 `--deterministic`을 첫 실행과 재개 양쪽에 붙일 수 있다. 로컬에서 실제 두 pack으로 지도 4스텝과 RL 2스텝을 실행했다. 스트리밍으로 1스텝 직후 저장한 뒤 재개한 실행과 메모리에 모두 올려 연속 실행한 실험의 최종 파라미터 최대 절대 차이는 이 옵션에서 0이었다. 옵션을 끈 동일 비교에서는 약 0.00012였다. 다른 하드웨어에서 비트 단위 재현을 보장하지 않는다.

## 원격 3090 및 H100

현재 두 계보 학습에 H100 대여는 불필요하다. `runs/direct/transfer`의 tar.gz와 sha256을 함께 이동할 수 있다. Blender, 원본, 교정셋, 학습 가중치는 들어 있지 않다. Linux 단일 GPU에서 CUDA 지원 PyTorch, Python 3.12, numpy, pillow, scipy 환경을 준비한 다음 빈 작업 디렉터리에서 아래 절차를 사용한다.

~~~bash
sha256sum -c totalhead_direct.tar.gz.sha256
tar -xzf totalhead_direct.tar.gz
python -c 'import torch; print(torch.__version__,torch.cuda.get_device_name())'
python tools/direct.py train --joint runs/direct/gabby_mid runs/direct/einar_groom --sft 3200 --rl 500 --width 96 --minutes 660 --out runs/direct/repro
python tools/direct.py evaluate runs/direct/repro runs/direct/gabby_mid
python tools/direct.py evaluate runs/direct/repro runs/direct/einar_groom
~~~

- 같은 출력 경로와 인자를 유지한 채 `--resume`을 추가한다. 250스텝마다, 단계 경계와 시한에서 optimizer, scheduler, RNG를 포함한 latest.pt를 교체한다. 기본 시한 660분, 최대 690분이다. `--stream`은 업데이트마다 대상 pack만 읽는다.
- 후보를 늘릴 때는 같은 캐릭터의 강의별·텍스처별·포즈별 파일을 같은 계보에 둔다. 추가 source.json에는 원본 SHA-256, 라이선스, 출처·변경 기록, production_review, training_rights_evidence, split=train을 기록한다. 훈련 전 실제 근거를 검수한다. pack.npz에는 RGB [B,3,192,192] 범위 [-1,1], 정준 좌표 [P,V,3], 로컬 인덱스 [F,4], 제어 ID [B]를 images, vertices, faces, labels로 넣는다. poses 첫 항목은 Neutral, parts 첫 항목은 Skin이다. 형상이 다른 계보는 별도 pack으로 만든다. 독립 dev/test는 학습 명령에 넘기지 않는다.
- 본학습 전에는 독립된 아니메풍 제작 원본을 추가하고, 제작자가 붙인 눈·입 루프와 UV 심, 접촉·가동 마스크를 보존하는 라벨이 필요하다. 현재의 8차원 코드와 원본 인덱스 순서 의존성을 완화하려면 파츠별 정준 순서, 이미지 패치 조건화, 인접 면 공유 경계 제약을 순차 비교한다. 미학습 가족에서 실루엣 IoU 0.95 이상, 눈·입 곡선과 슬롯 표면 P95 0.02D 이내, 포즈 관통·퇴화·위상 파손 0을 검증하고 블라인드 제작 검수를 거친다.
- 코퍼스 확장 뒤 3090에서 먼저 1,000스텝을 측정한다. 단일 GPU 메모리나 12시간 세션당 처리량이 병목일 때만 H100 한 대에서 같은 설정으로 측정한다. 시간 추정식은 남은 업데이트 수 × 워밍업 이후 초/스텝이며 체크포인트와 검증 시간은 별도다. 멀티 GPU 및 H100 실행은 검증하지 않았다.
