# 3ho My AI Models

게임·애니메이션 제작에 쓸 로컬 AI 모델을 연구하고 학습합니다. 각 모델의 코드·데이터 목록·재현 방법은 `models/<모델명>/`에 둡니다.

| 모델 | 목적 | 현재 제공 |
|---|---|---|
| [TotalHead](models/total-head/README.md) | 컨셉 원화·멀티뷰 하이폴리 기반 가변 안구 수(N) 무마스터 올쿼드 두상·NPR 텍스처·페이셜 리그 생성 | 멀티뷰 하이폴리 패킷 추출기, 무마스터 절차적 커브 띠 + Safe Rust `port-quadloom` 올쿼드·자동 UV·가동 리그 조립기 |
| [FaceHead](models/face-head/README.md) | 실사·아니메·서양 카툰 컨셉에서 저폴리 헤드와 표정 변형 생성 | 승인 데이터 전처리, CUDA 훈련·재개, Linux 실행 번들 |
| [CharacterTopo](models/character-topo/README.md) | 3ho-pi-settings의 3D 캐릭터 파이프라인용 모션 조건부 토폴로지·파츠 조립 | 공개 원본 기반 전처리 도구와 제작급 조립 검증 명세 |
