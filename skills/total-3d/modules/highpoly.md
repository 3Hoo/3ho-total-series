# Stage 1 · 하이폴리 반복 연산

[선택과 조형 레시피](../../../recipes/3d/highpoly.md) · [highpoly.py](../scripts/highpoly.py)

**정적 한 파츠의 기하만** 처리한다. `field`, `repair`, `transfer`는 독립 명령이다. 각 명령은 새 출력 폴더에 검토용 `candidate.glb`와 `report.json`을 만든다. 입력을 덮어쓰지 않는다. `.blend`의 작업 이력·피벗 계층·셰이프 키·리그·UV·재질·슬롯을 이 파일로 대체하지 않는다.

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

ComfyUI·Blender 없이 실행 가능하다. 설치가 막히면 직접 만든 메시나 Blender의 국소 편집을 쓰고 아래 검증은 유지한다.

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
