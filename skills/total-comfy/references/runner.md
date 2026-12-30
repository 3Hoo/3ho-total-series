# 워크플로 실행과 서버 계약

저장소 루트에서 실행하는 예시입니다. [카탈로그](../samples.md)에서 작업에 맞는 그래프와 같은 이름의 설명서를 확인합니다.

```powershell
$skill = "skills/total-comfy"
uv run --no-project --python 3.13 "$skill/run_workflow.py" image-edit-ph3.json --list-vars
uv run --no-project --python 3.13 "$skill/run_workflow.py" image-edit-ph3.json --check-nodes
uv run --no-project --python 3.13 "$skill/run_workflow.py" image-edit-ph3.json `
  --var "input=./input/source.png" --var "prompt=Request: Edit <Picture 1>. Change only the background to white." `
  --var ref_count=0 --var do_refine_prompt=false --var autosave=true `
  --var width=1024 --var height=1024 --var savepath=edits/result --out ./output/edits
```

- 파일명만 넘기면 현재 디렉터리와 무관하게 활성 워크플로를 찾고(없으면 `deprecated` 폴백), 명시 경로도 받습니다. UI JSON은 `--var Name=Value`(SetNode, 노드 제목, `#` 없는 숫자 노드 ID, 로더 별칭; 모든 내부 SetNode가 사용자 인자는 아님), API JSON이나 컴파일된 그래프는 `--set NodeID.inputs.Key=Value`로 지정합니다.
- `--list-vars`는 제출 없이 그래프와 노트를 조회하고, `--check-nodes`는 오버라이드 후 컴파일된 노드 타입을 라이브 `/object_info`와 대조합니다(누락·스키마 조회 실패 시 비정상 종료; 모델 파일·입력·권리·실행은 검증하지 않음). `--dump-api <file.json>`은 업로드·제출 없이 컴파일만 점검하며 오프라인 폴백은 실행 검증이 아닙니다([검증 단계 구분](validation.md) 참고).
- P-H3와 Qwen 편집은 대상 서버에 [Easy-Use](../install.md)가 설치뿐 아니라 **실제 로드**되어 있어야 저장·해상도·참조 개수 스위치가 작동합니다. 노드를 임의 제거하거나 공유 서버를 무음 변경하지 않습니다. 단일 `LoadImage`에서 `IMAGE`/`MASK` 쌍을 쓸 때는 마스크 변수가 아니라 메인 이미지에 RGBA PNG를 넣고, `If/Else`(`ref_count` 등)만 거치는 미사용 선택 이미지 슬롯은 서버 파일이 없어도 1×1 플레이스홀더(`PLACEHOLDER <id>`)가 자동 업로드됩니다.
- `COMFY_URL` 또는 `--url`로 서버를 선택합니다(기본 `http://127.0.0.1:8188`). 인증이 필요하면 `COMFY_TOKEN` 또는 `COMFY_COOKIE`를 로컬 환경에 설정합니다. HTTP 302/401이면 사용자가 로컬에서 인증을 갱신하도록 안내하며 비밀값을 대화나 기록에 남기지 않습니다. `/system_stats`와 `/object_info`를 확인합니다.
- 기본 `--timeout`은 대기열을 포함해 600초입니다. 오래 걸리는 작업은 미리 늘리고, 시간 초과 시 서버 이력을 확인한 뒤 재제출을 판단합니다.
- UI `LoadImage` 로컬 이미지는 자동 업로드되지만 **메시(`.glb` 등)와 폴더 입력은 자동 업로드되지 않으므로** 각 그래프가 받는 서버 경로를 사용합니다. `[output]` 지원 여부는 선택한 설명서를 따릅니다. `--out`이 로컬 다운로드 위치이고 `SavePath`는 서버 저장 이름만 바꿉니다. `RESULT_PATH`는 서버 전용 경로일 수 있으므로 반드시 로컬 다운로드 파일, 이미지 상태, 메시·텍스처 유효성을 확인한 뒤 인계합니다.
