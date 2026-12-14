# 공개 모델 재현 환경

Windows, RTX 5070 Ti, Python 3.12.10 / PyTorch 2.8.0+cu128를 기준으로 했다. PartCrafter와 SOAP의 공식 파이프라인은 별도 환경이다. 원본 코드와 체크포인트를 썼다는 말과 **그 코드 일부를 가져와 새 과제로 훈련했다**는 말을 구별한다.

| 경로 | 사용한 구현 | 변경과 범위 |
|---|---|---|
| 다중 파츠 형상 사전 | [PartCrafter](https://github.com/wgsxm/PartCrafter/tree/3d773bf02fad51c7ab31a5615573fec93b287b30), [객체 가중치](https://huggingface.co/wgsxm/PartCrafter/tree/69a0ffc1dad5e48e7e5ed91c0609f2b1276eb31f), MIT | 공식 4슬롯 공동 denoising, 50스텝, CFG 7, seed 0; 슬롯마다 VAE로 표면을 추출한다. 슬롯 번호는 해부학 라벨이 아니다. 얼굴 입력만 사용한다. |
| 인물 다중 시점 대조 | [SOAP](https://github.com/TingtingLiao/soap/tree/c94f718efbdf0abdd8bbe9e34e67737744f1310f), [RGB 가중치](https://huggingface.co/Luffuly/head-mvimage-diffuser/tree/dd413e223f895f683cb5814544d26d6a96f55f32) | 공개 RGB 확산 단계만 로컬 추론. RGB 가중치의 MIT 표기를 normal 가중치·FLAME·별도 데이터 이용권으로 확대하지 않는다. SOAP의 완전한 메시나 리그를 얻었다고 하지 않는다. |
| RGB → 부위별 체적장 | [Occupancy Networks](https://github.com/autonomousvision/occupancy_networks/tree/406f79468fb8b57b3e76816aaa73b1915c53ad22), MIT | `DecoderCBatchNorm`과 다섯 조건부 residual block을 직접 불러온다. 이미지 특징은 동결 DINOv2이며, 마지막 출력층·감독을 여섯 표면장, 일곱 역할과 열 개의 변위로 변경했다. 얼굴 디코더 가중치는 새로 학습했다. |
| 생성 형상 사전 + RGB → 보정 체적장 | [Convolutional Occupancy Networks](https://github.com/autonomousvision/convolutional_occupancy_networks/tree/838bea5b2f1314f2edbb68d05ebb0db49f1f3bd2), MIT | 공식 `UNet3D`/`LocalDecoder`를 가져와 생성된 네 무명 슬롯의 순서에 무관한 체적 특징과 DINO 특징에 조건화한다. 피부장에 생성 사전 SDF의 skip connection을 두었다. 작가 메시를 추론 입력으로 넣지 않는다. Python 환경에서 선택적 KDTree import는 SciPy로 해결하며 이 트리는 네트워크 forward에서 호출되지 않는다. |
| 정적 메시 → 의미/표정 | [DiffusionNet](https://github.com/nmwsharp/diffusion-net/tree/b1019b049597711d10259ce28250f7dfc4335a2b), MIT; [RigAnyFace](https://wenchao-m.github.io/RigAnyFace.github.io/)와 비교 | 공식 DiffusionNet의 학습 가능한 확산 시간과 spectral block을 그대로 사용한다(세 블록, tangent gradient branch 미사용). 분리 성분 간 문맥, 면 역할·변위 머리와 학습 함수는 별도 구현이다. RigAnyFace 공식 모델이나 가중치를 사용한 것이 아니다. |

## 재현

데이터 계약과 RGB 토큰은 `data/paired-native-film-anime` 및 `runs/native-head-film-anime/pack`을 사용한다. 원본 이미지, 가중치, 소스 체크아웃이 없는 시스템에서 이 명령들만 실행할 수 있는 것은 아니다. 원본 체크아웃은 위 커밋에서 고정하고 `ONET_SRC`, `CONVONET_SRC`, `DIFFNET_SRC`에 경로를 설정한다. `DIFFNET_DEPS`는 격리 설치한 `potpourri3d==1.4.0`과 `robust-laplacian==1.1.0`을 가리킨다. 그 밖에 NumPy, SciPy, scikit-learn, scikit-image, Open3D, Numba, Pillow, threadpoolctl 및 PyTorch가 필요하다. 원본 체크아웃의 라이선스·저작권 고지를 유지한다. Linux 3090은 실측하지 않았다.

모델 디렉터리에서 새 출력 경로를 사용한다. 예시의 `runs/repro` 부모만 미리 만들 수 있다.

```powershell
$corpus = 'data/paired-native-film-anime'
$pack = 'runs/native-head-film-anime/pack'
python published_rig/ops.py $corpus runs/repro/rig-ops
python published_rig/rig.py $corpus runs/repro/rig-ops runs/repro/diffusionrig --epochs 100
python published_rig/measure.py $corpus runs/repro/diffusionrig
python published_rig/field_data.py $corpus runs/repro/queries
python published_rig/field.py $pack runs/repro/queries runs/repro/fields --epochs 5
python published_rig/extract.py runs/repro/fields/epoch-05.pt "$corpus/rain-v4/view-front.png" runs/repro/rain
python published_rig/oracle_grid.py $corpus runs/repro/representation-diagnostic
```

PartCrafter 실행 산출물은 `runs/pretrained-parts-worker/`에 있다. 원본 모델의 +Y up/+Z front를 `(x,-z,y)`로 Blender에 맞추며 각 생성 헤드 **자체**의 바운딩박스로 정규화한다. 학습용 사전도 정답 머리가 아닌 RGB 추론으로 생성한다. `prior_grid.py`를 각 `parts.npz`에 적용해 `<id>.npz`를 만든 뒤 `normal_data.py`, `fusion.py`, `extract_fusion.py`를 실행한다. 생성 과정의 머리 크기는 정규화 단위이지 미터 단위가 아니다.

```powershell
python published_rig/normal_data.py $corpus runs/repro/queries runs/repro/normals
python published_rig/prior_grid.py runs/pretrained-parts-worker/rain-v4/parts.npz runs/repro/grids/rain-v4.npz
# 같은 규칙으로 모든 학습 캐릭터의 생성 사전을 변환한다.
python published_rig/fusion.py $pack runs/repro/queries runs/repro/normals runs/repro/grids runs/repro/fusion --epochs 12
python published_rig/extract_fusion.py runs/repro/fusion/epoch-12.pt "$corpus/rain-v4/view-front.png" runs/repro/grids/rain-v4.npz runs/repro/fusion-rain
```

## 형태가 다른 눈과 쿼드 루프를 내는 차트 모델

[AtlasNet](https://github.com/ThibaultGROUEIX/AtlasNet/tree/c9aba65c670182b71ff55afc5fadcea9e43eecd8)의 공식 `Mapping2Dto3D` 본체(MIT)를 사용한다. 원 논문의 원가중치가 아니라 작가 머리로 학습한 조건부 위치 지도다. UV/각도는 함수의 입력 도메인이며, 추론에서 변형할 작가 메시를 제공하지 않는다. 피부·광학부·작은 부위의 방향별 교차 거리, 영역과 동작을 예측하고, 차트 경계에서 열린 시트 또는 이중 폐곡면을 컴파일한다. 체적형 눈에는 피부에 용접되는 고리 4개와 자유연을 생성한다. 마지막 모델에는 **훈련 계열 차트만으로 계산한 4축 통계적 사전**이 있다. 모든 가능한 토폴로지를 데이터에서 발견하는 모델은 아니다. `periorbit.py`는 눈매 기준 좌표에서 능선회귀로 홍채 영역·눈썹·윗눈선을 추정한다. 홍채 재질 경계는 눈 표면의 변을 나눠 공유하고, 윗눈선 뿌리는 생성된 자유연에 바인딩한다. 셰이더로 표현하는 동공을 독립 홍채 메시로 바꾸지 않는다. 셰이더 시선 자체는 이번 평가 범위가 아니다.

`ATLAS_SRC`는 위 소스 폴더다. `chart_data.py ... --posterior`에서 원본으로부터 방향별 차트와 보이는 개구를 추출한다. `atlas.py ... --epochs 48 --rank 4`로 학습한다. 이 분기만 CC BY 4.0의 Gabby를 추가하며, `gabby-tokens.npy`는 기존 인코더로 정렬된 `view-*.png`를 `prepare.encode`한 결과다. 학습에는 Gabby 정면·좌우만 포함한다. `compile_atlas.py`에서 기본 생성과 구조 컴파일을 검사하고 `infer_head.py`에서 같은 RGB로 작은 부위까지 생성한다. 실행 예(새 출력 경로):

```powershell
python published_rig/infer_head.py runs/atlas-face-balanced/epoch-48.pt runs/atlas-head-final/orbit.npz portrait.png runs/new-chart-head
```

추론 결과 `prediction.npz`에는 정점·면·역할·파트·10개 변위 열이 있다. 모든 변위가 작동하는지 검증한 것은 아니며 특히 구강 내부·입술 접촉·셰이더 시선은 납품 보증이 없다. 편집용 게임 에셋으로 승인하지 않는다.

눈 가시성은 448²에서 재질 투명도 없이 실제 삼각형을 깊이 검사한 진단이다. 중립·완전 감기 및 좌우·정면/±35°를 분리한다. 오프라인 원본-타깃 검사는 end-to-end 이미지 추론과 합산하지 않는다. 전체 표면 거리, 광학부 잔류, 분리 부위, 표정 중간 프레임, 와이어 흐름과 제작 품질은 별개의 게이트이다.
