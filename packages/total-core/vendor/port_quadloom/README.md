# port-quadloom (Port-Locked QuadWild-BiMDF Extension)

`CloudyTabzy/QuadLoom v0.5.0` (`GPL-3.0-or-later`) 기반 Safe Rust 크로스필드 올쿼드 솔버에 열린 경계 포트 잠금(`LockedLoop`)과 국소 구형 밀도 제어(`SizingSphere`)를 확장한 CLI 워크스페이스입니다.

- 라이선스: [LICENSE](LICENSE) (`GPL-3.0-or-later`, 별도 CLI 프로세스 경계로 호출)
- 핵심 확장 모듈: `crates/quadloom-core/src/quad/portlock.rs`, `crates/quadloom-cli/src/main.rs` (`--port-spec`)

## 빌드 및 단위 테스트

```powershell
cargo test -p quadloom-core quad::
cargo build --release -p quadloom-cli
```
