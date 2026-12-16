# ref-to-image-moss-snapref

## 용도
MOSS SnapRef 참조 기반 신규 이미지

## 입력 설명
`prompt`, `ref_count=1..4`, `ref1_image`~`ref4_image`, `strength`, `fidelity`, `weight_1`~`weight_4`, `seed`, `width`, `height`, `savepath`. 앞에서부터 실제 참조 수를 채웁니다.

## 출력 설명
`SaveImage` #10. 원본을 편집하지 않고 같은 캐릭터의 새 컷을 생성합니다.

## 실행 환경·주의사항
`nodes.txt`의 SnapRef Moss와 `models.txt`의 `[moss-snapref]`가 필요합니다. **MOSS-Image Base BF16**과 전용 SnapRef PRE1 어댑터를 사용합니다. 참조에서는 정체성과 화풍이 함께 전달되고 의상도 따라올 수 있습니다. 의상 변경은 별도의 `image-edit-*`에서 처리하거나 `fidelity`를 낮추고 정체성 유지 여부를 비교합니다. CLI는 꺼진 슬롯에 필요한 검증용 이미지를 자동으로 넣습니다. UI에서 직접 실행할 때는 서버가 꺼진 슬롯의 파일도 요구하면 존재하는 이미지를 선택합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" ref-to-image-moss-snapref.json --var "ref1_image=character.png" --var "prompt=In a busy night market" --out ./output/review
```
