# 마녀 컨셉 → 눈 생성: 실행 상태

**마녀 눈의 실제 3D 가동 데모:** [3.5초 영상](../../../runs/witch-eye-release/rig/Witch_EyeRig.mp4) · [입력/중립/와이어/표정](../../../runs/witch-eye-release/rig/Witch_EyeRig_Review.png) · [편집용 Blender](../../../runs/witch-eye-release/rig/Witch_EyeRig.blend) · [애니메이션 GLB](../../../runs/witch-eye-release/rig/Witch_Eyes_Motion.glb).

이 데모는 **마녀 정면 가이드 + 기존 제작 얼굴 + 절차적 리그**를 사용하는 하이브리드다. 얼굴 전체가 학습 모델에서 나온 것이 아니다. TOPOS 경로는 별도 연구이며 이 결과에 쓰지 않는다.

| 단계 | 입력 → 산출물 | 상태와 해석 |
|---|---|---|
| T1 마녀 이미지 눈 관측 | 안경 없는 마녀 정면 전신 가이드 → [양쪽 눈 확대](../../../runs/witch-eye-observer/contact_sheet.png), [곡선·가림 상태](../../../runs/witch-eye-observer/original/observation.json) | **실행됨.** 수동 핀·학습 가중치 없이 차가운 홍채색, 피부, 경계 대비를 이용하는 CPU 방식이다. 새 캐릭터의 자동 분할 모델은 아니다. 원본·75% 축소·반전·62.5% 축소+반전의 점검은 별도 실행에서도 같은 결과가 나왔다. 변환 간 최대 눈꺼풀 곡선 거리 p95는 0.68 px, 홍채 색 영역 중심 이동은 최대 0.30 px(원본 픽셀). 정답 대비 정확도가 아니다. [모자와 안경이 있는 본 콘셉트 시트](../../../runs/witch-eye-primary-sheet/observation.json)는 검출하지 못했다. 가려진 부분과 속눈썹/아이라인 구분을 확정하지 않는다. |
| T2 마녀 형상 생성 | 양안 중심으로 자동 얼굴 crop → [MoGe 표면 깊이](../../../runs/witch-eye-depth/depth-review.png), [TOPOS 생성 기록](../../../runs/witch-topos-7301/sample.json) | **부분 실행.** 깊이는 단안 추정이고, 검출 곡선에 깊이를 붙인 것만으로 피부·안구가 분리되지 않는다. TOPOS-DiT는 별도의 사전학습 고정 토폴로지 머리 모델이며 자체 Rig-Graph Head가 아니다. seed 7301, 50 step, CFG 3, 로컬 RTX 5070 Ti에서 `1513×32` 잠복 코드를 생성했다. 같은 노이즈에서 양쪽 눈 영역을 평탄화하면 상대 L2가 0.09255였다. 입력 민감도 확인이지 눈의 해부학적 정확도 검증이 아니다. |
| T2 재개 | 저장된 `witch-latent.npy` → 정적 OBJ | **차단.** 공식 VAE 다운로드가 Google Drive 쿼터 초과. 크기·해시가 일치하는 사본은 확보하지 못했다. 디코더가 없거나 다르면 OBJ를 쓰지 않는다. 공식 제작용 머리 그래프는 24,049정점에서 1,513 잠복 노드까지 실제 가중치 없이 조립 확인했다. 가중치를 사용한 OBJ 디코딩은 미검증이다. |
| T3 이미지 기반 눈 재구성·가동 | 정면 관측 + MoGe 깊이 + 승인된 마녀 얼굴 복사본 → 새 눈꺼풀·속눈썹·blink/시선/눈썹 제어 | **Blender에서 동작.** 기존 눈꺼풀 가동 키를 복사하지 않는다. Akane 파생 얼굴의 이웃 피부, 흰자·홍채 및 눈썹 메시 원형을 재사용한다. 관측한 눈매를 따라 한쪽당 6개 링과 32정점 자유연을 구성한다. 양쪽 신규 피부 면은 총 384개다. 홍채는 입력에서 보이는 색과 제작 아틀라스의 디테일을 조합한다. 가려진 윤곽·동공·반사광 및 닫힘 궤적에는 제작 규칙이 들어간다. |

### 확인한 동작

- `Witch • eye controls`의 사용자 속성에서 좌우 `Blink`·`Raise`, 공통 `Gaze.X/Z`를 조절한다. 타임라인 1–84프레임에 제어 예시가 있다. 저장된 씬을 새 Blender 5.2.1 프로세스에서 열어 재생 및 렌더했다.
- [가시성 검사](../../../runs/witch-eye-release/rig/visibility.json): 정면·좌우 35° 각각에서 중립 및 대각 4방향을 검사한다. 렌더 전에 양쪽 홍채의 실제 변형 후 중심이 요청한 X·Z 방향으로 움직였는지도 확인한다. 닫힌 15개 조건 모두 홍채/흰자 노출 0픽셀이다(800×450의 75% 해상도, Blender로 다시 읽은 PNG의 채널 임계값 0.1). 전 프레임 3D 충돌 보증은 아니다. [GLB 재임포트](../../../runs/witch-eye-release/rig/glb-check.json)에서 클립 1개, 중간값, 편측 감기 및 양방향 시선이 유지되는지 확인한다. Unreal과 다른 캐릭터는 미검증이다.
- 현재 경계 입력은 안경 없는 정면 이미지이며, 머리 모델에서 눈을 찾아주는 범용 학습 디코더는 아니다. 데모용 복사본은 이 마녀 작업에만 사용하며 학습/논문 데이터 승인으로 보지 않는다.

### 같은 설치에서 데모 실행

모델 디렉터리에서 [실행 스크립트](../../../build_eye_demo.ps1)에 원본 이미지와 **아직 없는** 결과 디렉터리를 넘긴다. `-Carrier`는 SHA-256으로 고정한 기존 제작 얼굴, `-ArtistAtlas`는 그 홍채 아틀라스다. 기본 경로는 이 작업의 Windows 환경이며 로컬 MoGe 체크포인트, Comfy Python, Blender, uv, ffmpeg가 필요하다.

```powershell
./build_eye_demo.ps1 -Image "$HOME/.game-assets/characters/crimson_witch/modeling/references/base_front_apose_00001_.png" -Out runs/eye-demo-new
```

## 독립된 TOPOS 실험 재개

현재 소스의 모델 디렉터리에서 실행한다. 새 결과 디렉터리를 사용한다. 아래 `$py`는 PyTorch 2.8.0+cu128가 있는 로컬 Python 3.12.10, `$topos`와 `$moge`는 각 업스트림 소스 디렉터리다. 실행한 커밋은 [TOPOS `581ad9e`](https://github.com/ymxbj/TOPOS/tree/581ad9e218cc7559072960ea44464014c808cef3), [DINOv2 `7764ea0`](https://github.com/facebookresearch/dinov2/tree/7764ea0f912e53c92e82eb78a2a1631e92725fc8), [MoGe `74fbce0`](https://github.com/microsoft/MoGe/tree/74fbce054ebed49800de42d0ad0e83495065719a)이다. TOPOS 코드·VAE·DiT·동봉 토폴로지는 배포자 [라이선스](https://github.com/ymxbj/TOPOS/blob/581ad9e218cc7559072960ea44464014c808cef3/LICENSE)를 확인했으며 DINO와 기타 의존물에는 별도 조건이 있다. 다른 원본을 학습/논문용으로 등록하지 않았다.

```powershell
$cache = "$env:LOCALAPPDATA/3ho-model-cache"
$topos = "$cache/TOPOS"
$moge = "$cache/MoGe"
$comfy = 'D:/AIProjects/ComfyUI-3D/ComfyUI-Easy-Install'
$py = "$comfy/python_embeded/python.exe"
$guide = "$HOME/.game-assets/characters/crimson_witch/modeling/references/base_front_apose_00001_.png"
$dino = 'D:/3ho-blender-extensions-refs/auto-retopo-engines/lato2-models/dinov2/checkpoints/dinov2_vitl14_reg4_pretrain.pth'
uv run --no-project --script eye_observer/verify.py $guide --out runs/eye-observer-repro
$obs = 'runs/eye-observer-repro/original/observation.json'
& $py eye_pipeline/surface_evidence.py --observation $obs --moge $moge --weights "$comfy/ComfyUI/models/Ruicheng/moge-2-vitl/model.pt" --out runs/eye-depth-repro
& $py eye_pipeline/topos_stage.py --topos $topos sample --observation $obs --dino-src "$topos/pretrained_ckpt/facebookresearch_dinov2_main" --dino $dino --control --out runs/eye-topos-repro
```

위 예시는 **기존 Windows 설치에서의 재실행**이다. 다른 PC에서는 원본 이미지와 모델 캐시 경로를 바꾸고 관측 JSON을 다시 만든다(절대 이미지 경로와 해시를 저장한다). GPU·PyTorch 버전이 다르면 BF16 샘플 파일의 비트 단위 일치를 보장하지 않는다. 깊이 추정은 관측 곡선의 샘플 중 하나라도 깊이 마스크 밖이면 중단한다. 눈썹·속눈썹 후보도 예외가 아니다.

저장된 마녀 잠복 코드를 디코딩할 때는 관측·샘플링을 반복하지 않는다. [공식 VAE](https://drive.google.com/file/d/1yEQIHQAXomgNVJ8chkuNc34RgF5rotoJ/view)의 **기대값**은 [TRELLIS-Studio 설치 매니페스트의 고정 리비전](https://github.com/yoslo59/TRELLIS-Studio/blob/e6316fec3bb013643474c729f3d958470adb0c90/installer/install_topos.py)에 명시된 40,033,015 bytes와 SHA256 `6459f9704e1f93d50aebbc22221bfbbefa80d51b46531afc4315455118c77248`이다. 로컬 VAE 파일을 받아 측정한 값이 아니다. 현재 설치한 DiT는 [공개 미러](https://github.com/yoslo59/trellis-studio-models/releases/tag/topos-dit-v1)에서 gzip과 해제된 파일 양쪽 해시를 대조했다. 미러는 VAE를 포함하지 않는다.

```powershell
$vae = "$topos/pretrained_ckpt/TOPOS-VAE.model.pth"
& $py eye_pipeline/topos_stage.py --topos $topos decode --latent runs/witch-topos-7301/witch-latent.npy --vae $vae --deps "$cache/topos-py312-deps" --out runs/witch-topos-7301/witch-head.obj
```

`decode`는 잠복 코드와 같은 디렉터리의 `sample.json`으로 마녀 샘플을 검증한다. 눈 가림 대조군은 디코딩 대상이 아니다. 출력 상위 디렉터리는 미리 존재해야 한다. `--deps`는 위 `$py`에 다른 런타임 의존성이 준비된 상태에서 `uv pip install --python $py --target "$cache/topos-py312-deps" --no-deps torch-geometric==2.6.1`로 설치한 경로다. 생성 실패를 통과시키려고 다른 VAE, 원본 template.obj, 고정 눈 프리셋을 대신 내보내지 않는다.
