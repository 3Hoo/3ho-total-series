# CharacterTopo

3ho-pi-settings의 3D 캐릭터 파이프라인용 로컬 모델 연구입니다. 시선·표정·관절에 맞는 토폴로지와 의상·눈·헤어 등 조립 가능한 파츠가 목표입니다. [범위 및 작업 현황](docs/dev/guided-retopology/handoff.md) · [모델 운영 지침](AGENTS.md)

## 3D 검증

**ZZZ급 상용 게임 납품 완성도가 최저 기준입니다.** 저품질 대역 메시로는 개인 벤치마크나 스모크 테스트도 하지 않습니다. 조립 벤치마크는 품질과 용도별 사용권이 확인된 에셋을 확보하기 전까지 대기 상태입니다. [품질·데이터 운영 지침](AGENTS.md)을 먼저 확인하세요.

## 제작급 에셋 사전 확인

[후보 원장](data/asset_candidates.json)과 [원본 확보 현황](docs/dev/guided-retopology/tasks/T4.md)을 확인합니다. 품질 승인·목적별 권리·가족 분할·로컬 체크섬을 확인한 원본만 준비 완료로 집계합니다. 모델 폴더에서 다음 명령을 실행합니다.

```powershell
python tools/qualify_assets.py data/asset_candidates.json --purpose private-eval --inspect-only
python tools/qualify_assets.py data/asset_candidates.json --purpose train --inspect-only
```

사전 확인을 자동화할 때 `--inspect-only`를 빼면 적격 원본이 0건인 경우 종료 코드 2로 멈춥니다. 이 도구는 Blender를 열거나 품질을 자동 판정하지 않습니다.

## 기존 전처리 도구

Windows의 Blender 5.2.1과 Python 3.12 이상에서 아래 도구를 실행할 수 있습니다. [기존 수집 목록](data/pilot_sources.json)은 파일 형식 연구에 사용한 출처 기록입니다. 이 목록은 제작급 테스트 자산의 허용 목록이 아니며 아래 명령에는 품질·권리 검수를 마친 별도 매니페스트와 케이스만 넣습니다.

```powershell
python tools/fetch_pilot.py $manifest
blender --background --factory-startup --disable-autoexec --python-exit-code 1 `
  --python tools/prepare_dataset.py -- audit --manifest $manifest --output runs/repro/audit.json
```

## 학습 쌍 생성과 확인

```powershell
Get-ChildItem $caseDirectory -Filter '*.json' | ForEach-Object {
    blender --background --factory-startup --disable-autoexec --python-exit-code 1 `
      --python tools/prepare_dataset.py -- pair --manifest $manifest `
      --config $_.FullName --output "runs/repro/$($_.BaseName)"
    if ($LASTEXITCODE -ne 0) { throw "Pair failed: $($_.BaseName)" }
}
```

`input.npz`에는 연결 정보 없는 표면 샘플, 법선, 관절 힌트, 삼각형 예산이 들어갑니다. `target.npz`에는 아티스트 원본 면 연결, 표본 힌지 포즈의 정점, 그 포즈에 사용한 웨이트가 들어갑니다. `metadata.json`은 출처·좌표계·해시를 보관합니다. 샘플 입력은 원본 저폴리에서 만든 합성 표면이고, 포즈는 기존 리그의 웨이트를 이용한 합성 단일 관절 테스트입니다. 이 CLI는 데이터 전처리 도구이며, 학습된 변환기나 제작 품질을 평가하는 도구가 아닙니다. `$manifest`는 검수한 소스 매니페스트 경로, `$caseDirectory`는 그 소스에 대응하는 케이스 폴더입니다.
