# 3d-animate-mocapanything

## 용도
**연구 재현 전용.** MoCapAnything V2는 리그와 영상에서 GLB·BVH를 생성하지만, 인간형과 사족보행 커스텀 리그의 제작 실증에 실패했다. 제작·자동 인계에는 사용하지 않는다. 특수·과격 동작과 크리처는 VLM 키잉, Control Rig 절차 제어와 보조 시뮬레이션을 조합한다.

## 입력 설명
| --var 키 | 의미 / 제약 |
|---|---|
| input_video | 동작 영상(LoadVideo). 로컬 경로는 자동 업로드. 앞 301프레임만 사용 |
| rig_path | 리깅된 메시(GLB/FBX, 아마추어 1개 + 스킨된 메시). 서버 절대 경로 또는 `ComfyUI/input`·`output` 기준 상대 경로. 자동 업로드 안 됨 |
| rig_name | 영문·숫자. 리그 전처리 캐시의 이름 |
| front | 리그가 바라보는 방향 `x,y,z`(리그 자체 좌표). 비우면 자동 추정, 대칭이 강해 추정이 실패하면 지정 |
| savepath | `ComfyUI/output` 아래 저장 접두사. 기본 `3d/anim/mocap` |

- 배경 제거는 BiRefNet(`RemoveBackground`)이 프레임마다 하고, 그 마스크가 알파로 들어간다. MaskPreview로 매트를 확인할 것.
- fps는 영상에서 읽는다.

## 출력 설명
`<savepath>.glb`(원래 리그 + `mocap` 액션)와 `<savepath>.bvh`. 첫 프레임의 몸 방향·위치를 리그의 휴지 자세에 맞추므로 카메라 시점은 결과에 남지 않는다.
GLB를 Blender에서 재생해 몸 방향 흔들림, 다리 접지, 관절 꺾임을 확인할 것.

## 실행 환경·주의사항
- 노드: 3HoComfyCustomNodes `MoCapAnything3Ho`. 별도 런타임과 서버 Blender가 필요하다([런타임 설치](../references/install-tools.md#animation-runtime-mocapanything-v2)).
- 같은 리그 파일은 전처리(약 1~3분)를 캐시해 두 번째부터 추론만 한다.
- 영상 속 생물과 리그의 종이 다르면 결과가 크게 무너진다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-animate-mocapanything.json `
  --var "input_video=./input/walk.mp4" --var rig_path=3d/rig/spider_rigged.glb `
  --var rig_name=Spider --var savepath=3d/anim/spider_walk --out ./output/anim
```
