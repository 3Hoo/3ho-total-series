# 3d-rig-skintokens

## 용도
SkinTokens로 입력 메시의 스켈레톤·스키닝을 추론합니다. 현재 설정은 ue5 본 이름과 GLB 출력입니다.
본 이름이 ue5라는 것만으로 Unreal Skeleton 호환·리타게팅 적합성을 보장하지 않습니다.

## 입력 설명
- `--var MeshPath=3d/object.glb` 또는 `--var model_file=...`: 연결된 Load3D #3849의 입력.
- 경로는 서버 Load3D가 인식하는 파일이어야 합니다. 이 실행기는 메시를 자동 업로드하지 않습니다.
- SkinTokensLoadMesh #3852는 현재 생성기에 연결되지 않은 별도 입력입니다. 이것을 바꿔도 생성 대상은 바뀌지 않습니다.
- 고급 설정은 `--set 3850.inputs.<key>=<value>`. 현재 use_skeleton/use_transfer/use_postprocess=true, bone_names=ue5, output_format=.glb, bpy_server_mode=Headless (Blender).

## 출력 설명
SkinTokensGenerator #3850의 파일 경로를 SkinTokensRigPreviewer #3848이 받습니다.
서버 schema에서 #3848이 output_node임을 확인했습니다. 일반 Save 노드가 아니라 기존 추출기에서 누락되던 출력입니다.
**실제 history 응답 형식과 --out 자동 다운로드는 아직 미검증**입니다. 생성 완료 후 history 및 서버의 결과 파일을 확인하고 필요하면 별도로 회수합니다.
GLB에 본과 스킨 웨이트가 존재하고 관절 변형이 정상인지 확인합니다.

## 실행 환경·주의사항
ComfyUI-SkinTokens, 아래 체크포인트, 서버에서 실행 가능한 Blender가 필요합니다.
유료 API 없음. 입력 메시의 폴리 수·토폴로지 지원 한계는 실제 실행으로 확인해야 합니다.

## 실행 예시
호출 형식 예시이며 생성·결과 회수 검증 전입니다.
```powershell
uv run python "$skill/run_workflow.py" 3d-rig-skintokens.json `
  --var MeshPath=3d/object.glb --out ./output/rigged
```