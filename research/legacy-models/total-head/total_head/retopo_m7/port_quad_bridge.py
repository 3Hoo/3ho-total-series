"""TotalHead re-export of the shared Safe-Rust `port-quadloom` CLI bridge from `total_core`."""

from __future__ import annotations

from total_core.port_quad import (
    DEFAULT_CLI,
    VENDOR_QUADLOOM_DIR,
    PortQuadResult,
    resolve_quadloom_cli as _resolve_quadloom_cli,
    solve_port_locked_quads,
)

__all__ = [
    "DEFAULT_CLI",
    "PortQuadResult",
    "VENDOR_QUADLOOM_DIR",
    "_resolve_quadloom_cli",
    "solve_port_locked_quads",
]
