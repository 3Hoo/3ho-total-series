# TotalHead Direct · 한 장에서 편집 가능한 17개 파츠까지

[얼굴 기준점 및 구강 보정 실험](direct_landmarks.md)에서 후속 모델과 비교 파일을 확인할 수 있다.

## 결과 확인

[Blender 검수 파일 7종 ZIP](../runs/direct/diverse/TotalHead_17parts_review.zip) · [분리 검사 전체 기록](../runs/direct/diverse/parts_audit.json)

Blender 5.2에서 `parts.blend`를 열고 Scene의 Custom Properties에서 Blink_L, JawOpen 등 11개 값을 조정한다. 전부 0이면 중립이다. 기본 색상은 오브젝트 구분용이다. 입력의 머리카락, 눈동자와 피부색을 예측하지 않는다. 아래 두 결과는 각 입력 인물의 모든 시점을 제외하고 학습했다.

| 입력 | 분리 결과 | 편집 파일 |
| --- | --- | --- |
| ![Inspector](../runs/direct/diverse/inspector/frame_0000.png) | ![Inspector 파츠](../runs/direct/diverse/without_inspector/routed/unseen/parts.png) | [Inspector 분리본](../runs/direct/diverse/without_inspector/routed/unseen/parts.blend) · [연결본](../runs/direct/diverse/without_inspector/routed/unseen/head.blend) |
| ![Sam](../runs/direct/diverse/sam/frame_0000.png) | ![Sam 파츠](../runs/direct/diverse/without_sam/routed/unseen/parts.png) | [Sam 분리본](../runs/direct/diverse/without_sam/routed/unseen/parts.blend) · [연결본](../runs/direct/diverse/without_sam/routed/unseen/head.blend) |

기존 [Vincent](https://studio.blender.org/characters/vincent/v1/) 기반의 코, 눈매, 턱과 목이 두 결과에 강하게 남는다. 두 캐릭터의 최종 인상 재현, 새로운 얼굴별 토폴로지 설계, 모든 표정에서 파츠 간 무관통과 상용 게임 납품 품질은 미달이다.

## 로컬 실행

기존 학습 결과와 [DINO 경로](cross_rig.md)를 갖춘 모델 폴더에서 실행한다. 머리 전체가 보이는 정사각형 입력을 권한다. 기본값은 기존 4종 회귀기다. 새 6종 조건부 보정은 실험용으로 선택한다. 같은 파일 이름으로 반복 실행하려면 다른 출력 폴더를 지정한다.

~~~powershell
& $py tools/direct_image_to_parts.py input.png
& $py tools/direct_image_to_parts.py input.png --anatomy runs/direct/diverse/six/routed/anatomy.npz --out runs/direct/parts_six
~~~

기본 경로는 `runs/direct/parts/input/`이다. `head.blend`는 연결된 편집 원본이다. `parts.blend`는 피부, 좌우 눈썹·안구·각막, 좌우 위아래 눈꺼풀, 위아래 입술, 입 안쪽, 혀, 위아래 치아 17개 오브젝트다. 숨긴 `Rig.Welded`가 코너 법선을 제공한다. 별도의 입력 메시가 필요하지 않다. 오브젝트를 이동하거나 경계 정점을 한쪽에서만 편집하면 틈이 생길 수 있다. 경계를 바꾸려면 연결본에서 작업하는 편이 안전하다. `parts.png`는 중립 상태 영역 검수용이며 `head.obj`는 분리 전 결과다.

[이미지 추론](../tools/direct_image_to_parts.py) → [학습된 루프 선택과 파츠 보정](rings.md) → [Blender 제어망](../tools/direct_blend.py) → [파츠 분리](../tools/direct_parts.py) 순서다. 얼굴의 넓은 변형 마스크에는 턱이 포함돼 있어 입술에 그대로 사용하지 않는다. 기준망에 있는 28쿼드 고리 4줄과 눈꺼풀의 20쿼드 경계를 추적하고, 루프 정책이 나눈 자식 면은 원래 면에 맞춰 배정한다. 혀와 눈 주위 내부는 예측한 부위 가중치, 구강 내부는 목 경계와의 연결 여부를 사용한다. 이 분리는 지정한 제작망 전용 후처리다. 원래 Skin의 면을 한 번씩만 배정하고, 각 면과 코너, 정점에 원본 인덱스를 남긴다.

7명 정면 파일에서 중립 1개, 각 제어의 0.5와 1.0 총 22개, 복합 표정 1개를 재생했다. 168회에서 분리 경계 위치와 코너 법선 벡터의 최대 차이는 0이었다. 정준 좌표 최대 오차는 7.75×10⁻⁸ 이하였고 코너 UV가 일치했다. 이 검사는 분리 과정에서 생긴 변화를 측정한다. 원래 눈과 피부가 접촉하거나 치아가 입술을 뚫는지는 별도로 확인해야 한다.

## 데이터와 실제 학습

[Inspector](https://sketchfab.com/3d-models/inspector-8a911a4788444d3eabbf7543c3642315) 원작 Pino_156과 [Stand-Up Sam](https://sketchfab.com/3d-models/stand-up-sam-96ed8b025c8441ce94c6c96f5a4aeb21) 원작 XelaDoesArt의 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 공개 파일을 사용했다. 게시자·다운로드 조건·NoAI 태그, 내장 출처와 SHA-256, 기존 평가 목록을 대조했다. 원본 바인드 자세를 정준화하고 얼굴 중심으로 UV 색상을 렌더했다. 두 원본의 머리·눈·눈썹과 입 기준점만 감독 신호로 사용했다. Inspector의 열린 두피는 앞뒤 깊이 학습에서 제외했다. 콜로소 강의 자료는 포함하지 않았다. 원본 연결 구조도 이 두 캐릭터에서 가져오지 않았다.

기존 4종 282장에 0°, ±14°, ±28°, ±40° 각 7장씩 추가했다. 총 296장의 고정 DINO 패치로 54개 단면 비율의 릿지 회귀와 머리 마스크·5개 표식의 밀집 회귀를 학습했다. 296장은 서로 다른 사람 6종이다. 특정 인물을 제외한 실험은 5종 289장씩이다. 기존 지도학습 400회와 RLOO 500회로 학습한 루프 정책은 이번 비교에서 고정했다. `routed`는 입력 특징이 기존 4종보다 추가 원작에 더 가까울 때만 새 회귀기를 섞는다. 전환 폭은 학습 집합 원작별 특징 중심 사이의 코사인 거리로 산정한다.

| 개발 비교 | 기존 5명 피부 P95 | 기존 5명 눈 중심 | Inspector 눈 중심 | Sam 눈 중심 | Sam 피부 P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 기존 4종 | 17.09% | 10.02% | 15.70% | 8.37% | 16.56% |
| 단순 확장 | 17.91% | 10.75% | 14.91% | 6.06% | 16.48% |
| 구도 보정 | 18.32% | 12.93% | 15.87% | 5.68% | 15.84% |
| 유사도 조건부 보정 | 17.05% | 9.88% | 15.34% | 7.10% | 16.71% |

정준 좌표의 최대 변 길이 2 기준으로 양방향 최근접 정점 거리 각각의 95백분위 중 큰 값을 사용했다. 눈 중심은 좌우 눈 정점 평균 위치 사이의 오차다. 눈 구조가 다른 인물은 이 지표가 시선이나 눈꺼풀의 정확도를 대변하지 않는다. Inspector의 두피 전체 오차는 계산하지 않았다. 기존 5명은 교정용 3시점씩이다. 여러 방법을 같은 표본에서 비교해 독립 최종 평가로 해석할 수 없다. 조건부 보정은 기준 리그 36장의 면 연결을 유지했지만 기존 5명 중 한 명은 시점에 따라 루프 선택이 변했다. 15장 중 12장에서 정답보다 기존 리그 평균에 가까웠고 Sam도 7장 모두 그랬다. 가중치를 기본값으로 승격하지 않았다.

[두 새 작가 교차 검사](../runs/direct/diverse/holdout.json) · [51장 조건부 보정 검사](../runs/direct/diverse/six/routed/audit.json) · [로컬 모델](../runs/direct/diverse/six/routed/anatomy.npz)

## 재현

기존 원작 파일과 학습 캐시가 있는 PC에서 실행한다. `data/raw/direct_license`에 작가 게시 정보가 있어야 하며 기존 4종 train.npz의 해시를 확인한다. 아래 명령은 실험 폴더를 다시 쓴다.

~~~powershell
& $py tools/direct.py diverse
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_diverse_views.py
foreach ($name in 'inspector','sam') {
    & $py tools/direct.py patches --folder "runs/direct/diverse/$name" --count 7 --batch-size 2
}
& $py tools/direct.py diverse_fit
& $py tools/direct.py diverse_eval --panel
$dir = "runs/direct/diverse/without_inspector/routed/unseen"
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- $dir
& $bl -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_parts.py -- --preview $dir
~~~

현재 병목은 독립 제작 캐릭터와 부위별 대응 데이터다. 이 실험은 로컬에서 끝났으며 H100을 대여하지 않았다. [3090·H100 확장 절차](direct.md)의 1,000스텝 처리량 측정과 12시간 미만 세션 재개 절차는 학습 원본이 늘고 GPU가 병목일 때 사용한다.
