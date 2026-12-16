# 3D 파츠별 제작 단계와 검수

자료 수집, 버전 추적, 재개와 게임 적용은 [total-board](../../total-board/SKILL.md)를 따른다. 이 문서는 3D 파츠별로 무엇을 분리하고 어느 결과를 검수할지 정한다.

## 단계 배치

파츠마다 `Stage 1 Highpoly → Stage 2 Retopo → Stage 3 Texture/BakeForge → Stage 4 Lightweight Preview`를 개별 노드로 둔다. 여러 파츠가 합쳐지는 지점에서 실제 사용한 파츠별 버전을 확인한다.

| 검수 지점 | 대상 |
| --- | --- |
| 검수1 | 파츠별 Stage 4 결과 |
| 검수2 | 조립·PCG 결과 |
| 검수3 | UEImport 결과 |
| 검수4 | 리깅 결과 |
| 검수5 | 모션 결과 |

[3D 라우터](../SKILL.md)에서 정한 트랙과 범위에 해당하는 단계만 적용한다. 트랙 정책에 없는 승인 단계를 임의로 추가하지 않는다.

## 내장 Script 노드 사용 기준

- [stage_marker_node.py](../../total-board/canvas/stage_marker_node.py): 외부 작업의 인계 지점이다. `output_path`(원본)와 `preview_path`(프리뷰)를 분리해 기록하며, 응답 자체가 작업 실행이나 검증을 증명하지 않으므로 파일 실존과 `output_sha256`을 확인한다.
- [stage_cli_node.py](../../total-board/canvas/stage_cli_node.py): 로컬 CLI의 종료 상태, `output_file`(원본) 실존 검증·`output_sha256`, `preview_file`(프리뷰)을 분리 전달한다.
- [review_gate_node.py](../../total-board/canvas/review_gate_node.py): [공용 검수 도구](../../shared/review_sheet.py)로 준비한 진단 시트(`review_sheet_path`)와 실제 납품 대상(`target_path`)의 해시를 함께 묶는다. 파츠·단계·입력 버전을 `gate_name`에 포함하고 버전별 경로를 사용해 입력 변경이 실행 그래프에 반영되게 한다. 파일을 같은 경로에 덮어쓰는 것만으로는 노드가 다시 실행되지 않을 수 있다.
  - `auto_review`는 시트와 기준을 자동 판정하고, `human_review`는 사람의 승인이나 수정 의견을 기다린다. 둘 다 켜면 자동 통과 후에만 사람에게 묻는다. 둘 다 끄면 검수를 생략한 것이지 사람의 승인을 받은 것이 아니다.
  - 후속 작업은 `approved`가 참일 때만 실행하도록 연결하고, 거절 시 `feedback`을 수정 대상에 연결한다.
