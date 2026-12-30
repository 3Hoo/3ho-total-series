# 3D 파츠별 제작 단계와 검수 (선택 Unreal Canvas 보드)

프로젝트 아트 기준은 `ART.md`, 에셋별 진행은 `.game-asset/<이름>/handoff.md`에서 관리합니다. 사용자가 선택하거나 기존 보드 작업을 재개할 때만 [total-board](../../total-board/SKILL.md)(Unreal Canvas)를 보조 도구로 활용합니다. 이 문서는 Canvas에서 3D 파츠별 노드를 배치할 때 무엇을 분리하고 어느 결과를 연결할지 정리한 참고 가이드입니다.

## 단계 배치

파츠마다 `S1 형상 → S2 위상·UV → S3 텍스처·표면 → S4 재질·프리뷰` 중 해당 단계를 개별 노드로 둔다. 여러 파츠가 합쳐지는 지점에서 실제 사용한 파츠별 버전을 확인한다.

| 검수 지점 | 대상 |
| --- | --- |
| 검수1 | `total-material define`의 `material.json`과 파츠 시트 |
| 검수2 | 조립·PCG가 제공한 배치로 `total-material calibrate`가 발행한 `handoff.json`과 조립 시트 |
| 검수3 | 채택한 조립 레시피와 UEImport 후 실제 렌더·재질 비교 |
| 검수4 | 리깅 결과 |
| 검수5 | 모션 결과 |

[Total 3D 실행 지침](../../total/references/3d.md)에서 정한 트랙과 범위에 해당하는 단계만 적용한다. 트랙 정책에 없는 승인 단계를 임의로 추가하지 않는다.

## Stage 3에서 Stage 4로

- `--mesh` 또는 `--request`로 단독 GLB를 전달한다. 사용권은 입력별로 확인하고 해시는 자동 기록한다. 가이드의 10뷰에 정렬된 관측은 `bake`, 투영 결과의 재복원은 `repair`, 기하 램프는 `gradient`, 정렬된 RGBA·깊이·월드 노멀은 `decal`로 처리한다.
- `--slot`은 같은 재질을 쓰는 모든 표면을 선택한다. 동명 재질은 `--material-index`, 개별 표면은 `--surface 노드:메시:프리미티브`, 전사 UV는 `--uv-set TEXCOORD_n`으로 지정한다. 미선택 표면도 가림을 판정한다.
- 원위상은 선택 사항이다. 단독 GLB에서는 인덱스로 입증된 연결만 사용한다. 분리된 섬을 복원할 근거가 없으면 진단 마스크를 확인하고 출고하지 않는다. 요철은 선형 OpenGL +Y 기저 노멀과 `detail_normal`로 합성한다.
- `total-material define`은 GLB만으로 시작하거나 `--textures`로 전사 폴더·목록, `--spec`으로 재질 설정을 받는다. 미지정 표면의 맵과 UV가 유지되는지 비교한다. 조립에는 파츠의 `material.json`, 엔진 인계에는 조립본의 `handoff.json`과 `recipe.json`을 사용한다.

## 재질 검수와 표시

- 캐릭터·프롭은 [필수 사용자 확인](../../total/SKILL.md#캐릭터와-프롭의-필수-사용자-확인)을 Canvas 토글과 별개로 지킨다. 검수 1은 현재 파츠의 기준 룩을 정한다. 모든 파츠의 승인 후에만 조립한다. 검수 2에서는 정의 파일의 SHA-256, 배치 ID와 변환을 고정하고 파츠·슬롯별로 보정한다. 동일 파츠의 다른 배치에 전파하지 않는다. 맵·UV·셰이더 변경은 원래 파츠의 새 버전으로 돌린다.
- Canvas에서 네이티브 3D와 같은 버전의 `sheet.png`를 분할 표시한다. 네이티브 뷰가 여러 메시 중 하나만 표시하면 원본 대신 검증한 표시용 사본을 연결한다. 스킨·파츠·재질·표정과 전체 외형을 대조하며 표시용 파일을 납품하지 않는다.
- 네이티브 GLB가 FaceSDF나 조립용 보정을 자동 적용한다고 가정하지 않는다. 시트와 레시피를 함께 확인한다. 엔진 검증 전 상태는 `pending`이다.

## 내장 Script 노드 사용 기준

- [stage_marker_node.py](../../total-board/canvas/stage_marker_node.py): 외부 작업의 인계 지점이다. `output_path`(원본)와 `preview_path`(프리뷰)를 분리해 기록하며, 응답 자체가 작업 실행이나 검증을 증명하지 않으므로 파일 실존과 `output_sha256`을 확인한다.
- [stage_cli_node.py](../../total-board/canvas/stage_cli_node.py): 명령과 경로는 `@setting`으로 선언하고 `set_script_inputs`로 값을 전달한다. `--request` 같은 옵션을 선언 줄에 직접 넣으면 Canvas가 `--` 뒤를 라벨로 해석한다. 설치한 환경의 Python을 `-I -m total_material.cli`로 호출하면 내장 Python의 모듈 경로를 상속하지 않는다. CLI의 종료 상태, `output_file`(원본) 실존 검증·`output_sha256`, `preview_file`(프리뷰)을 분리 전달한다.
- [review_gate_node.py](../../total-board/canvas/review_gate_node.py): [공용 검수 도구](../../shared/review_sheet.py)로 준비한 진단 시트(`review_sheet_path`)와 실제 납품 대상(`target_path`)의 해시를 함께 묶는다. 파츠·단계·입력 버전을 `gate_name`에 포함하고 버전별 경로를 사용해 입력 변경이 실행 그래프에 반영되게 한다. 파일을 같은 경로에 덮어쓰는 것만으로는 노드가 다시 실행되지 않을 수 있다.
  - `auto_review`는 시트와 기준을 자동 판정하고, `human_review`는 사람의 승인이나 수정 의견을 기다린다. 둘 다 켜면 자동 통과 후에만 사람에게 묻는다. 둘 다 끄면 검수를 생략한 것이지 사람의 승인을 받은 것이 아니다.
  - `approved`는 후속 실행 가능 여부다. `SKIPPED`에서도 참이므로 사람의 승인이 필요한 범위는 `human_review`와 실제 응답을 확인한다. 거절 시 `feedback`을 수정 대상에 연결한다.
