# Total Lowpoly · GLB 손맵 검사

[저폴리 손맵 레시피](../../recipes/3d/lowpoly-handpainted.md)에서 정한 기준을 **내보낸 GLB**와 비교한다. 이미지 파일만으로 확인할 수 없는 재질 연결을 [공용 로더](../total-core/README.md)로 읽는다. 메시 생성기나 작화 도구는 아니다.

리포 루트에서 Python 3.12 이상과 공용 로더의 빌드 환경을 사용한다. 격리 환경에 설치하거나 이미 설치된 실행 파일을 호출한다.

```powershell
python -m pip install ./packages/total-core ./packages/total-lowpoly
total-lowpoly asset.glb
total-lowpoly asset.glb --slot Fringe --mask-cutoff 0.5 --nearest
```

- 기본은 전체 표면을 보고한다. `--slot`은 재질명, 동명이면 `--index`로 0부터 시작하는 재질 번호를 지정한다. `--slot`과 `--index`는 섞지 않고 한 종류만 여러 번 지정할 수 있다. Python에서는 `from total_lowpoly import audit`, `audit(path, slots=["Fringe"], mask_cutoff=0.5, nearest=True)`를 쓴다.
- `--mask-cutoff`는 선택한 모든 표면에 `MASK`와 해당 임계값을 요구한다. `BLEND`는 통과하지 않는다. `--nearest`는 BaseColor의 명시적 최근접 확대(9728)와 축소(9728 또는 9984)를 요구한다. 부드러운 손맵에 일괄 적용하지 않는다.
- JSON에는 파일 해시, 표면별 삼각형 수·알파 모드·양면 여부·필터·UV 채널이 나온다. 표준 내장 이미지에는 아틀라스 전체의 투명·부분 투명·불투명 픽셀 수와 퇴화 면을 제외한 삼각형별 텍셀/m의 5·50·95백분위를 기록한다. 공유 아틀라스를 중복 합산하지 않는다. 무텍스처는 `base_color: null`, 대체 이미지 확장으로 판독하지 않은 항목은 `unmeasured`다.
- 종료 코드 0은 요청한 설정과 충돌이 없다는 뜻이다. 1은 설정 불일치 또는 필요한 UV 누락, 2는 입력·실행 오류다. 밀도·퇴화 수치는 진단용이다. 이미지 내 투명 픽셀의 존재만으로 실제 컷아웃 경계·원화 재현·게임 거리의 룩을 판정하지 않는다.
- 설치가 불가능하면 [레시피의 수동 검사](../../recipes/3d/lowpoly-handpainted.md#내보낸-파일에서-재확인)를 따른다. 테스트는 `python -m pytest packages/total-lowpoly/tests`. 실물 회귀는 허가된 두 기준 GLB가 있는 프로젝트 상위 폴더를 `TOTAL_REFS_DIR`로 지정할 때 실행한다.
