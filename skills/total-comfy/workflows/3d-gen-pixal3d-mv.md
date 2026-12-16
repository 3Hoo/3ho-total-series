# 3d-gen-pixal3d-mv

## 용도
Pixal3D 4뷰 초벌 형상

## 입력 설명
`front`, `back`, `left`, `right`: 같은 대상의 4뷰, 좌우는 대상 기준. `RemoveBackground=true`는 BiRefNet, `false`는 네 PNG의 알파. `seed`: 구조·형상 샘플링 시드. `SavePath`는 저장 접두사.

## 출력 설명
`Save3DAdvanced` #4700. 기존 Pixal3D 4뷰 조건을 유지합니다. 생성물은 형상용 GLB이며 최종 UV/텍스처·리토폴로지를 보장하지 않습니다.

## 실행 환경·주의사항
Pixal3D 멀티뷰 체크포인트, TRELLIS.2 shape VAE, MoGe, BiRefNet이 필요합니다.

## 실행 예시
```powershell
uv run python "$skill/run_workflow.py" 3d-gen-pixal3d-mv.json --var "front=front.png" --var "back=back.png" --var "left=left.png" --var "right=right.png" --out ./output/review
```
