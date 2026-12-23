# 3d-rig-skintokens

## 용도
SkinTokens로 입력 메시의 스켈레톤·스키닝을 추론합니다. 현재 설정은 ue5 본 이름과 GLB 출력입니다.
본 이름이 ue5라는 것만으로 Unreal Skeleton 호환·리타게팅 적합성을 보장하지 않습니다.

## 입력 설명
- `--var MeshPath=3d/object.glb`: 생성기에 연결된 SkinTokensLoadMesh #3852의 입력. 서버의 절대 경로 또는 `ComfyUI/input` 기준 상대 경로입니다(`[output]` 표기와 `ComfyUI/output` 기준 경로는 받지 않습니다).
- 이 실행기는 메시를 자동 업로드하지 않습니다.
- 메시를 읽는 자리에 Load3D를 쓰지 않습니다. 브라우저 뷰포트가 채우는 값이 있어야 실행되므로 API로 보낸 작업이 실패합니다.
- 고급 설정은 `--set 3850.inputs.<key>=<value>`. 현재 use_skeleton/use_transfer/use_postprocess=true, bone_names=ue5, output_format=.glb, bpy_server_mode=Headless (Blender).

## 출력 설명
SkinTokensGenerator #3850의 파일 경로를 SkinTokensRigPreviewer #3848이 받습니다.
#3848은 결과를 파일 목록이 아닌 주소(`/view?filename=...`)로 알려 주며, `--out`은 그 주소의 파일을 내려받습니다.
GLB에 본과 스킨 웨이트가 존재하고 관절 변형이 정상인지 확인합니다.

## 실행 환경·주의사항
ComfyUI-SkinTokens, 아래 체크포인트, 서버에서 실행 가능한 Blender가 필요합니다.
유료 API 없음. 입력 메시의 폴리 수·토폴로지 지원 한계는 실제 실행으로 확인해야 합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-rig-skintokens.json `
  --var MeshPath=3d/object.glb --out ./output/rigged
```