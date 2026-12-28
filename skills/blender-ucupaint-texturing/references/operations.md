# Ucupaint 실행 명령 및 런타임 API 레퍼런스

이 문서는 [SKILL.md](../SKILL.md)의 세부 CLI·MCP 호출법, 런타임 API 스냅샷 관리, 컨텍스트 경로, 기존 머티리얼 재사용 오퍼레이터, 설치 및 런타임 주의사항을 정의합니다. 외부 Blender 공용 스킬은 `$env:AGENT_SKILLS_DIR/blender-skills`(`$AGENT_SKILLS_DIR/blender-skills`, 환경 연결: [도구와 작업 환경](../../README.md#도구와-작업-환경))에서 불러오며, 모든 스크립트는 `blender-core/scripts/_bpyx.py`를 임포트하고 `run(**kw) -> dict` 반환 및 CLI `@@JSON@@` 출력 계약을 따릅니다.

## 1. 런타임 API 조회와 스냅샷 동기화 (`yp_describe.py`)

세션을 시작하거나 Blender·Ucupaint를 업데이트한 직후에는 설치된 버전의 실제 오퍼레이터와 데이터 모델을 먼저 읽습니다.

```powershell
$runBlender = "$env:AGENT_SKILLS_DIR/blender-skills/blender-core/scripts/run_in_blender.py"
$ucup = "skills/blender-ucupaint-texturing"

# 1) Blender·Ucupaint 버전, 전체 오퍼레이터 요약, api-snapshot.json 대비 api_diff 확인
python $runBlender "$ucup/scripts/yp_describe.py"

# 2) 호출할 오퍼레이터의 정확한 속성·기본값·열거형 ID·needs_ctx 조회
python $runBlender "$ucup/scripts/yp_describe.py" -- --ops "y_bake_to_layer"

# 3) YPaint, YLayer, YLayerMask, YBakeTarget 등 RNA 데이터 모델 조회
python $runBlender "$ucup/scripts/yp_describe.py" -- --types
```

- `api_diff`가 비어 있지 않으면 `https://github.com/ucupumar/ucupaint/releases` 릴리스 노트에서 변경 내역(예: 3.0의 `Vector`→`Mapping` 명칭 변경, `Bump`의 `Height` 채널 분리)을 확인하고 호출 인자를 맞춘 뒤에만 `--update-snapshot`으로 [api-snapshot.json](api-snapshot.json)을 갱신합니다. diff 검토 없이 스냅샷을 먼저 덮어쓰지 않습니다.
- `ENUM(dynamic)`으로 표시되는 속성은 씬 상태에 따라 허용 항목이 달라지므로 값을 전달해 반환 메시지의 허용 목록을 확인합니다.
- `needs_ctx`는 Ucupaint UI 패널만 주입하는 컨텍스트 멤버(`parent`, `layer`, `mask`, `modifier` 등)입니다. 호출 시 `--ctx '{"layer":"yp.layers[2]","mask":"yp.layers[2].masks[0]"}'`처럼 데이터 경로로 전달합니다. `yp.` 접두사는 활성 Ucupaint 노드 트리 기준이며, 그 외는 WindowManager 기준(예: `ypui.layer_ui`)입니다. 일부 멤버는 오퍼레이터가 `hasattr`로 읽는 선택 항목이므로 `poll` 실패 시 추가합니다.

## 2. 오퍼레이터 호출 · 스택 덤프 · 값 조정 · 리뷰 렌더 (`yp_call.py`, `yp_review.py`)

헤드리스 실행(`--factory-startup` 포함 시에도 스크립트가 Ucupaint를 자동 활성화함):

```powershell
# 레이어 추가 후 비기본값 스택 덤프 및 .blend 저장
python $runBlender --blend f.blend "$ucup/scripts/yp_call.py" -- `
  --object SM_Crate --op y_new_layer --args '{"name":"EdgeWear","type":"COLOR"}' `
  --out //texturing/iter_02.json --save f.blend

# --op 생략 시 현재 Ucupaint 스택의 비기본값만 덤프(사람 편집분 diff 확인용)
python $runBlender --blend f.blend "$ucup/scripts/yp_call.py" -- `
  --object SM_Crate --out //texturing/current_dump.json

# EEVEE 기반 절차적 레이어 리뷰 렌더
python $runBlender --blend f.blend "$ucup/scripts/yp_review.py"
```

라이브(MCP) Python 세션에서는 스킬의 `scripts` 경로와 `AGENT_SKILLS_DIR` 하위 `blender-core/scripts`를 `sys.path`에 등록한 뒤 `import yp_call; print(yp_call.run(object="SM_Crate", op="y_new_layer", args={"name": "EdgeWear", "type": "COLOR"}))`로 동일하게 호출합니다.

- **대상 및 삽입 규칙**: Ucupaint는 활성 오브젝트 → 활성 머티리얼 → 해당 머티리얼의 활성 Ucupaint 노드를 대상으로 삼습니다. 베이크와 신규 레이어 오퍼레이터는 `yp.active_layer_index`의 활성 레이어에 작용하며, 새 레이어는 활성 레이어 바로 위에 삽입됩니다.
- **구조 변경 vs 값 수정**: 레이어·마스크·채널·베이크를 추가·삭제·이동하는 구조 변경은 내부 노드 트리를 다시 빌드하므로 반드시 Ucupaint 오퍼레이터를 사용합니다. 단순 수치 조정은 `node.node_tree.yp...`의 RNA 속성, 덤프에 `source_node {tree, node, values}`로 표시되는 소스 노드(`bpy.data.node_groups[tree].nodes[node]`), `{tree, node, ramp}`로 표시되는 컬러램프, 또는 Ucupaint 노드 입력인 채널 기본값(`base_values`)에서 직접 수정합니다.
- **원시 `bpy.ops.*.y_*` 직접 호출 조건**: `yp_call`을 거치지 않고 직접 오퍼레이터를 부를 때는 `yp_call`과 동일하게 `_yp.focus`, `_yp.sync_ui`, `_yp.view3d_override`를 설정해야 합니다. 일부 오퍼레이터는 패널이 그려질 때만 채워지는 UI 미러 `wm.ypui`를 인덱싱하므로 `yp_call`은 먼저 `ui.update_yp_ui`를 실행하며, 베이크 오퍼레이터는 `context.space_data`가 `None`이면(MCP 타이머·헤드리스) 크래시하므로 로드된 `.blend`의 창에서 `VIEW_3D` 영역을 빌려 오버라이드합니다.
- **시각 검수**: `blender-asset-qa`의 `review_shots.py`는 Workbench 렌더라 절차적 레이어를 표시하지 못하고 MCP 창/영역 스크린샷은 검게 나올 수 있으므로, 항상 `scripts/yp_review.py`(EEVEE)로 렌더 결과를 확인합니다.

## 3. 기존 머티리얼 및 레이어 재사용

Ucupaint 자체에는 스마트 머티리얼이 없으므로(`lib*.blend`는 내부 노드 그룹 전용) 사용자가 지정한 기존 결과물·라이브러리 `.blend`·PBR 이미지 세트만 가져옵니다. 실행 전 `yp_describe.py -- --ops`로 인자를 확인합니다.

- **다른 Ucupaint 머티리얼의 레이어 스택 추가 (`y_open_layers_from_material`)**: 활성 Ucupaint 노드에 레이어들을 추가합니다.
  - 현재 파일 내 머티리얼: `mat_name`만 지정합니다.
  - 외부 `.blend`에서 Asset으로 마킹된 머티리얼: `mat_name`과 함께 `asset_library_path`에 해당 `.blend` 경로를 넘깁니다(`assets_only=True`로 로드됨).
  - Asset이 아닌 일반 외부 `.blend` 머티리얼: 먼저 `bpy.data.libraries.load(path, link=False)`로 현재 파일에 append한 뒤 `mat_name`을 지정합니다.
- **PBR 이미지 세트 단일 레이어 임포트 (`y_open_images_from_material_as_single_layer`)**: 채널별 이미지가 연결된 일반 PBR 머티리얼을 채널당 이미지 하나씩을 가진 단일 레이어로 가져옵니다. 별도 하이폴리 메시의 노말·AO는 `blender-texture-baking` 또는 Ucupaint 베이크 타입 `OTHER_OBJECT_NORMAL`로 굽습니다.
- **단일 레이어 복사·붙여넣기**: `y_copy_layer` / `y_paste_layer`를 사용합니다.
- **메시 종속 마스크 재베이크**: 절차적 레이어·마스크는 그대로 재사용되지만 AO·Curvature·Dust 등 메시 맵에서 구운 마스크는 원본 메시에 종속됩니다. 대상 메시에서는 제자리 덮어쓰기(아래 §4) 또는 `y_rebake_baked_images`로 다시 굽고 결과를 반드시 검증합니다.

## 4. 베이크 · 패킹 · 런타임 주의사항

- **디바이스와 해상도**: 베이크 `bake_device` 기본값은 `CPU`이므로 가용 시 `GPU`를 명시합니다. `image_resolution`은 오퍼레이터의 UI `invoke`에서만 적용되어 Python 호출 시 무시되고 `1024`로 고정되므로 반드시 `width`와 `height`를 직접 넘깁니다.
- **제자리 재베이크(모디파이어 유지)**: 기존 마스크나 레이어의 모디파이어를 유지한 채 이미지만 갱신하려면 `overwrite_current=True, overwrite_name=<entity>, overwrite_image_name=<image>`를 전달합니다.
- **무음 예외 검출**: Ucupaint 오퍼레이터가 내부 오류를 catch해 stdout에 `EXCEPTIION:` 또는 `Error:`만 찍고도 `FINISHED`를 반환할 수 있습니다. 반환 상태만 보지 말고 stdout 로그, 덤프, 이미지 크기와 픽셀 분포를 함께 확인합니다.
- **컨텍스트 선택 고정 금지**: 오버라이드에 `object`나 `selected_objects`를 고정(pin)하지 않습니다. 베이크 중 임시 메시 사본으로 선택을 교체하는데 렌더 숨김 상태인 원본이 고정되어 있으면 `"not enabled for rendering"` 오류로 실패합니다.
- **마스크 값 분포 확인**: 메시 형상에 따라 Dust는 `0..0.5`(중앙값 `0` 부근), Curvature는 평면 `0.5`, 열린 표면의 AO는 `1` 부근에 분포할 수 있으므로 컬러램프 정지점을 잡기 전에 구워진 마스크의 백분위수(percentile)를 먼저 점검합니다.
- **타깃 베이크와 자동 패킹**: `y_bake_all_targets`는 기본 `necessary_only=True`이므로 실제 레이어가 있는 채널만 이미지를 저장합니다(예: 컬러 레이어만 있으면 Color PNG만 출력되고 빈 채널은 미생성). `.blend` 파일을 저장하면 베이크된 이미지가 자동 패킹됩니다.
- **노말 그린 채널 확인**: `yp_describe.py -- --types`에서 `YBakeTarget`의 노말 그린 채널 속성을 확인하고, 타깃 엔진(Unreal DirectX `-Y` 등) 규약과 다르면 `blender-pbr-materials` 절차에 따라 내보내기 단계에서 G채널을 반전·검증합니다.

## 5. 설치 및 업데이트

기본 설치·업그레이드는 `blender --command extension install --sync --enable blender_org.ucupaint`를 실행합니다. 사내 프록시 등에서 `CERTIFICATE_VERIFY_FAILED`가 발생하면 OS 인증서 저장소를 거쳐 아카이브를 받고 SHA-256 해시(`archive_hash`)를 대조한 뒤 파일로 설치합니다(쿼리의 `blender_version`은 설치된 버전에 맞춤).

```powershell
$e = (Invoke-RestMethod 'https://extensions.blender.org/api/v1/extensions/?blender_version=5.2.2&platform=windows-x64').data | Where-Object id -eq ucupaint
Invoke-WebRequest $e.archive_url -OutFile "$env:TEMP\ucupaint.zip"
if ((Get-FileHash "$env:TEMP\ucupaint.zip" -Algorithm SHA256).Hash.ToLower() -ne $e.archive_hash.ToLower()) { throw "SHA256 mismatch" }
blender --command extension install-file -r user_default --enable "$env:TEMP\ucupaint.zip"
```

동일 API 응답의 `$e.version`으로 최신 릴리스를 확인할 수 있으며, 업데이트 직후에는 반드시 `yp_describe.py`를 실행해 `api_diff`를 처리합니다.
