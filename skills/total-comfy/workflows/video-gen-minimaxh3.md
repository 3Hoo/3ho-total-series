# video-gen-minimaxh3

## 용도
MiniMax H3 텍스트 또는 이미지 참조 영상

## 입력 설명
`prompt`, `ref_count=0..9`, `ref1_image`~`ref9_image`, `seed`, `width`, `height`, `duration`, `turbo`, `savepath`. 참조 0장은 텍스트만, 1–9장은 참조 모드입니다.

## 출력 설명
`SaveVideo` #108. MP4 영상·오디오를 저장합니다.

## 실행 환경·주의사항
참조 이미지 수에 맞춰 `ref_count`와 `ref1_image`부터 순서대로 지정합니다. 텍스트·참조 프리셋 모두 같은 JSON을 호출합니다. 참조 영상·오디오 입력은 없습니다.

## 실행 예시
```powershell
uv run python "skills/total-comfy/run_workflow.py" video-gen-minimaxh3.json --var ref_count=0 --var "prompt=A lantern swings in a light wind" --out ./output/review
```
