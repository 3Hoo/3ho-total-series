# 3d-gen-trellis2

## 용도
TRELLIS.2 단일뷰의 기존 설정 비교용입니다. 단일뷰 기본은 [Kandinsky3D](3d-gen-kandinsky3d.md), 같은 계열의 대안은 [visualbruno SV](3d-gen-trellis2-visualbruno.md)입니다.

## 입력 설명
`image`: 이미지 1장. `seed`: 구조 샘플링 시드. `SavePath`는 저장 접두사.

## 출력 설명
`Trellis2ExportMesh` #4526. TRELLIS.2 디코더의 메시를 Y-up으로 변환하며 별도 홀 메우기나 리메시는 돌리지 않습니다. 생성물은 형상용 GLB이며 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
기존 visualbruno TRELLIS.2 생성 설정과 모델(`microsoft/TRELLIS.2-4B`)을 사용합니다.

**만화풍 일러스트를 그대로 넣지 않습니다.** 캐릭터 대신 내용 없는 얇은 사각 판이 나올 수 있습니다. 배경 제거가 정상이어도 생기며, 시험한 그림에서는 시드·여백·guidance를 바꾸거나 외곽선을 지우거나 음영을 덧칠해도 그대로였습니다. TRELLIS.2 개발자는 학습 데이터의 평면 그림을 원인으로 추정하고 [3D 렌더처럼 바꾸기](https://github.com/microsoft/TRELLIS.2/issues/45)를 권합니다. [image-edit-qwen](image-edit-qwen.md)으로 렌더풍 그림을 만들어 입체를 확인합니다. 결과의 한 축이 다른 축의 5%보다 얇으면 이 경우를 의심합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-gen-trellis2.json --var "image=front.png" --out ./output/review
```

일러스트라면 먼저 렌더풍으로 바꿉니다.
```powershell
uv run python "$skill/run_workflow.py" image-edit-qwen.json --var "input=illustration.png" --var do_refine_prompt=false `
  --var "prompt=Turn this into a 3D rendered vinyl figure of the same character: smooth volumetric shading, soft studio light, visible depth and shadows, no black outlines, same pose and framing, plain light gray background" `
  --var width=1024 --var height=1024 --out ./output/render
```
