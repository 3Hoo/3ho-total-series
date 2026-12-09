# TotalHead

단일 컨셉 이미지로부터 **스타일에 맞는 눈 구조(다층 카드/곡면 UV vs 3D 구형 안구)와 분리된 파츠, 애니메이션 가능한 쿼드 토폴로지, 페이셜 리깅(Shape Keys)** 을 갖춘 3D 헤드를 생성하는 로컬 AI 모델입니다.

## 아키텍처 개요
1. **StdGEN 스타일 모듈 분해 (`TotalHead` / `HairDeck` / `TotalCloth`):**
   - 입력 초상(헤어·의상 포함)에서 머리카락·가림 요소를 분리하고 **순수 헤드 + 의미 파츠(`Skin`, `Eye.L`, `Eye.R`, `Brow/Lash`)** 만 정준 좌표계(`+Z` 위, `-Y` 정면)로 생성합니다.
2. **이중 분기 구조 (`total_head/model.py`):**
   - **Branch 1 (Semantic Router & 3D Landmark Predictor):** frozen DINOv2 ViT-L/14 패치 토큰 + 다중 스케일 공간 피라미드로부터 아키타입 모드(`anime_sheet` vs `stylized_globe`)와 3D 눈꺼풀 자유연·입술·눈썹 경계 곡선을 예측합니다.
   - **Branch 2 (Archetype-Conditioned Cross-Attention Quad Generator):** 선택된 마스터 쿼드 아키타입의 각 정점(파츠 임베딩 포함)이 2D 이미지 패치 토큰에 Cross-Attention하고, **실제 쿼드 에지 그래프 위에서 메시지 패싱**하여 찢어짐 없는 중립 조형과 표정 보정 잔차(`Blink_L/R`, `JawOpen`, `Smile_L/R`, `Gaze`)를 예측합니다.
   - **LoRA 어댑터 (`total_head/lora.py`):** 이미지 투영·Cross-Attention·잔차 헤드에 내장되어 소수 캐릭터만으로 서양 카툰·특정 화풍을 추가 적응할 수 있습니다.

## 주요 스크립트
- `tools/build_ict_dataset.py`: ICT-FaceKit Light (MIT) 기반 대량 쿼드 헤드 + ARKit 표정 코퍼스 생성
- `tools/build_broadside_dataset.py`: Broadside 2037 (CC0) 아니메 VRM 수집, 헤어-온 입력 렌더 및 헤어-스트립 타깃 추출
- `tools/build_archetypes.py`: 마스터 쿼드 아키타입(`anime_akane`, `ict_globe`) 및 검증/LoRA 벤치마크 팩 구축
- `total_head/train.py`: 베이스 모델 학습
- `total_head/train_lora.py`: 스타일 LoRA 어댑터 학습
- `total_head/infer.py` / `total_head/export_blender.py`: 단일 이미지 → 분리 파츠 쿼드 `.blend`/`.glb` 내보내기
