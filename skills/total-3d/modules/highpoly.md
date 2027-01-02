# Stage 1 · 하이폴리 반복 연산

[선택과 조형 레시피](../../../recipes/3d/highpoly.md) · [highpoly.py](../scripts/highpoly.py)

**정적 한 파츠의 기하만** 처리한다. `field`, `repair`, `transfer`와 [윤곽 보정](#profile-fit)은 독립 실행한다. 각 명령은 새 출력 폴더에 검토용 `candidate.glb`와 `report.json`을 만든다. 입력을 덮어쓰지 않는다. `.blend`의 작업 이력·피벗 계층·셰이프 키·리그·UV·재질·슬롯을 이 파일로 대체하지 않는다.

## 준비

[total-core 빌드 환경](../../../packages/total-core/README.md)과 Python 3.12를 사용한다. `$repo`는 링크가 아닌 Total 저장소의 실제 루트다. 게임 프로젝트의 해당 파츠 작업 폴더에서 실행한다. **환경 생성·설치는 처음에만** 한다. Linux는 `bin/python`을 사용한다. GLB는 m, 위치·간격 옵션은 mm다. 예시 수치는 입력에 맞게 바꾼다.

```powershell
$tool = "$repo/skills/total-3d/scripts/highpoly.py"
$envDir = Join-Path $env:TEMP 'total-highpoly-env'
$py = "$envDir/Scripts/python.exe"
if (!(Test-Path $py)) {
  uv venv --python 3.12 $envDir
  uv pip install --python $py "$repo/packages/total-core" 'numpy>=2,<3' scipy numba scikit-image trimesh
}
& $py $tool --help
```

ComfyUI는 필요 없다. Blender는 아래 교차 보정과 별도 검수에만 필요하다. 설치가 막히면 Blender에서 직접 국소 편집하고 같은 기준으로 검사한다.

## Profile fit

[profile_fit.py](../scripts/profile_fit.py)는 한 시점의 **정투영** 실루엣을 보정한다. 먼저 GLB를 기준 시점에 맞춘다(Blender 정면 −Y, 위 +Z). 입력 PNG는 투명 여백이 있는 8비트 RGBA 단독 컷이다. 사선 입력으로 생성해도 출력 축이 다를 수 있다. 사진의 원근이나 틀린 방향을 윤곽 변형으로 메우지 않는다.

**추가 설치**: `uv pip install --python $py opencv-python-headless moderngl`

```powershell
& $py "$repo/skills/total-3d/scripts/profile_fit.py" draft.glb profile.png `
  --height-mm 118.88 --max-shift-mm 2 --holes 2 --close-mm 0.3 --polish-mm 0.25 --out fitted
```

- 예시 수치는 해룡 골장식용이다. 지정 높이로 원점 기준 균일 배율을 적용하고, 투영한 경계 상자의 중심과 높이를 알파에 맞춘 후 그 카메라를 고정한다. 렌더는 OpenGL 3.3(리눅스 EGL)을 쓴다. 여러 표면 중 하나만 쓰려면 `--surface`로 선택한다.
- 가장 큰 외곽과 `--holes N`개 큰 구멍(기본 0)을 양방향 최근접 윤곽으로 맞춘다. 개구부의 개수와 대응을 먼저 확인한다. 깊이 방향은 유지하지만 같은 픽셀 뒤쪽 정점도 움직인다. `--max-shift-mm`는 윤곽 이동 상한이다. `--weights`는 [전사](#transfer)와 같은 정점별 NPY이며, 0은 실척 조정 뒤 위치를 보호한다.
- 선택: `--close-mm`는 지정 변 길이 이내의 역방향 중복 돌출면 쌍을 제거하고 작은 삼각·사각 구멍의 덮개를 시도한다. 의도한 열린 면에는 쓰지 않는다. `--polish-mm`는 Blender BVH의 비인접 교차 후보 주변만 추가 이동시키는 별도 상한이다. 남은 교차나 면 뒤집힘으로 실패하면 접촉부를 직접 검토한다. 이 옵션은 떠 있는 부품을 연결하지 않는다.
- `before.png`와 `after.png`는 2배 표본으로 계산한 투영 차이(주황: 부족, 청록: 초과)다. 보고서의 IoU와 원화 픽셀 단위 윤곽 p95는 입력 시점만 평가한다. `bvh_pairs`는 보정 중 검사다. 저장한 GLB는 아래의 Blender 검사로 다시 연다. 다른 시점·접합부·보호 영역에서 퇴행하면 채택하지 않는다.

## field

```powershell
& $py $tool field part.npy --origin-mm -40 -30 -60 --voxel-mm 0.2 --out field-test
```

프로젝트 코드에서 `np.save('part.npy', field)`로 저장한 **XYZ 순서의 3차원 실수 배열**을 쓴다. Blender 축(+Z 위, -Y 정면), 내부 양수·외부 음수, 등면 0, 격자 바깥 여섯 면은 모두 음수다. `--origin-mm`는 `[0,0,0]` 샘플의 위치, `--voxel-mm`는 세 축 공통 샘플 간격이다. 영상의 행·열·깊이를 그대로 전달하지 않는다. 절반만 만든 장은 대칭면을 한 번만 남겨 연결한다. 가는 끝이 뭉치면 그 부위의 샘플을 더 촘촘히 만든다.

## repair

```powershell
& $py $tool repair draft.glb --voxel-mm 0.3 --close 1 --strength 0 --out closed
```

- `total-core`가 GLB의 씬 변환을 적용하고 Blender 축으로 읽는다. **GLB 단위는 m**이며 스크립트는 중심·방향·실척을 자동 보정하지 않는다. 여러 표면이면 출력된 목록에서 `--surface`로 하나를 지정한다(0부터). 슬롯 경계로 분할된 표면 하나가 완전한 구조인지 확인한다.
- 입력은 법선이 바깥을 향하고 닫혀야 할 한 덩어리다. 한 표면에 독립 부품이 섞였다면 먼저 분리한다. 필요할 때만 `--island 0`처럼 인덱스로 연결된 섬을 면 수 내림차순으로 고른다. UV 심에서만 정점이 갈라진 한 덩어리라면 `--island`를 생략한다. 독립 부품까지 함께 복구하면 붙을 수 있다. 제외된 면 수는 보고서에서 확인한다.
- 보존할 최소 두께와 틈이 여러 복셀에 걸리도록 간격을 정한다. `--close`는 닫기 반경(복셀 0~4, 기본 2)이다. 0도 체적 추정·평활화는 수행한다. 5.12억 복셀 초과 시 부위를 분리하거나 간격을 늘린다. 이 한도 안에서도 가용 메모리를 확인한다.
- **비교·수정**은 위처럼 강도 0으로 한 번 복구하고 아래 `transfer`로 강도와 영역만 바꾼다. **한 번에 복원**하려면 위 명령에서 `--strength 0`을 생략한다. 내부에서 같은 전사 연산을 수행한다(0~1, 기본 0.85). 분리 실행은 중간 GLB의 좌표 반올림으로 차이가 날 수 있다.

## transfer

```powershell
& $py $tool transfer closed/candidate.glb --donor draft.glb --voxel-mm 0.3 --strength 0.6 --out relief
```

같은 축과 실척(m)으로 정렬된 베이스 GLB와 `--donor`의 가까운 표면에만 쓴다. `--surface`와 `--island`는 베이스용, `--donor-surface`는 전사원 표면용이다. 대응점 정렬·이미지 워핑·구멍 메움은 하지 않는다. 베이스의 연결 관계를 유지하며, `--voxel-mm`를 거리 단위로 삼아 가까운 정점 최대 6개의 법선과 거리로 변위를 추정한다. 최근접 거리가 6칸 이상이면 직접 기여하지 않고 평활화 전 이동량은 2.75칸으로 제한한다.

국소 수정에는 `--weights region.npy`를 추가한다. `total_core.glb_io.load_glb`의 Blender 좌표로 읽은 베이스 표면의 정점 순서대로 `[0, 1]` 실수 하나씩 저장한다. `--island`를 썼다면 선택된 정점만 원래 순서대로 남긴다. 길이는 선택 후 정점 수와 같아야 한다. 1은 전사, 0은 위치 고정이며 경계는 부드럽게 감쇠한다. **보호 마스크는 평활화 뒤에 적용**한다. 강한 변화로 면이 뒤집히는 곳은 주변 전사를 줄인다. 부위가 멀거나 법선이 반대면 강도를 높이기 전에 정합부터 확인한다.

## 출력 확인

1. 성공 종료와 보고서를 함께 확인한다. `repair`는 선택한 복구 전 형상도 `before_repair`에 기록한다. 입력·출력 SHA-256, 설정과 실행 초, GLB 재로딩 후 정점·인덱스 대조, 실척 범위·연결 성분·열린 경계·다중 에지·방향 충돌·면적 0·오일러 특성을 확인한다. `fold_seed_vertices`는 전사를 억제한 기준 정점 수이지 자기교차 수가 아니다.
2. `self_intersections: null`은 미측정이다. [Blender 정적 검사](../../../packages/total-retopo/README.md#static-mesh-audit)를 별도로 실행한다. 인접하지 않은 삼각형 검사이며 부품끼리의 접촉은 [조립 검사](../../../recipes/3d/kinematic-clearance.md)에서 본다.

```powershell
blender -b --factory-startup --disable-autoexec --python-exit-code 1 `
  -P "$repo/packages/total-retopo/total_retopo/static_audit.py" -- relief/candidate.glb relief/scan.json
```

3. 교차나 구멍 소실이 있으면 복구만 한 결과와 대조해 원인을 가른다. 전사 문제는 국소 가중치·강도·정합, 복구 문제는 간격·닫기·구조를 수정한다. 고정 뷰에서 원화와 따로 대조하고 채택한 형상만 편집 원본에 반영한다.
