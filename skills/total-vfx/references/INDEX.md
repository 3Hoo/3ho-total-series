# VFX Pipeline References Index

필요한 작업 단계나 직면한 기술적 문제에 해당하는 문서만 선택적으로 참고한다.

| 문서 | 담당 영역 | 언제 읽어야 하는가 (핵심 내용) |
| :--- | :--- | :--- |
| **[unreal.md](unreal.md)** | Unreal Material / Niagara / MCP | • **VFX 마스터 머티리얼 구현 패턴**: 리맵 Erosion(`cut = erosion * (1 + soft)`), 극좌표 `atan2` Mip Seam 제거(`ddx/ddy`), 메시 리빌 & 인버티드 헐 외곽선, 양면 구체(`TwoSidedSign`), 볼륨 디더(`DitherTemporalAA`), 임팩트 프레임 포스트프로세스<br>• **Niagara & 게임 연동 팁**: 속도 정렬 스트레치(`Velocity Aligned`), 손 소켓 지면 파동 월드 수평 유지(`Attached = false`), 투사체 `Location Event` 리본 트레일, `NDC`/`Stateless Emitter` 및 `AutoRelease` 풀링<br>• **`unreal-mcp` 라이브 에디터 안전 수칙**: 그래프 수정 직렬화·컴파일 검증, 크래시/타임아웃 시 즉시 호출 중단 규칙 |
