"""Half-Edge Active-Front + Relative Vertex Index Pointer Tokenizer for TotalHead-AR."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Set, Tuple, Union

import numpy as np

from .tokenizer import QuadStripTokenizer


@dataclass
class PointerFSMState:
    """Exact grammar & half-edge active-front state for autoregressive pointer decoding."""

    phase: str = "EXPECT_PART_OR_EOS"
    # Phases:
    #   EXPECT_PART_OR_EOS  : initial mesh start (expects PART_0..4 or EOS if non-empty)
    #   EXPECT_FRONTIER_CMD : frontier has open half-edge (ATTACH_QUAD / ATTACH_TRI / EDGE_SKIP)
    #   EXPECT_EMPTY_CMD    : frontier empty (SEED_QUAD / SEED_TRI / PART_0..4 / EOS)
    #   EXPECT_VERT         : waiting for BLOCK or PTR (rem_verts > 0)
    #   EXPECT_OFFSET       : waiting for OFFSET after BLOCK
    #   DONE                : EOS emitted
    rem_verts: int = 0
    last_part: int = -1
    faces_in_part: int = 0
    has_any_face: bool = False
    num_verts: int = 0
    used_parts: Set[int] = field(default_factory=set)
    frontier: Deque[Tuple[int, int]] = field(default_factory=deque)
    covered_he: Set[Tuple[int, int]] = field(default_factory=set)
    pending_verts: List[int] = field(default_factory=list)
    active_edge: Optional[Tuple[int, int]] = None


def _pop_next_open_edge(
    frontier: Deque[Tuple[int, int]],
    covered_he: Set[Tuple[int, int]],
) -> Optional[Tuple[int, int]]:
    """Discard frontier edges whose twin is already covered, returning next open (u, w) without popping it."""
    while frontier:
        u, w = frontier[0]
        if (w, u) in covered_he:
            frontier.popleft()
        else:
            return (u, w)
    return None


def _register_face_edges(
    poly: List[int],
    frontier: Deque[Tuple[int, int]],
    covered_he: Set[Tuple[int, int]],
) -> None:
    """Register cyclic directed edges of a completed face into covered_he and open frontier."""
    k = len(poly)
    for idx in range(k):
        a = poly[idx]
        b = poly[(idx + 1) % k]
        covered_he.add((a, b))
        if (b, a) not in covered_he:
            frontier.append((a, b))


class PointerQuadTokenizer:
    """Lossless compressive quad+tri tokenizer using half-edge frontier + relative vertex pointers."""

    PAD_TOKEN = 0
    BOS_TOKEN = 1
    EOS_TOKEN = 2
    PART_START = 3
    NUM_PARTS = 5  # 0=skin, 1=eye_left, 2=eye_right, 3=brow_lash, 4=oral
    SEED_QUAD = 8
    SEED_TRI = 9
    ATTACH_QUAD = 10
    ATTACH_TRI = 11
    SYM_HALF = 12
    SYM_FULL = 13
    QUAD_AUTO = 14
    QUAD_LOW = 15
    QUAD_MID = 16
    QUAD_HIGH = 17
    EDGE_SKIP = 18
    PTR_START = 19

    def __init__(
        self,
        resolution: int = 128,
        block_size: int = 8,
        offset_size: int = 16,
        max_ptr: int = 256,
        half_mode: bool = True,
    ) -> None:
        if block_size * offset_size != resolution:
            raise ValueError(f"block_size ({block_size}) * offset_size ({offset_size}) must equal resolution ({resolution})")
        self.resolution = int(resolution)
        self.block_size = int(block_size)
        self.offset_size = int(offset_size)
        self.max_ptr = int(max_ptr)
        self.half_mode = bool(half_mode)

        self.ptr_start = self.PTR_START
        self.ptr_end = self.PTR_START + self.max_ptr
        self.num_blocks = self.block_size ** 3
        self.num_offsets = self.offset_size ** 3
        self.block_start = self.ptr_end
        self.block_end = self.block_start + self.num_blocks
        self.offset_start = self.block_end
        self.offset_end = self.offset_start + self.num_offsets
        self.vocab_size = self.offset_end

    def meta_dict(self) -> Dict:
        return {
            "type": "pointer",
            "resolution": self.resolution,
            "block_size": self.block_size,
            "offset_size": self.offset_size,
            "max_ptr": self.max_ptr,
            "half_mode": self.half_mode,
            "vocab_size": self.vocab_size,
        }

    @classmethod
    def quad_count_to_bucket(cls, n_quads: Optional[int]) -> str:
        return QuadStripTokenizer.quad_count_to_bucket(n_quads)

    @classmethod
    def sym_to_token(cls, sym_mode: str) -> int:
        return QuadStripTokenizer.sym_to_token(sym_mode)

    @classmethod
    def bucket_to_token(cls, quad_bucket: str) -> int:
        return QuadStripTokenizer.bucket_to_token(quad_bucket)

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

    @staticmethod
    def _rotate_poly_to_edge(poly: Tuple[int, ...], a: int, b: int) -> Optional[List[int]]:
        """Return cyclic rotation of poly starting with [a, b, ...] if directed edge (a, b) exists."""
        k = len(poly)
        for i in range(k):
            if poly[i] == a and poly[(i + 1) % k] == b:
                return [poly[(i + j) % k] for j in range(k)]
        return None

    def encode_with_stats(
        self,
        verts: np.ndarray,
        faces: np.ndarray,
        face_parts: np.ndarray,
        sym_mode: Optional[str] = None,
        quad_bucket: str = "auto",
    ) -> Tuple[np.ndarray, Dict[str, int]]:
        """Encode canonical mesh via half-edge frontier + relative pointers, returning tokens and compression stats."""
        mode = ("half" if self.half_mode else "full") if sym_mode is None else str(sym_mode).lower().strip()
        q_raw = self.quantize(verts, half_mode=(mode == "half"))

        unique_coords = sorted({(int(c[0]), int(c[1]), int(c[2])) for c in q_raw}, key=lambda c: (c[2], c[1], c[0]))
        coord_to_vid: Dict[Tuple[int, int, int], int] = {c: i for i, c in enumerate(unique_coords)}
        old_to_new = np.array([coord_to_vid[(int(c[0]), int(c[1]), int(c[2]))] for c in q_raw], dtype=np.int32)
        v_tokens: List[Tuple[int, int]] = [self.q_to_tokens(c) for c in unique_coords]
        v_coords = unique_coords

        faces_by_part: Dict[int, List[Tuple[int, ...]]] = defaultdict(list)
        for f, fp in zip(faces, face_parts):
            pid = int(fp)
            if pid < 0 or pid >= self.NUM_PARTS:
                pid = 0
            mapped = [int(old_to_new[int(vi)]) for vi in f if int(vi) >= 0]
            clean: List[int] = []
            seen_v: Set[int] = set()
            for vi in mapped:
                if vi not in seen_v:
                    seen_v.add(vi)
                    clean.append(vi)
            if len(clean) < 3:
                continue
            faces_by_part[pid].append(tuple(clean[:4] if len(clean) >= 4 else clean))

        seq: List[int] = self.build_prompt_tokens(sym_mode=mode, quad_bucket=quad_bucket)
        stats = {"ptr_hits": 0, "new_verts": 0, "attach_faces": 0, "seed_faces": 0, "skips": 0}

        for pid in range(self.NUM_PARTS):
            part_faces = faces_by_part.get(pid, [])
            if not part_faces:
                continue
            seq.append(self.PART_START + pid)

            # Map directed half-edge & undirected edge -> unvisited face indices
            dir_he_to_f: Dict[Tuple[int, int], List[int]] = defaultdict(list)
            undir_to_f: Dict[Tuple[int, int], List[int]] = defaultdict(list)
            face_keys: List[Tuple[int, int, int]] = []
            for fi, poly in enumerate(part_faces):
                k = len(poly)
                for i in range(k):
                    a, b = poly[i], poly[(i + 1) % k]
                    dir_he_to_f[(a, b)].append(fi)
                    ek = (a, b) if a < b else (b, a)
                    undir_to_f[ek].append(fi)
                min_c = min((v_coords[vi][2], v_coords[vi][1], v_coords[vi][0]) for vi in poly)
                face_keys.append(min_c)

            # Reset per-part local vertex/frontier state (matches decoder identically)
            k_loc = 0
            emitted_vid: Dict[int, int] = {}
            frontier_loc: Deque[Tuple[int, int]] = deque()
            loc_to_orig: Dict[int, int] = {}
            covered_he: Set[Tuple[int, int]] = set()
            visited = [False] * len(part_faces)
            seed_order = sorted(range(len(part_faces)), key=lambda fi: face_keys[fi])
            seed_cursor = 0

            def _peek_loc(orig_v: int, extra_offset: int = 0) -> Tuple[int, bool]:
                if orig_v in emitted_vid:
                    prev_loc = emitted_vid[orig_v]
                    if 0 <= (k_loc - 1 - prev_loc) < self.max_ptr:
                        return prev_loc, True
                return k_loc + extra_offset, False

            def _emit_vert(orig_v: int) -> int:
                nonlocal k_loc
                if orig_v in emitted_vid:
                    prev_loc = emitted_vid[orig_v]
                    delta = k_loc - 1 - prev_loc
                    if 0 <= delta < self.max_ptr:
                        seq.append(self.ptr_start + delta)
                        stats["ptr_hits"] += 1
                        return prev_loc
                bt, ot = v_tokens[orig_v]
                seq.extend((bt, ot))
                loc_v = k_loc
                emitted_vid[orig_v] = loc_v
                loc_to_orig[loc_v] = orig_v
                k_loc += 1
                stats["new_verts"] += 1
                return loc_v

            while True:
                # Find next unvisited seed face
                while seed_cursor < len(seed_order) and visited[seed_order[seed_cursor]]:
                    seed_cursor += 1
                if seed_cursor >= len(seed_order):
                    break

                f0 = seed_order[seed_cursor]
                poly0 = list(part_faces[f0])
                k0 = len(poly0)
                # Verify non-collision with covered_he before seeding; if colliding try reversing or skipping
                seed_locs: List[int] = []
                sim_new = 0
                for ov in poly0:
                    lv, is_ptr = _peek_loc(ov, sim_new)
                    seed_locs.append(lv)
                    if not is_ptr:
                        sim_new += 1
                if any((seed_locs[i], seed_locs[(i + 1) % k0]) in covered_he for i in range(k0)):
                    poly0 = list(reversed(poly0))

                visited[f0] = True
                seq.append(self.SEED_QUAD if k0 == 4 else self.SEED_TRI)
                stats["seed_faces"] += 1
                actual_locs0 = [_emit_vert(ov) for ov in poly0]
                _register_face_edges(actual_locs0, frontier_loc, covered_he)

                while True:
                    edge_loc = _pop_next_open_edge(frontier_loc, covered_he)
                    if edge_loc is None:
                        break
                    frontier_loc.popleft()
                    u_loc, w_loc = edge_loc
                    u_orig, w_orig = loc_to_orig[u_loc], loc_to_orig[w_loc]

                    # Prefer matching directed twin (w_orig -> u_orig), fallback to reversed winding
                    cand_fis = [fi for fi in dir_he_to_f.get((w_orig, u_orig), ()) if not visited[fi]]
                    use_rev = False
                    if not cand_fis:
                        ek = (u_orig, w_orig) if u_orig < w_orig else (w_orig, u_orig)
                        cand_fis = [fi for fi in undir_to_f.get(ek, ()) if not visited[fi]]
                        use_rev = True

                    picked_fi: Optional[int] = None
                    picked_tail: List[int] = []
                    for fi in cand_fis:
                        base_poly = part_faces[fi]
                        rot = self._rotate_poly_to_edge(base_poly, w_orig, u_orig)
                        if rot is None and use_rev:
                            rot = self._rotate_poly_to_edge(tuple(reversed(base_poly)), w_orig, u_orig)
                        if rot is None:
                            continue
                        tail_orig = rot[2:]
                        # Simulate local IDs sequentially without mutating state
                        temp_emitted = dict(emitted_vid)
                        temp_k = k_loc
                        tail_locs: List[int] = []
                        for ov in tail_orig:
                            if ov in temp_emitted and 0 <= (temp_k - 1 - temp_emitted[ov]) < self.max_ptr:
                                tail_locs.append(temp_emitted[ov])
                            else:
                                tail_locs.append(temp_k)
                                temp_emitted[ov] = temp_k
                                temp_k += 1
                        poly_locs = [w_loc, u_loc] + tail_locs
                        if len(set(poly_locs)) != len(poly_locs):
                            continue
                        if any((poly_locs[i], poly_locs[(i + 1) % len(poly_locs)]) in covered_he for i in range(len(poly_locs))):
                            continue
                        picked_fi = fi
                        picked_tail = tail_orig
                        break

                    if picked_fi is not None:
                        visited[picked_fi] = True
                        seq.append(self.ATTACH_QUAD if len(picked_tail) == 2 else self.ATTACH_TRI)
                        stats["attach_faces"] += 1
                        tail_actual = [_emit_vert(ov) for ov in picked_tail]
                        _register_face_edges([w_loc, u_loc] + tail_actual, frontier_loc, covered_he)
                    else:
                        seq.append(self.EDGE_SKIP)
                        stats["skips"] += 1

        seq.append(self.EOS_TOKEN)
        return np.asarray(seq, dtype=np.int32), stats

    def encode(
        self,
        verts: np.ndarray,
        faces: np.ndarray,
        face_parts: np.ndarray,
        sym_mode: Optional[str] = None,
        quad_bucket: str = "auto",
    ) -> np.ndarray:
        seq, _ = self.encode_with_stats(verts, faces, face_parts, sym_mode=sym_mode, quad_bucket=quad_bucket)
        return seq

    def decode(self, tokens: np.ndarray | List[int]) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Decode pointer-frontier token sequence back to (verts float32, padded quad faces int32, parts uint8)."""
        toks = [int(t) for t in tokens]
        hm = self.detect_sym_mode(toks) == "half"

        verts_q: List[Tuple[int, int, int]] = []
        faces: List[List[int]] = []
        parts: List[int] = []
        cur_part = 0
        part_vert_offset = 0
        part_num_verts = 0
        frontier: Deque[Tuple[int, int]] = deque()
        covered_he: Set[Tuple[int, int]] = set()

        def _read_verts(idx: int, count: int) -> Tuple[Optional[List[int]], int]:
            nonlocal part_num_verts
            out_locs: List[int] = []
            j = idx
            while len(out_locs) < count and j < len(toks):
                tj = toks[j]
                if self.ptr_start <= tj < self.ptr_end:
                    delta = tj - self.ptr_start
                    loc = part_num_verts - 1 - delta
                    if loc < 0:
                        return None, j + 1
                    out_locs.append(loc)
                    j += 1
                elif self.block_start <= tj < self.block_end and j + 1 < len(toks) and self.offset_start <= toks[j + 1] < self.offset_end:
                    verts_q.append(self.tokens_to_q(tj, toks[j + 1]))
                    out_locs.append(part_num_verts)
                    part_num_verts += 1
                    j += 2
                else:
                    return None, j + 1
            if len(out_locs) < count:
                return None, j
            return out_locs, j

        i = 0
        while i < len(toks):
            t = toks[i]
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
                i += 1
                continue
            if t == self.EOS_TOKEN:
                break
            if self.PART_START <= t < self.PART_START + self.NUM_PARTS:
                cur_part = t - self.PART_START
                part_vert_offset = len(verts_q)
                part_num_verts = 0
                frontier.clear()
                covered_he.clear()
                i += 1
                continue
            if t == self.EDGE_SKIP:
                if _pop_next_open_edge(frontier, covered_he) is not None:
                    frontier.popleft()
                i += 1
                continue
            if t in (self.SEED_QUAD, self.SEED_TRI):
                n_need = 4 if t == self.SEED_QUAD else 3
                locs, i = _read_verts(i + 1, n_need)
                if locs is not None and len(set(locs)) == n_need:
                    _register_face_edges(locs, frontier, covered_he)
                    g = [part_vert_offset + v for v in locs]
                    faces.append(g if n_need == 4 else [g[0], g[1], g[2], -1])
                    parts.append(cur_part)
                continue
            if t in (self.ATTACH_QUAD, self.ATTACH_TRI):
                n_need = 2 if t == self.ATTACH_QUAD else 1
                edge_loc = _pop_next_open_edge(frontier, covered_he)
                if edge_loc is None:
                    i += 1
                    continue
                frontier.popleft()
                u_loc, w_loc = edge_loc
                locs, i = _read_verts(i + 1, n_need)
                if locs is not None:
                    poly = [w_loc, u_loc] + locs
                    if len(set(poly)) == len(poly):
                        _register_face_edges(poly, frontier, covered_he)
                        g = [part_vert_offset + v for v in poly]
                        faces.append(g if len(g) == 4 else [g[0], g[1], g[2], -1])
                        parts.append(cur_part)
                continue
            i += 1

        if not verts_q or not faces:
            return (
                np.zeros((0, 3), dtype=np.float32),
                np.zeros((0, 4), dtype=np.int32),
                np.zeros((0,), dtype=np.uint8),
            )
        verts_f = self.dequantize(np.asarray(verts_q, dtype=np.int32), half_mode=hm)
        return verts_f.astype(np.float32), np.asarray(faces, dtype=np.int32), np.asarray(parts, dtype=np.uint8)

    def init_fsm_state(self) -> PointerFSMState:
        return PointerFSMState()

    def _finish_pending_face(self, s: PointerFSMState) -> None:
        _register_face_edges(s.pending_verts, s.frontier, s.covered_he)
        s.pending_verts = []
        s.active_edge = None
        s.has_any_face = True
        s.faces_in_part += 1
        s.phase = "EXPECT_FRONTIER_CMD" if _pop_next_open_edge(s.frontier, s.covered_he) is not None else "EXPECT_EMPTY_CMD"

    def advance_fsm(self, state: PointerFSMState, tok: int) -> PointerFSMState:
        s = PointerFSMState(
            phase=state.phase,
            rem_verts=state.rem_verts,
            last_part=state.last_part,
            faces_in_part=state.faces_in_part,
            has_any_face=state.has_any_face,
            num_verts=state.num_verts,
            used_parts=set(state.used_parts),
            frontier=deque(state.frontier),
            covered_he=set(state.covered_he),
            pending_verts=list(state.pending_verts),
            active_edge=state.active_edge,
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
            pid = t - self.PART_START
            s.last_part = pid
            s.used_parts.add(pid)
            s.faces_in_part = 0
            s.num_verts = 0
            s.frontier.clear()
            s.covered_he.clear()
            s.pending_verts = []
            s.active_edge = None
            s.phase = "EXPECT_EMPTY_CMD"
            return s
        if t == self.EDGE_SKIP:
            if _pop_next_open_edge(s.frontier, s.covered_he) is not None:
                s.frontier.popleft()
            s.phase = "EXPECT_FRONTIER_CMD" if _pop_next_open_edge(s.frontier, s.covered_he) is not None else "EXPECT_EMPTY_CMD"
            return s
        if t in (self.SEED_QUAD, self.SEED_TRI):
            s.pending_verts = []
            s.active_edge = None
            s.rem_verts = 4 if t == self.SEED_QUAD else 3
            s.phase = "EXPECT_VERT"
            return s
        if t in (self.ATTACH_QUAD, self.ATTACH_TRI):
            e = _pop_next_open_edge(s.frontier, s.covered_he)
            if e is not None:
                s.frontier.popleft()
                u_loc, w_loc = e
                s.active_edge = e
                s.pending_verts = [w_loc, u_loc]
            else:
                s.active_edge = None
                s.pending_verts = []
            s.rem_verts = 2 if t == self.ATTACH_QUAD else 1
            s.phase = "EXPECT_VERT"
            return s
        if self.ptr_start <= t < self.ptr_end:
            delta = t - self.ptr_start
            loc = max(0, s.num_verts - 1 - delta)
            s.pending_verts.append(loc)
            s.rem_verts -= 1
            if s.rem_verts <= 0:
                self._finish_pending_face(s)
            else:
                s.phase = "EXPECT_VERT"
            return s
        if self.block_start <= t < self.block_end:
            s.phase = "EXPECT_OFFSET"
            return s
        if self.offset_start <= t < self.offset_end:
            s.pending_verts.append(s.num_verts)
            s.num_verts += 1
            s.rem_verts -= 1
            if s.rem_verts <= 0:
                self._finish_pending_face(s)
            else:
                s.phase = "EXPECT_VERT"
            return s
        return s

    def valid_token_mask(self, state: PointerFSMState) -> np.ndarray:
        """Return boolean mask (vocab_size,) strictly forbidding invalid grammar transitions and degenerate pointers."""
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
        if ph == "EXPECT_FRONTIER_CMD":
            m[self.ATTACH_QUAD] = True
            m[self.ATTACH_TRI] = True
            m[self.EDGE_SKIP] = True
            return m
        if ph == "EXPECT_EMPTY_CMD":
            m[self.SEED_QUAD] = True
            m[self.SEED_TRI] = True
            if state.faces_in_part > 0:
                for p in range(self.NUM_PARTS):
                    if p not in state.used_parts:
                        m[self.PART_START + p] = True
            if state.has_any_face:
                m[self.EOS_TOKEN] = True
            return m
        if ph == "EXPECT_VERT":
            m[self.block_start : self.block_end] = True
            max_avail = min(state.num_verts, self.max_ptr)
            banned = set(state.pending_verts)
            for delta in range(max_avail):
                vid = state.num_verts - 1 - delta
                if vid not in banned:
                    m[self.ptr_start + delta] = True
            return m
        if ph == "EXPECT_OFFSET":
            m[self.offset_start : self.offset_end] = True
            return m
        m[self.EOS_TOKEN] = True
        return m


def tokenizer_from_meta(tok_meta: Dict) -> Union[QuadStripTokenizer, PointerQuadTokenizer]:
    """Instantiate QuadStripTokenizer or PointerQuadTokenizer from manifest/checkpoint metadata."""
    if str(tok_meta.get("type", "quad_strip")) == "pointer":
        return PointerQuadTokenizer(
            resolution=int(tok_meta["resolution"]),
            block_size=int(tok_meta["block_size"]),
            offset_size=int(tok_meta["offset_size"]),
            max_ptr=int(tok_meta.get("max_ptr", 256)),
            half_mode=bool(tok_meta.get("half_mode", True)),
        )
    return QuadStripTokenizer(
        resolution=int(tok_meta["resolution"]),
        block_size=int(tok_meta["block_size"]),
        offset_size=int(tok_meta["offset_size"]),
        half_mode=bool(tok_meta.get("half_mode", True)),
    )
