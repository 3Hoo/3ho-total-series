//! Exact port-count and 3D port-position locking for open boundary loops.

use glam::DVec3;
use hashbrown::{HashMap, HashSet};

use super::segments::Segments;
use crate::control::Stage;
use crate::error::Error;
use crate::symmetry::{self, Plane};
use crate::trace::TraceOutput;

/// Exact boundary port positions and edge count for one open border loop.
#[derive(Clone, Debug, Default, PartialEq)]
#[cfg_attr(feature = "serde", derive(serde::Serialize, serde::Deserialize))]
pub struct LockedLoop {
    /// Ordered 3D port coordinates.
    /// - `closed == true`: `ports.len() == N >= 2` (N edges wrapping `N - 1 -> 0`).
    /// - `closed == false`: `ports.len() == N + 1 >= 2` (N edges from `0` to `N`).
    pub ports: Vec<[f64; 3]>,
    pub closed: bool,
}

/// Local quad-size multiplier sphere (`scale` in `(0, 1]` refines high-detail regions such as ears).
#[derive(Clone, Debug, PartialEq)]
#[cfg_attr(feature = "serde", derive(serde::Serialize, serde::Deserialize))]
pub struct SizingSphere {
    pub center: [f64; 3],
    pub radius: f64,
    pub scale: f64,
}

#[derive(Clone, Debug)]
struct PreparedLoop {
    ports: Vec<DVec3>,
    closed: bool,
}

impl PreparedLoop {
    fn edge_count(&self) -> usize {
        if self.closed { self.ports.len() } else { self.ports.len().saturating_sub(1) }
    }
}

#[derive(Clone, Debug)]
struct BorderChain {
    /// `(segment_index, forward_in_canonical_order)` along the chain.
    pieces: Vec<(usize, bool)>,
    /// Ordered mesh vertex IDs of segment junctions (`len == pieces.len()` if closed, `pieces.len() + 1` if open).
    junctions: Vec<u32>,
    /// Dense mesh vertex sequence along the whole border chain.
    dense_vertices: Vec<u32>,
    closed: bool,
}

/// Applies `SizingSphere` multipliers to the per-face `local` sizing array.
pub fn apply_sizing_spheres(
    local: &mut [f64],
    positions: &[DVec3],
    triangles: &[[u32; 3]],
    planes: &[Plane],
    spheres: &[SizingSphere],
) -> usize {
    if spheres.is_empty() || local.len() != triangles.len() {
        return 0;
    }
    let mut touched = 0usize;
    for (f, tri) in triangles.iter().enumerate() {
        let [Some(&a), Some(&b), Some(&c)] = tri.map(|v| positions.get(v as usize)) else { continue };
        let centroid = (a + b + c) / 3.0;
        let mut mult = 1.0f64;
        for sp in spheres {
            if !(sp.radius.is_finite() && sp.radius > 0.0 && sp.scale.is_finite() && sp.scale > 0.0) {
                continue;
            }
            let sc = DVec3::from_array(sp.center);
            let mut d = (centroid - sc).length();
            for plane in planes {
                d = d.min((plane.reflect(centroid) - sc).length());
            }
            if d < sp.radius {
                let t = (d / sp.radius).clamp(0.0, 1.0);
                let smooth = t * t * (3.0 - 2.0 * t);
                let s = sp.scale + (1.0 - sp.scale) * smooth;
                mult = mult.min(s);
            }
        }
        if mult < 1.0 {
            if let Some(slot) = local.get_mut(f) {
                *slot = (*slot).min(mult);
                touched += 1;
            }
        }
    }
    touched
}

/// Matches `locked_loops` onto open border segment chains of `trace.mesh` and attaches
/// exact per-segment `locked_ports` slices.
pub fn attach_locked_loops(
    trace: &TraceOutput,
    segs: &mut Segments,
    mirror: &[Plane],
    loops: &[LockedLoop],
) -> Result<(), Error> {
    if loops.is_empty() {
        return Ok(());
    }
    let positions = &trace.mesh.positions;
    if positions.is_empty() {
        return Ok(());
    }
    let near = symmetry::on_plane_distance(positions);
    let prepared = prepare_loops_for_half(positions, mirror, near, loops)?;
    if prepared.is_empty() {
        return Ok(());
    }
    let chains = extract_border_chains(trace, segs, mirror, near);
    let diag = bbox_diagonal(positions).max(1e-6);

    let mut used_chains = vec![false; chains.len()];
    for pl in &prepared {
        let mut best: Option<(usize, f64)> = None;
        for (ci, ch) in chains.iter().enumerate() {
            if used_chains[ci] || ch.closed != pl.closed {
                continue;
            }
            let dist = chain_loop_distance(positions, ch, pl);
            if best.is_none_or(|(_, b)| dist < b) {
                best = Some((ci, dist));
            }
        }
        let Some((ci, dist)) = best else {
            return Err(Error::invalid_input(
                Stage::Quantize,
                format!(
                    "no matching {} open border found for locked loop of {} edges",
                    if pl.closed { "closed" } else { "open" },
                    pl.edge_count()
                ),
            ));
        };
        if dist > 0.20 * diag {
            return Err(Error::invalid_input(
                Stage::Quantize,
                format!("nearest open border is too far from locked loop ({dist:.4} > {:.4})", 0.20 * diag),
            ));
        }
        used_chains[ci] = true;
        assign_ports_to_chain(positions, segs, &chains[ci], pl)?;
    }
    segs.mark_twins();
    Ok(())
}

fn bbox_diagonal(positions: &[DVec3]) -> f64 {
    let mut lo = DVec3::splat(f64::INFINITY);
    let mut hi = DVec3::splat(f64::NEG_INFINITY);
    for &p in positions {
        lo = lo.min(p);
        hi = hi.max(p);
    }
    let d = (hi - lo).length();
    if d.is_finite() { d } else { 1.0 }
}

fn prepare_loops_for_half(
    positions: &[DVec3],
    mirror: &[Plane],
    near: f64,
    loops: &[LockedLoop],
) -> Result<Vec<PreparedLoop>, Error> {
    let mut current: Vec<PreparedLoop> = Vec::with_capacity(loops.len());
    for l in loops {
        let ports: Vec<DVec3> = l.ports.iter().map(|&p| DVec3::from_array(p)).collect();
        let min_len = 2usize;
        if ports.len() < min_len || ports.iter().any(|p| !p.is_finite()) {
            return Err(Error::invalid_input(
                Stage::Quantize,
                "locked loop must have at least 2 finite port coordinates",
            ));
        }
        current.push(PreparedLoop { ports, closed: l.closed });
    }
    let tol = near.max(1e-4);
    for &plane in mirror {
        // Determine which side of `plane` the half-mesh `positions` occupies.
        let sum_signed: f64 = positions
            .iter()
            .filter_map(|p| p.to_array().get(plane.axis).map(|&c| c - plane.offset))
            .sum();
        let sign = if sum_signed >= 0.0 { 1.0 } else { -1.0 };
        let signed = |p: DVec3| -> f64 {
            p.to_array().get(plane.axis).map_or(0.0, |&c| sign * (c - plane.offset))
        };

        let mut next = Vec::new();
        for pl in current {
            let s: Vec<f64> = pl.ports.iter().map(|&p| signed(p)).collect();
            let has_pos = s.iter().any(|&v| v > tol);
            let has_neg = s.iter().any(|&v| v < -tol);
            if !has_pos && has_neg {
                // Wholly on the discarded mirror side.
                continue;
            }
            if !has_neg {
                // Wholly on the kept side (possibly touching the plane without crossing).
                let mut ports = pl.ports;
                if !pl.closed {
                    if let Some(first) = ports.first_mut()
                        && signed(*first).abs() <= tol
                    {
                        *first = plane.project(*first);
                    }
                    if let Some(last) = ports.last_mut()
                        && signed(*last).abs() <= tol
                    {
                        *last = plane.project(*last);
                    }
                }
                next.push(PreparedLoop { ports, closed: pl.closed });
                continue;
            }
            // Crosses `plane`: clip to kept side `s >= -tol`.
            if pl.closed {
                let n = pl.ports.len();
                // Start right after a negative vertex so we capture one contiguous kept arc.
                let Some(neg_idx) = (0..n).find(|&i| s[i] < -tol) else { continue };
                let mut run: Vec<DVec3> = Vec::new();
                let mut started = false;
                for step in 1..=n {
                    let idx = (neg_idx + step) % n;
                    let prev = (idx + n - 1) % n;
                    if s[idx] >= -tol {
                        if !started {
                            started = true;
                            if s[idx] > tol && s[prev] < -tol {
                                let t = s[prev] / (s[prev] - s[idx]);
                                run.push(plane.project(pl.ports[prev].lerp(pl.ports[idx], t.clamp(0.0, 1.0))));
                            } else {
                                run.push(plane.project(pl.ports[idx]));
                            }
                            continue;
                        }
                        run.push(pl.ports[idx]);
                    } else if started {
                        if let Some(last) = run.last_mut() {
                            if signed(*last) > tol {
                                let t = s[prev] / (s[prev] - s[idx]);
                                let cross = plane.project(pl.ports[prev].lerp(pl.ports[idx], t.clamp(0.0, 1.0)));
                                run.push(cross);
                            } else {
                                *last = plane.project(*last);
                            }
                        }
                        break;
                    }
                }
                if run.len() >= 2 {
                    next.push(PreparedLoop { ports: run, closed: false });
                }
            } else {
                let mut run: Vec<DVec3> = pl.ports.iter().copied().filter(|&p| signed(p) >= -tol).collect();
                if let Some(first) = run.first_mut()
                    && signed(*first).abs() <= tol
                {
                    *first = plane.project(*first);
                }
                if let Some(last) = run.last_mut()
                    && signed(*last).abs() <= tol
                {
                    *last = plane.project(*last);
                }
                if run.len() >= 2 {
                    next.push(PreparedLoop { ports: run, closed: false });
                }
            }
        }
        current = next;
    }
    Ok(current)
}

fn extract_border_chains(
    trace: &TraceOutput,
    segs: &Segments,
    mirror: &[Plane],
    near: f64,
) -> Vec<BorderChain> {
    let positions = &trace.mesh.positions;
    let mut edge_uses: HashMap<(u32, u32), u32> = HashMap::with_capacity(trace.mesh.triangles.len() * 2);
    for t in &trace.mesh.triangles {
        for i in 0..3 {
            let (a, b) = (t[i], t[(i + 1) % 3]);
            *edge_uses.entry((a.min(b), a.max(b))).or_default() += 1;
        }
    }
    let plane_tol = near.max(1e-5);
    let on_mirror = |v: u32| -> bool {
        positions
            .get(v as usize)
            .is_some_and(|&p| mirror.iter().any(|pl| pl.distance(p) <= plane_tol))
    };

    let mut border_segs: Vec<usize> = Vec::new();
    for (s, seg) in segs.segments.iter().enumerate() {
        if seg.polyline || seg.uses.len() != 1 || seg.vertices.len() < 2 {
            continue;
        }
        let usable_owner = seg
            .uses
            .first()
            .and_then(|u| segs.sides.get(u.patch as usize))
            .is_some_and(Option::is_some);
        if !usable_owner {
            continue;
        }
        let all_border = seg
            .vertices
            .windows(2)
            .all(|w| edge_uses.get(&(w[0].min(w[1]), w[0].max(w[1]))).copied() == Some(1));
        if !all_border {
            continue;
        }
        let all_on_one_mirror = !mirror.is_empty()
            && mirror.iter().any(|pl| {
                seg.vertices.iter().all(|&v| {
                    positions.get(v as usize).is_some_and(|&p| pl.distance(p) <= plane_tol)
                })
            });
        if all_on_one_mirror {
            continue;
        }
        border_segs.push(s);
    }

    // Endpoint adjacency among border segments. Never weld across a mirror-plane vertex.
    let mut incident: HashMap<u32, Vec<(usize, bool)>> = HashMap::new();
    for &s in &border_segs {
        let verts = &segs.segments[s].vertices;
        let (v0, v1) = (verts[0], verts[verts.len() - 1]);
        incident.entry(v0).or_default().push((s, true)); // leaves v0 forward
        incident.entry(v1).or_default().push((s, false)); // leaves v1 reversed
    }

    let can_pass = |v: u32| -> bool {
        !on_mirror(v) && incident.get(&v).is_some_and(|list| list.len() == 2)
    };

    let mut visited: HashSet<usize> = HashSet::new();
    let mut chains = Vec::new();

    // 1. Open chains starting at terminal vertices (`!can_pass(v)`).
    for &s in &border_segs {
        if visited.contains(&s) {
            continue;
        }
        let verts = &segs.segments[s].vertices;
        let (v0, v1) = (verts[0], verts[verts.len() - 1]);
        let start = if !can_pass(v0) {
            Some((v0, s, true))
        } else if !can_pass(v1) {
            Some((v1, s, false))
        } else {
            None
        };
        let Some((start_v, first_s, first_fwd)) = start else { continue };
        chains.push(walk_chain(segs, start_v, first_s, first_fwd, &incident, &can_pass, &mut visited));
    }

    // 2. Remaining unvisited border segments form closed cycles.
    for &s in &border_segs {
        if visited.contains(&s) {
            continue;
        }
        let start_v = segs.segments[s].vertices[0];
        chains.push(walk_chain(segs, start_v, s, true, &incident, &can_pass, &mut visited));
    }

    chains
}

fn walk_chain(
    segs: &Segments,
    start_v: u32,
    first_s: usize,
    first_fwd: bool,
    incident: &HashMap<u32, Vec<(usize, bool)>>,
    can_pass: &impl Fn(u32) -> bool,
    visited: &mut HashSet<usize>,
) -> BorderChain {
    let mut pieces = Vec::new();
    let mut junctions = vec![start_v];
    let mut dense = vec![start_v];
    let mut cur_s = first_s;
    let mut cur_fwd = first_fwd;
    loop {
        visited.insert(cur_s);
        pieces.push((cur_s, cur_fwd));
        let verts = &segs.segments[cur_s].vertices;
        let next_v = if cur_fwd {
            dense.extend_from_slice(&verts[1..]);
            verts[verts.len() - 1]
        } else {
            for &v in verts[..verts.len() - 1].iter().rev() {
                dense.push(v);
            }
            verts[0]
        };
        if next_v == start_v && can_pass(start_v) {
            if dense.len() > 1 {
                dense.pop();
            }
            return BorderChain { pieces, junctions, dense_vertices: dense, closed: true };
        }
        junctions.push(next_v);
        if !can_pass(next_v) {
            return BorderChain { pieces, junctions, dense_vertices: dense, closed: false };
        }
        let next_step = incident
            .get(&next_v)
            .and_then(|list| list.iter().copied().find(|&(ns, _)| !visited.contains(&ns)));
        let Some((ns, nfwd)) = next_step else {
            return BorderChain { pieces, junctions, dense_vertices: dense, closed: false };
        };
        cur_s = ns;
        cur_fwd = nfwd;
    }
}

fn chain_loop_distance(positions: &[DVec3], ch: &BorderChain, pl: &PreparedLoop) -> f64 {
    let pos = |v: u32| positions.get(v as usize).copied().unwrap_or(DVec3::ZERO);
    let chain_pts: Vec<DVec3> = ch.dense_vertices.iter().map(|&v| pos(v)).collect();
    if chain_pts.is_empty() || pl.ports.is_empty() {
        return f64::INFINITY;
    }
    let avg_to = |src: &[DVec3], dst: &[DVec3]| -> f64 {
        let sum: f64 = src
            .iter()
            .map(|&p| {
                dst.iter()
                    .map(|&q| (p - q).length_squared())
                    .fold(f64::INFINITY, f64::min)
                    .sqrt()
            })
            .sum();
        sum / src.len() as f64
    };
    0.5 * (avg_to(&chain_pts, &pl.ports) + avg_to(&pl.ports, &chain_pts))
}

fn reversed_chain(ch: &BorderChain) -> BorderChain {
    if ch.closed {
        // Keep `junctions[0]` as the start vertex and walk the cycle backwards.
        let m = ch.pieces.len();
        let mut pieces = Vec::with_capacity(m);
        for i in (0..m).rev() {
            let (s, fwd) = ch.pieces[i];
            pieces.push((s, !fwd));
        }
        let mut junctions = Vec::with_capacity(m);
        if let Some(&first) = ch.junctions.first() {
            junctions.push(first);
            for &v in ch.junctions[1..].iter().rev() {
                junctions.push(v);
            }
        }
        let mut dense = Vec::with_capacity(ch.dense_vertices.len());
        if let Some(&first) = ch.dense_vertices.first() {
            dense.push(first);
            for &v in ch.dense_vertices[1..].iter().rev() {
                dense.push(v);
            }
        }
        BorderChain { pieces, junctions, dense_vertices: dense, closed: true }
    } else {
        let pieces = ch.pieces.iter().rev().map(|&(s, fwd)| (s, !fwd)).collect();
        let junctions = ch.junctions.iter().rev().copied().collect();
        let dense = ch.dense_vertices.iter().rev().copied().collect();
        BorderChain { pieces, junctions, dense_vertices: dense, closed: false }
    }
}

fn area_normal_closed(pts: &[DVec3]) -> DVec3 {
    if pts.len() < 3 {
        return DVec3::ZERO;
    }
    let center = pts.iter().copied().sum::<DVec3>() / pts.len() as f64;
    let mut area = DVec3::ZERO;
    for i in 0..pts.len() {
        let a = pts[i] - center;
        let b = pts[(i + 1) % pts.len()] - center;
        area += a.cross(b);
    }
    area
}

fn assign_ports_to_chain(
    positions: &[DVec3],
    segs: &mut Segments,
    raw_chain: &BorderChain,
    pl: &PreparedLoop,
) -> Result<(), Error> {
    let m = raw_chain.pieces.len();
    let n = pl.edge_count();
    if m == 0 || n < m {
        return Err(Error::invalid_input(
            Stage::Quantize,
            format!("locked loop has {n} port edges, fewer than the {m} layout border segments"),
        ));
    }
    let pos = |v: u32| positions.get(v as usize).copied().unwrap_or(DVec3::ZERO);

    let (chain, ports_open): (BorderChain, Vec<DVec3>) = if pl.closed {
        let chain_pts: Vec<DVec3> = raw_chain.dense_vertices.iter().map(|&v| pos(v)).collect();
        let w_ports = area_normal_closed(&pl.ports);
        let w_chain = area_normal_closed(&chain_pts);
        let oriented = if w_ports.dot(w_chain) < 0.0 { reversed_chain(raw_chain) } else { raw_chain.clone() };
        let u0 = pos(oriented.junctions[0]);
        let mut p0 = 0usize;
        let mut best_d2 = f64::INFINITY;
        for (i, &p) in pl.ports.iter().enumerate() {
            let d2 = (u0 - p).length_squared();
            if d2 < best_d2 {
                best_d2 = d2;
                p0 = i;
            }
        }
        let unwrapped: Vec<DVec3> = (0..=n).map(|t| pl.ports[(p0 + t) % n]).collect();
        (oriented, unwrapped)
    } else {
        let u_start = pos(raw_chain.junctions[0]);
        let u_end = pos(raw_chain.junctions[raw_chain.junctions.len() - 1]);
        let d_fwd = (u_start - pl.ports[0]).length() + (u_end - pl.ports[n]).length();
        let d_rev = (u_start - pl.ports[n]).length() + (u_end - pl.ports[0]).length();
        let oriented = if d_rev < d_fwd { reversed_chain(raw_chain) } else { raw_chain.clone() };
        (oriented, pl.ports.clone())
    };

    // Compute segment arc lengths along `chain` and project interior junctions onto `ports_open`.
    let mut seg_lengths = Vec::with_capacity(m);
    for &(s, _) in &chain.pieces {
        let len: f64 = segs.segments[s]
            .vertices
            .windows(2)
            .map(|w| (pos(w[1]) - pos(w[0])).length())
            .sum();
        seg_lengths.push(len.max(1e-9));
    }
    let total_len: f64 = seg_lengths.iter().sum::<f64>().max(1e-9);
    let mut cum_len = 0.0;
    let mut taus = vec![0.0; m + 1];
    taus[m] = n as f64;
    for j in 1..m {
        cum_len += seg_lengths[j - 1];
        let arc_tau = (cum_len / total_len) * n as f64;
        let q = pos(chain.junctions[j]);
        let proj_tau = project_tau_near(&ports_open, q, arc_tau);
        taus[j] = (0.75 * proj_tau + 0.25 * arc_tau).clamp(taus[j - 1], n as f64);
    }

    let ks = solve_monotonic_partition(&taus, n)?;
    for r in 0..m {
        let (s, fwd) = chain.pieces[r];
        let (k0, k1) = (ks[r], ks[r + 1]);
        let mut slice: Vec<DVec3> = ports_open[k0..=k1].to_vec();
        if !fwd {
            slice.reverse();
        }
        segs.segments[s].locked_ports = Some(slice);
    }
    Ok(())
}

/// Projects point `q` onto polyline `ports` (`len == N + 1`) returning continuous index in `[0, N]`,
/// gently regularized toward `hint_tau` so folded arcs pick the forward branch.
fn project_tau_near(ports: &[DVec3], q: DVec3, hint_tau: f64) -> f64 {
    let n = ports.len().saturating_sub(1);
    if n == 0 {
        return 0.0;
    }
    let scale = (ports[0] - ports[n / 2]).length().max((ports[0] - ports[n]).length()).max(1e-3);
    let mut best = (f64::INFINITY, hint_tau);
    for i in 0..n {
        let (a, b) = (ports[i], ports[i + 1]);
        let ab = b - a;
        let t = if ab.length_squared() > 0.0 {
            ((q - a).dot(ab) / ab.length_squared()).clamp(0.0, 1.0)
        } else {
            0.0
        };
        let p = a.lerp(b, t);
        let tau = i as f64 + t;
        let dist2 = (q - p).length_squared() / (scale * scale);
        let drift2 = 0.015 * ((tau - hint_tau) / n as f64).powi(2);
        let score = dist2 + drift2;
        if score < best.0 {
            best = (score, tau);
        }
    }
    best.1
}

/// Finds `0 = k_0 < k_1 < ... < k_m = n` minimizing `Σ_{j=1..m-1} (k_j - taus[j])^2`.
fn solve_monotonic_partition(taus: &[f64], n: usize) -> Result<Vec<usize>, Error> {
    let m = taus.len().saturating_sub(1);
    if m == 0 || n < m {
        return Err(Error::invalid_input(Stage::Quantize, "invalid monotonic port partition dimensions"));
    }
    if m == 1 {
        return Ok(vec![0, n]);
    }
    let width = n + 1;
    let mut dp = vec![f64::INFINITY; (m + 1) * width];
    let mut parent = vec![0usize; (m + 1) * width];
    dp[0] = 0.0;
    for j in 1..m {
        let k_min = j;
        let k_max = n - (m - j);
        for k in k_min..=k_max {
            let cost = (k as f64 - taus[j]).powi(2);
            let prev_min = j - 1;
            let prev_max = k - 1;
            let mut best_prev = (f64::INFINITY, prev_min);
            for pk in prev_min..=prev_max {
                let cand = dp[(j - 1) * width + pk] + cost;
                if cand < best_prev.0 {
                    best_prev = (cand, pk);
                }
            }
            dp[j * width + k] = best_prev.0;
            parent[j * width + k] = best_prev.1;
        }
    }
    // Last step `j = m`, fixed at `k = n`.
    let mut best_last = (f64::INFINITY, m - 1);
    for pk in (m - 1)..=(n - 1) {
        let cand = dp[(m - 1) * width + pk];
        if cand < best_last.0 {
            best_last = (cand, pk);
        }
    }
    if !best_last.0.is_finite() {
        return Err(Error::invalid_input(Stage::Quantize, "failed to partition locked port loop"));
    }
    let mut ks = vec![0usize; m + 1];
    ks[m] = n;
    let mut cur = best_last.1;
    for j in (1..m).rev() {
        ks[j] = cur;
        cur = parent[j * width + cur];
    }
    ks[0] = 0;
    Ok(ks)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn monotonic_partition_preserves_exact_sum() {
        let taus = [0.0, 4.8, 10.2, 15.1, 20.0];
        let ks = solve_monotonic_partition(&taus, 20);
        assert_eq!(ks.ok(), Some(vec![0, 5, 10, 15, 20]));
    }
}
