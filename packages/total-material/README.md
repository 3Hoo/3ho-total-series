# `total-material`

Stage 4 (**`S4 · 재질 · 프리뷰`**)와 Stage 5 (**`Assemble · 조립 룩 보정`**)용 범용 재질 정의·경량 프리뷰(`total-preview`)·배치별 룩 보정·UE 레시피 발행 패키지입니다. 무텍스처·멀티 슬롯 표준 `.glb`를 1급 입력으로 처리합니다.

- 담당 파이프라인 단계: [total-3d/README.md](../../skills/total-3d/README.md) · `S4`, `Assemble`, `Engine`
- 설계/수용 기준: [docs/dev/total-material/handoff.md](../../docs/dev/total-material/handoff.md)

## CLI 명령 (`total-material` / `total-preview`)

| 명령 | 역할 |
| :--- | :--- |
| `total-material define` | GLB(및 선택 `--textures` / `--spec`)에서 파츠 재질 정의(`material.json`)와 `M_`/`MI_` 레시피 생성 |
| `total-material preview` | 재질 정의 또는 GLB 기준 경량 프리뷰 시트 렌더 |
| `total-material calibrate` | 조립·배치 정보(`--assembly`)를 받아 파츠 원본은 유지한 채 배치별 색·거칠기 룩 보정 및 `handoff.json` 발행 |
| `total-material recipe` | 정의에서 UE 임포트용 `recipe.json` 출력 |
| `total-preview render` | 에디터 없이 단일 GLB 또는 `material.json` 프리뷰 시트를 빠르게 렌더 |

## 설치 및 테스트

```powershell
python -m pip install -e packages/total-core -e packages/total-material
python -m pytest -q packages/total-material/tests
```

## 교체 · 독립성 경계

- `total-core`에만 의존하며 `total-texture` 결과 폴더 없이 외부 맵이나 무텍스처 GLB로도 단독 실행됩니다.
- 프리뷰 렌더는 빠른 시각 확인용이며 실제 엔진 룩뎁 승인을 대체하지 않습니다.
