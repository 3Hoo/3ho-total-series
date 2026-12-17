"""Native Quad-Strip + Block-Offset Tokenizer with exact FSM grammar masking for TotalHead-AR."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np


@dataclass
class FSMState:
    """Finite-state grammar tracker preventing invalid token sequences during autoregressive decoding."""

    phase: str = "EXPECT_PART_OR_EOS"
    # Phases:
    #   EXPECT_PART_OR_EOS : start of mesh (requires PART_0..4; or EOS only if mesh non-empty)
    #   EXPECT_FIRST_CMD   : right after PART_p (requires STRIP_START / ISO_QUAD / ISO_TRI)
    #   EXPECT_CMD         : between faces/strips (PART_0..4 / STRIP_START / ISO_QUAD / ISO_TRI / EOS)
    #   EXPECT_STRIP_CMD   : inside active quad-strip (BLOCK to continue quad / TRI_STEP / above cmds)
    #   EXPECT_BLOCK       : waiting for vertex BLOCK token (rem_verts > 0)
    #   EXPECT_OFFSET      : waiting for vertex OFFSET token (rem_verts > 0)
    rem_verts: int = 0
    in_strip: bool = False
    has_any_face: bool = False
    faces_in_part: int = 0
    last_part: int = -1
    next_phase_after_verts: str = "EXPECT_CMD"
    emitted_verts_in_op: int = 0


class QuadStripTokenizer:
    """Lossless compressive quad+tri mesh tokenizer combining Block-Offset coords with Quad-Strip traversal."""

    PAD_TOKEN = 0
    BOS_TOKEN = 1
    EOS_TOKEN = 2
    PART_START = 3
    NUM_PARTS = 5  # 0=skin, 1=eye_left, 2=eye_right, 3=brow_lash, 4=oral
    STRIP_START = 8
    TRI_STEP = 9
    ISO_QUAD = 10
    ISO_TRI = 11
    SYM_HALF = 12
    SYM_FULL = 13
    QUAD_AUTO = 14
    QUAD_LOW = 15
    QUAD_MID = 16
    QUAD_HIGH = 17
    COORD_START = 18

    QUAD_LOW_MAX = 1000
    QUAD_MID_MAX = 2200

    def __init__(
        self,
        resolution: int = 128,
        block_size: int = 8,
        offset_size: int = 16,
        half_mode: bool = True,
    ) -> None:
        if block_size * offset_size != resolution:
            raise ValueError(f"block_size ({block_size}) * offset_size ({offset_size}) must equal resolution ({resolution})")
        self.resolution = int(resolution)
        self.block_size = int(block_size)
        self.offset_size = int(offset_size)
        self.half_mode = bool(half_mode)

        self.num_blocks = self.block_size ** 3
        self.num_offsets = self.offset_size ** 3
        self.block_start = self.COORD_START
        self.block_end = self.block_start + self.num_blocks
        self.offset_start = self.block_end
        self.offset_end = self.offset_start + self.num_offsets
        self.vocab_size = self.offset_end

    @classmethod
    def quad_count_to_bucket(cls, n_quads: Optional[int]) -> str:
        if n_quads is None or int(n_quads) <= 0:
            return "auto"
        nq = int(n_quads)
        if nq < cls.QUAD_LOW_MAX:
            return "low"
        if nq <= cls.QUAD_MID_MAX:
            return "mid"
        return "high"

    @classmethod
    def sym_to_token(cls, sym_mode: str) -> int:
        m = str(sym_mode).lower().strip()
        if m == "half":
            return cls.SYM_HALF
        if m == "full":
            return cls.SYM_FULL
        raise ValueError(f"Unsupported sym_mode={sym_mode!r}; expected 'half' or 'full'")

    @classmethod
    def bucket_to_token(cls, quad_bucket: str) -> int:
        b = str(quad_bucket).lower().strip()
        mapping = {
            "auto": cls.QUAD_AUTO,
            "low": cls.QUAD_LOW,
            "mid": cls.QUAD_MID,
            "high": cls.QUAD_HIGH,
        }
        if b not in mapping:
            raise ValueError(f"Unsupported quad_bucket={quad_bucket!r}; expected auto|low|mid|high")
        return mapping[b]

    def build_prompt_tokens(self, sym_mode: str = "half", quad_bucket: str = "auto") -> List[int]:
        return [self.BOS_TOKEN, self.sym_to_token(sym_mode), self.bucket_to_token(quad_bucket)]

    def detect_sym_mode(self, tokens: np.ndarray | List[int]) -> str:
        for t in tokens[:4]:
            ti = int(t)
            if ti == self.SYM_HALF:
                return "half"
            if ti == self.SYM_FULL:
                return "full"
        return "half" if self.half_mode else "full"

    def quantize(self, verts: np.ndarray, half_mode: Optional[bool] = None) -> np.ndarray:
        """Quantize float32 vertices to integer grid [0, resolution - 1]^3."""
        hm = self.half_mode if half_mode is None else bool(half_mode)
        v = np.asarray(verts, dtype=np.float32)
        q = np.empty_like(v, dtype=np.int32)
        scale = float(self.resolution - 1)
        if hm:
            q[:, 0] = np.rint(np.clip(v[:, 0], 0.0, 1.0) * scale).astype(np.int32)
        else:
            q[:, 0] = np.rint((np.clip(v[:, 0], -1.0, 1.0) * 0.5 + 0.5) * scale).astype(np.int32)
        q[:, 1] = np.rint((np.clip(v[:, 1], -1.0, 1.0) * 0.5 + 0.5) * scale).astype(np.int32)
        q[:, 2] = np.rint((np.clip(v[:, 2], -1.0, 1.0) * 0.5 + 0.5) * scale).astype(np.int32)
        return np.clip(q, 0, self.resolution - 1)

    def dequantize(self, q: np.ndarray, half_mode: Optional[bool] = None) -> np.ndarray:
        """Convert quantized grid [0, resolution - 1]^3 back to canonical float32 coordinates."""
        hm = self.half_mode if half_mode is None else bool(half_mode)
        q = np.asarray(q, dtype=np.float32)
        v = np.empty_like(q, dtype=np.float32)
        scale = float(self.resolution - 1)
        if hm:
            v[:, 0] = q[:, 0] / scale
        else:
            v[:, 0] = (q[:, 0] / scale) * 2.0 - 1.0
        v[:, 1] = (q[:, 1] / scale) * 2.0 - 1.0
        v[:, 2] = (q[:, 2] / scale) * 2.0 - 1.0
        return v

    def q_to_tokens(self, q: Tuple[int, int, int]) -> Tuple[int, int]:
        qx, qy, qz = int(q[0]), int(q[1]), int(q[2])
        bx, ox = divmod(qx, self.offset_size)
        by, oy = divmod(qy, self.offset_size)
        bz, oz = divmod(qz, self.offset_size)
        b_id = (bz * self.block_size + by) * self.block_size + bx
        o_id = (oz * self.offset_size + oy) * self.offset_size + ox
        return self.block_start + b_id, self.offset_start + o_id

    def tokens_to_q(self, block_tok: int, offset_tok: int) -> Tuple[int, int, int]:
        b_id = int(block_tok) - self.block_start
        o_id = int(offset_tok) - self.offset_start
        bz, rem_b = divmod(b_id, self.block_size * self.block_size)
        by, bx = divmod(rem_b, self.block_size)
        oz, rem_o = divmod(o_id, self.offset_size * self.offset_size)
        oy, ox = divmod(rem_o, self.offset_size)
        return (
            bx * self.offset_size + ox,
            by * self.offset_size + oy,
            bz * self.offset_size + oz,
        )

    def encode(
        self,
        verts: np.ndarray,
        faces: np.ndarray,
        face_parts: np.ndarray,
        sym_mode: Optional[str] = None,
        quad_bucket: str = "auto",
    ) -> np.ndarray:
        """Encode canonical mesh into a compact Quad-Strip Block-Offset token array (with BOS, SYM, QUAD & EOS)."""
        mode = ("half" if self.half_mode else "full") if sym_mode is None else str(sym_mode).lower().strip()
        q_raw = self.quantize(verts, half_mode=(mode == "half"))

        # Merge vertices that map to identical quantized coordinates, sorted bottom-up (z, y, x)
        unique_coords = sorted({(int(c[0]), int(c[1]), int(c[2])) for c in q_raw}, key=lambda c: (c[2], c[1], c[0]))
        coord_to_vid: Dict[Tuple[int, int, int], int] = {c: i for i, c in enumerate(unique_coords)}
        old_to_new = np.array([coord_to_vid[(int(c[0]), int(c[1]), int(c[2]))] for c in q_raw], dtype=np.int32)
        v_tokens: List[Tuple[int, int]] = [self.q_to_tokens(c) for c in unique_coords]
        v_coords = unique_coords

        # Clean faces per part ID (0..4)
        faces_by_part: Dict[int, List[Tuple[int, ...]]] = defaultdict(list)
        for f, fp in zip(faces, face_parts):
            pid = int(fp)
            if pid < 0 or pid >= self.NUM_PARTS:
                pid = 0
            mapped = [int(old_to_new[int(vi)]) for vi in f if int(vi) >= 0]
            dedup: List[int] = []
            for vi in mapped:
                if not dedup or dedup[-1] != vi:
                    dedup.append(vi)
            if len(dedup) > 1 and dedup[0] == dedup[-1]:
                dedup.pop()
            if len(dedup) < 3 or len(set(dedup)) < 3:
                continue
            # Rotate each face deterministically so its lowest vertex comes first
            k_min = min(range(len(dedup)), key=lambda idx: dedup[idx])
            rot = tuple(dedup[k_min:] + dedup[:k_min])
            faces_by_part[pid].append(rot[:4] if len(rot) >= 4 else rot)

        seq: List[int] = self.build_prompt_tokens(sym_mode=mode, quad_bucket=quad_bucket)
        for pid in range(self.NUM_PARTS):
            part_faces = faces_by_part.get(pid, [])
            if not part_faces:
                continue
            seq.append(self.PART_START + pid)
            # Sort bottom-up by vertex indices (which are already sorted by z, y, x)
            part_faces.sort()

            # Separate quads and tris for clean quad-strip extraction
            n_f = len(part_faces)
            used = [False] * n_f
            # Directed half-edge -> list of (face_idx, corner_pos) for quads
            dir_edge_to_quads: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
            dir_edge_to_tris: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
            for fi, fl in enumerate(part_faces):
                k = len(fl)
                target = dir_edge_to_quads if k == 4 else dir_edge_to_tris
                for ci in range(k):
                    target[(fl[ci], fl[(ci + 1) % k])].append((fi, ci))

            for start_fi in range(n_f):
                if used[start_fi]:
                    continue
                fl = part_faces[start_fi]
                if len(fl) == 3:
                    # Emit standalone tri (unless a quad step later consumed it)
                    used[start_fi] = True
                    seq.append(self.ISO_TRI)
                    for vi in fl:
                        seq.extend(v_tokens[vi])
                    continue

                # Pick starting cyclic rotation (among 4) that yields the longest quad strip
                best_chain: List[Tuple[int, int]] = []
                for rot_ci in range(4):
                    chain: List[Tuple[int, int]] = [(start_fi, rot_ci)]
                    visited_local = {start_fi}
                    a0 = fl[(rot_ci + 3) % 4]
                    b0 = fl[(rot_ci + 2) % 4]
                    cur_edge = (a0, b0)
                    while True:
                        nxt = None
                        for cand_fi, cand_ci in dir_edge_to_quads.get(cur_edge, ()):
                            if not used[cand_fi] and cand_fi not in visited_local:
                                nxt = (cand_fi, cand_ci)
                                break
                        if nxt is None:
                            break
                        chain.append(nxt)
                        visited_local.add(nxt[0])
                        q_nxt = part_faces[nxt[0]]
                        c_nxt = nxt[1]
                        cur_edge = (q_nxt[(c_nxt + 3) % 4], q_nxt[(c_nxt + 2) % 4])
                    if len(chain) > len(best_chain):
                        best_chain = chain

                if len(best_chain) == 1:
                    # Single quad without continuation: ISO_QUAD is equal cost (9 tokens) and simpler
                    used[start_fi] = True
                    seq.append(self.ISO_QUAD)
                    for vi in fl:
                        seq.extend(v_tokens[vi])
                else:
                    # Emit full quad strip: STRIP_START v0 v1 + (v2, v3) per quad in strip
                    fi0, ci0 = best_chain[0]
                    q0 = part_faces[fi0]
                    seq.append(self.STRIP_START)
                    seq.extend(v_tokens[q0[ci0]])
                    seq.extend(v_tokens[q0[(ci0 + 1) % 4]])
                    for fi_k, ci_k in best_chain:
                        used[fi_k] = True
                        qk = part_faces[fi_k]
                        seq.extend(v_tokens[qk[(ci_k + 2) % 4]])
                        seq.extend(v_tokens[qk[(ci_k + 3) % 4]])

                    # Optionally append 1 trailing triangle sharing the final active edge
                    last_fi, last_ci = best_chain[-1]
                    ql = part_faces[last_fi]
                    tail_edge = (ql[(last_ci + 3) % 4], ql[(last_ci + 2) % 4])
                    for cand_fi, cand_ci in dir_edge_to_tris.get(tail_edge, ()):
                        if not used[cand_fi]:
                            used[cand_fi] = True
                            tri = part_faces[cand_fi]
                            seq.append(self.TRI_STEP)
                            seq.extend(v_tokens[tri[(cand_ci + 2) % 3]])
                            break

        seq.append(self.EOS_TOKEN)
        _ = v_coords
        return np.asarray(seq, dtype=np.int32)

    def decode(
        self,
        tokens: np.ndarray | List[int],
        half_mode: Optional[bool] = None,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Decode token sequence back into welded (vertices (V,3), faces (F,4) -1 padded, face_parts (F,))."""
        toks = [int(t) for t in tokens]
        hm = (self.detect_sym_mode(toks) == "half") if half_mode is None else bool(half_mode)
        prefix_skip = {
            self.PAD_TOKEN,
            self.BOS_TOKEN,
            self.SYM_HALF,
            self.SYM_FULL,
            self.QUAD_AUTO,
            self.QUAD_LOW,
            self.QUAD_MID,
            self.QUAD_HIGH,
        }
        q_to_vid: Dict[Tuple[int, int, int], int] = {}
        verts_q: List[Tuple[int, int, int]] = []
        faces: List[List[int]] = []
        parts: List[int] = []

        def get_vid(bt: int, ot: int) -> int:
            q = self.tokens_to_q(bt, ot)
            vid = q_to_vid.get(q)
            if vid is None:
                vid = len(verts_q)
                q_to_vid[q] = vid
                verts_q.append(q)
            return vid

        def read_vertex(pos: int) -> Tuple[Optional[int], int]:
            if pos + 1 >= len(toks):
                return None, len(toks)
            bt, ot = toks[pos], toks[pos + 1]
            if not (self.block_start <= bt < self.block_end and self.offset_start <= ot < self.offset_end):
                return None, pos + 1
            return get_vid(bt, ot), pos + 2

        cur_part = 0
        active_edge: Optional[Tuple[int, int]] = None
        i = 0
        while i < len(toks):
            t = toks[i]
            if t in prefix_skip:
                i += 1
                continue
            if t == self.EOS_TOKEN:
                break
            if self.PART_START <= t < self.PART_START + self.NUM_PARTS:
                cur_part = t - self.PART_START
                active_edge = None
                i += 1
                continue
            if t == self.STRIP_START:
                v0, i = read_vertex(i + 1)
                v1, i = read_vertex(i)
                active_edge = (v0, v1) if (v0 is not None and v1 is not None) else None
                continue
            if t == self.TRI_STEP:
                vc, i = read_vertex(i + 1)
                if active_edge is not None and vc is not None:
                    a, b = active_edge
                    if len({a, b, vc}) == 3:
                        faces.append([a, b, vc, -1])
                        parts.append(cur_part)
                    active_edge = (a, vc)
                else:
                    active_edge = None
                continue
            if t == self.ISO_QUAD:
                active_edge = None
                vs: List[int] = []
                i += 1
                for _ in range(4):
                    vv, i = read_vertex(i)
                    if vv is None:
                        break
                    vs.append(vv)
                if len(vs) == 4 and len(set(vs)) >= 3:
                    if len(set(vs)) == 4:
                        faces.append(vs)
                    else:
                        u = []
                        for x in vs:
                            if x not in u:
                                u.append(x)
                        if len(u) == 3:
                            faces.append([u[0], u[1], u[2], -1])
                    parts.append(cur_part)
                continue
            if t == self.ISO_TRI:
                active_edge = None
                vs = []
                i += 1
                for _ in range(3):
                    vv, i = read_vertex(i)
                    if vv is None:
                        break
                    vs.append(vv)
                if len(vs) == 3 and len(set(vs)) == 3:
                    faces.append([vs[0], vs[1], vs[2], -1])
                    parts.append(cur_part)
                continue
            if self.block_start <= t < self.block_end:
                # Implicit quad-strip continuation: reads (v_c, v_d) and emits [a, b, v_c, v_d]
                vc, i = read_vertex(i)
                vd, i = read_vertex(i)
                if active_edge is not None and vc is not None and vd is not None:
                    a, b = active_edge
                    quad = [a, b, vc, vd]
                    if len(set(quad)) == 4:
                        faces.append(quad)
                        parts.append(cur_part)
                    elif len(set(quad)) == 3:
                        u = []
                        for x in quad:
                            if x not in u:
                                u.append(x)
                        if len(u) == 3:
                            faces.append([u[0], u[1], u[2], -1])
                            parts.append(cur_part)
                    active_edge = (vd, vc)
                else:
                    active_edge = None
                continue
            # Unexpected token: skip gracefully
            i += 1

        if not verts_q or not faces:
            return (
                np.zeros((0, 3), dtype=np.float32),
                np.zeros((0, 4), dtype=np.int32),
                np.zeros((0,), dtype=np.uint8),
            )
        verts_f = self.dequantize(np.asarray(verts_q, dtype=np.int32), half_mode=hm)
        return verts_f.astype(np.float32), np.asarray(faces, dtype=np.int32), np.asarray(parts, dtype=np.uint8)

    def init_fsm_state(self) -> FSMState:
        return FSMState()

    def advance_fsm(self, state: FSMState, tok: int) -> FSMState:
        """Advance grammar FSM state given one emitted token."""
        s = FSMState(
            phase=state.phase,
            rem_verts=state.rem_verts,
            in_strip=state.in_strip,
            has_any_face=state.has_any_face,
            faces_in_part=state.faces_in_part,
            last_part=state.last_part,
            next_phase_after_verts=state.next_phase_after_verts,
            emitted_verts_in_op=state.emitted_verts_in_op,
        )
        t = int(tok)
        if t in (
            self.BOS_TOKEN,
            self.PAD_TOKEN,
            self.SYM_HALF,
            self.SYM_FULL,
            self.QUAD_AUTO,
            self.QUAD_LOW,
            self.QUAD_MID,
            self.QUAD_HIGH,
        ):
            return s
        if t == self.EOS_TOKEN:
            s.phase = "DONE"
            return s
        if self.PART_START <= t < self.PART_START + self.NUM_PARTS:
            s.last_part = t - self.PART_START
            s.faces_in_part = 0
            s.in_strip = False
            s.phase = "EXPECT_FIRST_CMD"
            return s
        if t == self.STRIP_START:
            s.phase = "EXPECT_BLOCK"
            s.rem_verts = 2
            s.in_strip = True
            s.next_phase_after_verts = "EXPECT_STRIP_CMD"
            s.emitted_verts_in_op = 0
            return s
        if t == self.ISO_QUAD:
            s.phase = "EXPECT_BLOCK"
            s.rem_verts = 4
            s.in_strip = False
            s.next_phase_after_verts = "EXPECT_CMD"
            s.emitted_verts_in_op = 0
            return s
        if t == self.ISO_TRI:
            s.phase = "EXPECT_BLOCK"
            s.rem_verts = 3
            s.in_strip = False
            s.next_phase_after_verts = "EXPECT_CMD"
            s.emitted_verts_in_op = 0
            return s
        if t == self.TRI_STEP:
            s.phase = "EXPECT_BLOCK"
            s.rem_verts = 1
            s.in_strip = True
            s.next_phase_after_verts = "EXPECT_STRIP_CMD"
            s.emitted_verts_in_op = 0
            return s
        if self.block_start <= t < self.block_end:
            if s.phase == "EXPECT_STRIP_CMD":
                # Starting implicit quad step (needs 2 vertices -> current BLOCK is first half of v1)
                s.rem_verts = 2
                s.next_phase_after_verts = "EXPECT_STRIP_CMD"
                s.emitted_verts_in_op = 1
            s.phase = "EXPECT_OFFSET"
            return s
        if self.offset_start <= t < self.offset_end:
            s.rem_verts -= 1
            if s.rem_verts <= 0:
                if not (s.next_phase_after_verts == "EXPECT_STRIP_CMD" and s.emitted_verts_in_op == 0):
                    # Any completed ISO_QUAD, ISO_TRI, TRI_STEP, or quad-strip step creates a face
                    pass
                # Mark face emitted unless this was just STRIP_START's initial 2-vertex edge
                if s.emitted_verts_in_op > 0 or s.next_phase_after_verts == "EXPECT_CMD":
                    s.has_any_face = True
                    s.faces_in_part += 1
                s.phase = s.next_phase_after_verts
            else:
                s.phase = "EXPECT_BLOCK"
            return s
        return s

    def valid_token_mask(self, state: FSMState) -> np.ndarray:
        """Return boolean mask (vocab_size,) of grammatically valid next tokens."""
        m = np.zeros(self.vocab_size, dtype=bool)
        ph = state.phase
        if ph == "DONE":
            m[self.EOS_TOKEN] = True
            return m
        if ph == "EXPECT_PART_OR_EOS":
            m[self.PART_START : self.PART_START + self.NUM_PARTS] = True
            if state.has_any_face:
                m[self.EOS_TOKEN] = True
            return m
        if ph == "EXPECT_FIRST_CMD":
            m[self.STRIP_START] = True
            m[self.ISO_QUAD] = True
            m[self.ISO_TRI] = True
            return m
        if ph == "EXPECT_CMD":
            m[self.STRIP_START] = True
            m[self.ISO_QUAD] = True
            m[self.ISO_TRI] = True
            if state.faces_in_part > 0:
                m[self.PART_START : self.PART_START + self.NUM_PARTS] = True
            if state.has_any_face:
                m[self.EOS_TOKEN] = True
            return m
        if ph == "EXPECT_STRIP_CMD":
            m[self.block_start : self.block_end] = True
            m[self.TRI_STEP] = True
            m[self.STRIP_START] = True
            m[self.ISO_QUAD] = True
            m[self.ISO_TRI] = True
            if state.faces_in_part > 0:
                m[self.PART_START : self.PART_START + self.NUM_PARTS] = True
            if state.has_any_face:
                m[self.EOS_TOKEN] = True
            return m
        if ph == "EXPECT_BLOCK":
            m[self.block_start : self.block_end] = True
            return m
        if ph == "EXPECT_OFFSET":
            m[self.offset_start : self.offset_end] = True
            return m
        m[self.EOS_TOKEN] = True
        return m
