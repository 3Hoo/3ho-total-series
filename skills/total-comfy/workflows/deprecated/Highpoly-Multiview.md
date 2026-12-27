# Highpoly-Multiview

## 용도
정면·후면·좌·우 이미지로 메시를 제작.  

## 입력 설명
| --var 키 | 의미 / 제약 |
|---|---|
| front, back, left, right | 같은 대상의 방향별 이미지(LoadImage #4696·#4697·#4699·#4698). 방향마다 배경 제거 스위치가 켜져 있음 |
| Generator | `pixal3d`=Pixal3D 멀티뷰(ComfyUI 기본 노드), `trellis2`=TRELLIS.2 멀티뷰(visualbruno 노드). 고르지 않은 쪽은 `easy ab`·`easy blocker`가 막아 모델을 올리지 않음 |
| UseHi3D | 기본 `true`. `true`면 후처리 분기 전에 정면(front) 한 장과 그 알파 마스크로 형상을 정제한 뒤 `PostProcess`로 전달. `PostProcess=none`이어도 Hi3D는 실행됨. 불투명 입력은 전체 프레임을 참조하므로 배경 없는 RGBA 권장. |
| PostProcess | `none`=복구를 건너뛰고 Hi3D 결과(`UseHi3D=false`면 생성기 결과)를 그대로 전달. `wtivo`(기존 기본값)=Quad Reconstruct → WTiVo(Windows 서버 전용), `fillholes`=visualbruno FillHoles → Reconstruct → MeshLib FillHoles. |
| DirectToLowpoly | false=하이폴리만 저장, true=저폴리 함께 저장. (스위치 #4701·#4702) |
| TargetLowpolyTri | 저폴리 목표 삼각형 수(LODTailor #4553). 기본 30000. 애셋 목적에 따라 지정할 것. |
| SavePath | 서버 저장 접두사(#4695). 저폴리일 때는 `<SavePath>_lowpoly` |

- `*_mask`는 각 LoadImage의 알파 출력이라 따로 지정하지 않음.

## 출력 설명
Save3DAdvanced #4700 하나가 GLB를 저장.  
하이폴리는 선택한 후처리 결과를 목표 면 수 없이 저장한 것, 저폴리는 LODTailor #4553 → Fast Merge #4598 의 결과.  
`Hi3DRefine.reduce_faces=false`이며 LODTailor는 `DirectToLowpoly=true`에서만 실행됨.  
Linux용 FillHoles시 고밀도 메시를 MeshLib에 그대로 넘기므로 RAM 사용량과 처리 시간이 늘어날 수 있음. (필요시 MeshLib 전후 `Trellis2 simplify mesh` 노드 추가 제안할 것)
GLB를 불러와 형태, 닫힘(열린 가장자리·덩어리 수), 삼각형 수를 확인할 것.

## 실행 환경·주의사항
- Hi3D: [설치 목록과 커널 조건](../../references/install-tools.md#hi3d-optional-refinement). 고정된 공식 모델로 1024³, `model_swap`, tiled decode를 사용. 중간 파일 `3d/_hi3d_refined`를 최종 GLB와 비교해 측·후면 실루엣과 표면 디테일을 확인. `UseHi3D=false`면 어떤 후처리를 선택해도 Hi3D 모델을 로드하거나 이 중간 파일을 쓰지 않는다.
- 후처리가 Hi3D로 충분하다면 두 OS 모두 `PostProcess=none`. Linux에서 홀 메우기를 할 때는 `fillholes`.
- [Highpoly](Highpoly.md)와 같은 노드·모델·Blender가 필요.
- Pixal3D는 카메라 원근을 형상에 반영하므로, **따로 만든 파츠를 이어 붙일 때 맞지 않을 수 있음**.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" Highpoly-Multiview.json `
  --var "front=./input/front.png" --var "back=./input/back.png" `
  --var "left=./input/left.png" --var "right=./input/right.png" `
  --var Generator=pixal3d --var PostProcess=none --var UseHi3D=true --var DirectToLowpoly=false --var SavePath=3d/object `
  --out ./output/object
```
