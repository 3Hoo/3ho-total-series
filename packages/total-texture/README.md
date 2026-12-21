# `total-texture`

Stage 3 (**`S3 · 텍스처 · 표면`**)용 범용 멀티뷰 전사·복원·기하 그래디언트·데칼 패키지입니다. `asset.json`이나 특정 부위 스키마 없이 임의의 표준 `.glb`를 1급 입력으로 처리합니다.

- 담당 파이프라인 단계: [total-3d/README.md](../../skills/total-3d/README.md) · `S3`
- 설계/수용 기준: [docs/dev/total-texture/handoff.md](../../docs/dev/total-texture/handoff.md)

## CLI 명령 (`total-texture`)

모든 명령은 `--request <job.json>` 또는 직접 플래그로 같은 실행 경로를 사용합니다.

| 명령 | 역할 |
| :--- | :--- |
| `guides` | GLB 표면·슬롯·UV 기준 10뷰 가이드 렌더 |
| `bake` | 가이드에 정렬된 관측 이미지를 UV로 역투영·전사 (`--save-projection` 선택) |
| `repair` | 저장된 투영 결과 재복원 |
| `gradient` | 기하 맵(AO 등)과 램프 기반 그래디언트 합성 |
| `decal` | 정렬된 RGBA·노멀 데칼 합성 |

주요 공통 옵션: `--mesh <part.glb>`, `--source-license`, `--out <dir>`, `--slot`, `--material-index`, `--surface`, `--uv-set`.

## 설치 및 테스트

```powershell
python -m pip install -e packages/total-core -e packages/total-texture
python -m pytest -q packages/total-texture/tests
```

## 교체 · 독립성 경계

- `total-core`에만 의존하며 `total-retopo` / `total-material` / `total-motion`에 의존하지 않습니다.
- 대체 도구(Blender Cycles 베이크, `blender-ucupaint-texturing`, `UltraTex` 등)와 자유롭게 교체하거나 병행할 수 있습니다.
