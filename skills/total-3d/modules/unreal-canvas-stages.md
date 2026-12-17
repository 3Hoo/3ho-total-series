# 3D 파츠별 제작 단계와 검수

자료 수집, 버전 추적, 재개와 게임 적용은 [total-board](../../total-board/SKILL.md)를 따른다. 이 문서는 3D 파츠별로 무엇을 분리하고 어느 결과를 검수할지 정한다.

## 단계 배치

파츠마다 `Stage 1 Highpoly → Stage 2 Retopo → Stage 3 Texture/BakeForge → Stage 4 파츠 재질 정의`를 개별 노드로 둔다. 여러 파츠가 합쳐지는 지점에서 실제 사용한 파츠별 버전을 확인한다.

| 검수 지점 | 대상 |
| --- | --- |
| 검수1 | `total-material define`의 `material.json`과 파츠 시트 |
| 검수2 | 조립·PCG가 제공한 배치로 `total-material calibrate`가 발행한 `handoff.json`과 조립 시트 |
| 검수3 | 채택한 조립 레시피와 UEImport 후 실제 렌더·재질 비교 |
| 검수4 | 리깅 결과 |
| 검수5 | 모션 결과 |

[3D 라우터](../SKILL.md)에서 정한 트랙과 범위에 해당하는 단계만 적용한다. 트랙 정책에 없는 승인 단계를 임의로 추가하지 않는다.

## Stage 3에서 Stage 4로

- 기존 UV를 쓰는 불투명 슬롯 하나씩 `total-texture guides`로 10뷰를 고정한다. 정렬된 관측이 있으면 `bake`, 색상 램프는 `gradient`, 한 시점의 문양은 `decal`을 쓴다. 명령마다 `--request`와 새 버전의 `--out`을 지정한다.
- 데칼은 RGBA와 선택용 깊이·월드 노멀을 같은 시점에 맞추고 원본 `blend` 해시를 전달한다. 소품의 요철은 별도 `detail_normal`과 기존 선형 OpenGL +Y 노멀을 사용한다. 피부에는 기존 얼굴 맵을 유지한다.
- `textures.json`이 없는 진단 결과는 전달하지 않는다. 새 맵 세트의 GLB·파츠·슬롯·UV와 해시를 확인해 `total-material define`의 `texture_set`으로 전달한다. 심 확대와 비대상 파츠 보존을 검수한다.

## 재질 검수와 표시

- 검수 1은 파츠의 기준 룩을 정한다. 검수 2에서는 정의 파일의 SHA-256, 배치 ID와 변환을 고정하고 파츠·슬롯별로 보정한다. 동일 파츠의 다른 배치에 전파하지 않는다. 맵·UV·셰이더 변경은 원래 파츠의 새 버전으로 돌린다.
- Canvas에서 네이티브 3D와 같은 버전의 `sheet.png`를 분할 표시한다. 네이티브 뷰가 여러 메시 중 하나만 표시하면 원본 대신 검증한 표시용 사본을 연결한다. 스킨·파츠·재질·표정과 전체 외형을 대조하며 표시용 파일을 납품하지 않는다.
- 네이티브 GLB가 FaceSDF나 조립용 보정을 자동 적용한다고 가정하지 않는다. 시트와 레시피를 함께 확인한다. 엔진 검증 전 상태는 `pending`이다.

## 내장 Script 노드 사용 기준

- [stage_marker_node.py](../../total-board/canvas/stage_marker_node.py): 외부 작업의 인계 지점이다. `output_path`(원본)와 `preview_path`(프리뷰)를 분리해 기록하며, 응답 자체가 작업 실행이나 검증을 증명하지 않으므로 파일 실존과 `output_sha256`을 확인한다.
- [stage_cli_node.py](../../total-board/canvas/stage_cli_node.py): 명령과 경로는 `@setting`으로 선언하고 `set_script_inputs`로 값을 전달한다. `--request` 같은 옵션을 선언 줄에 직접 넣으면 Canvas가 `--` 뒤를 라벨로 해석한다. CLI의 종료 상태, `output_file`(원본) 실존 검증·`output_sha256`, `preview_file`(프리뷰)을 분리 전달한다.
- [review_gate_node.py](../../total-board/canvas/review_gate_node.py): [공용 검수 도구](../../shared/review_sheet.py)로 준비한 진단 시트(`review_sheet_path`)와 실제 납품 대상(`target_path`)의 해시를 함께 묶는다. 파츠·단계·입력 버전을 `gate_name`에 포함하고 버전별 경로를 사용해 입력 변경이 실행 그래프에 반영되게 한다. 파일을 같은 경로에 덮어쓰는 것만으로는 노드가 다시 실행되지 않을 수 있다.
  - `auto_review`는 시트와 기준을 자동 판정하고, `human_review`는 사람의 승인이나 수정 의견을 기다린다. 둘 다 켜면 자동 통과 후에만 사람에게 묻는다. 둘 다 끄면 검수를 생략한 것이지 사람의 승인을 받은 것이 아니다.
  - 후속 작업은 `approved`가 참일 때만 실행하도록 연결하고, 거절 시 `feedback`을 수정 대상에 연결한다.
