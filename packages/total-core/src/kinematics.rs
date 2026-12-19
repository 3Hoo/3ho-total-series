use glam::{DQuat, DVec3};
use pyo3::{prelude::*, types::PyBytes};

use super::invalid;

const MIN_POLE_SINE: f64 = 1e-4;
const MIN_POLE_DISTANCE_M: f64 = 1e-6;

#[derive(Clone, Copy)]
pub(super) struct Pose {
    pub(super) t: DVec3,
    pub(super) q: DQuat,
}

impl Pose {
    pub(super) fn compose(self, local: Self) -> Self {
        Self {
            t: self.t + self.q * local.t,
            q: (self.q * local.q).normalize(),
        }
    }

    pub(super) fn array(self) -> [f64; 7] {
        let (t, q) = (self.t, self.q);
        [t.x, t.y, t.z, q.x, q.y, q.z, q.w]
    }

    fn unpack(bytes: &[u8]) -> PyResult<Self> {
        let v: [f64; 7] = bytemuck::pod_read_unaligned(bytes);
        let t = DVec3::from_slice(&v);
        let q = DQuat::from_slice(&v[3..]);
        if !t.is_finite() || !q.is_finite() || (q.length() - 1.).abs() > 1e-6 {
            return Err(invalid("expected finite translation and unit rotation"));
        }
        Ok(Self {
            t,
            q: q.normalize(),
        })
    }
}

struct Tree {
    order: Vec<usize>,
    parent: Vec<i32>,
}

impl Tree {
    fn new(parent: Vec<i32>, chains: &[[usize; 3]]) -> PyResult<Self> {
        let n = parent.len();
        let mut children = vec![Vec::new(); n];
        let mut order = Vec::with_capacity(n);
        for (i, &p) in parent.iter().enumerate() {
            if p == -1 {
                order.push(i);
            } else if let Some(list) = children.get_mut(p as usize) {
                list.push(i);
            } else {
                return Err(invalid("parent outside skeleton"));
            }
        }
        if order.len() != 1 {
            return Err(invalid("expected one root"));
        }
        let mut owner = vec![None; n];
        for (index, &[start, mid, end]) in chains.iter().enumerate() {
            if start >= n
                || mid >= n
                || end >= n
                || parent[start] < 0
                || parent[mid] != start as i32
                || parent[end] != mid as i32
            {
                return Err(invalid("expected a direct non-root three-joint limb"));
            }
            for joint in [start, mid, end] {
                if owner[joint].replace(index).is_some() {
                    return Err(invalid("overlapping IK chains"));
                }
            }
        }
        for i in 0..n {
            let joint = *order.get(i).ok_or_else(|| invalid("cyclic skeleton"))?;
            for &child in &children[joint] {
                if let Some(id) = owner[joint] {
                    if owner[child].is_some_and(|other| id != other) {
                        return Err(invalid("nested IK chains"));
                    }
                    owner[child] = Some(id);
                }
                order.push(child);
            }
        }
        Ok(Self { order, parent })
    }

    fn forward(&self, local: &[Pose], world: &mut [Pose]) -> PyResult<()> {
        for &i in &self.order {
            let parent = self.parent[i];
            world[i] = if parent < 0 {
                local[i]
            } else {
                world[parent as usize].compose(local[i])
            };
            if !world[i].t.is_finite() {
                return Err(invalid("world position overflow"));
            }
        }
        Ok(())
    }

    fn solve(
        &self,
        local: &mut [Pose],
        world: &[Pose],
        [start, mid, end]: [usize; 3],
        goal: [f64; 6],
    ) -> PyResult<()> {
        let target = DVec3::from_slice(&goal);
        let pole = DVec3::from_slice(&goal[3..]);
        let origin = world[start].t;
        let upper = world[mid].t - origin;
        let lower = world[end].t - world[mid].t;
        let reach = target - origin;
        let (a, b, d) = (upper.length(), lower.length(), reach.length());
        if !pole.is_finite() || [a, b, d].iter().any(|v| !v.is_finite() || *v < 1e-9) {
            return Err(invalid("degenerate IK length or direction"));
        }
        let (near, far) = ((a - b).abs(), a + b);
        if d > far + 1e-9 || d < near - 1e-9 {
            return Err(invalid("unreachable IK target"));
        }
        let direction = reach / d;
        let distance = d.clamp(near, far);
        let along = ((a - b) * far / distance + distance) * 0.5;
        let height = ((far - distance) * (far + distance) * (distance - near) * (distance + near))
            .sqrt()
            / (2. * distance);
        let mut bend = direction * along;
        if height > 1e-9 {
            let hint = pole - origin;
            let side = hint - direction * direction.dot(hint);
            if side.length() <= (MIN_POLE_SINE * hint.length()).max(MIN_POLE_DISTANCE_M) {
                return Err(invalid("IK pole is too close to the target axis"));
            }
            bend += side.normalize() * height;
        }
        let first = DQuat::from_rotation_arc(upper.normalize(), bend.normalize()) * world[start].q;
        let second =
            DQuat::from_rotation_arc(lower.normalize(), (reach - bend).normalize()) * world[mid].q;
        let parent = world[self.parent[start] as usize].q;
        for (joint, q) in [
            (start, parent.conjugate() * first),
            (mid, first.conjugate() * second),
            (end, second.conjugate() * world[end].q),
        ] {
            if !q.is_finite() {
                return Err(invalid("invalid solved rotation"));
            }
            let q = q.normalize();
            local[joint].q = if q.dot(local[joint].q) < 0. { -q } else { q };
        }
        Ok(())
    }
}

#[pyfunction]
pub(super) fn evaluate<'py>(
    py: Python<'py>,
    parents: Vec<i32>,
    poses: &[u8],
    chains: Vec<[usize; 3]>,
    goals: &[u8],
) -> PyResult<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)> {
    let n = parents.len();
    let width = size_of::<[f64; 7]>();
    let target_width = size_of::<[f64; 6]>();
    if n == 0 || poses.is_empty() || !poses.len().is_multiple_of(width * n) {
        return Err(invalid("invalid pose dimensions"));
    }
    let frames = poses.len() / (width * n);
    if chains.len() > n / 3 || goals.len() != frames * chains.len() * target_width {
        return Err(invalid("invalid IK dimensions"));
    }
    let tree = Tree::new(parents, &chains)?;
    let mut output = Vec::with_capacity(frames * n);
    let mut rotations = Vec::new();
    let mut targets = goals.chunks_exact(target_width);
    let mut local = Vec::with_capacity(n);
    let mut world = vec![
        Pose {
            t: DVec3::ZERO,
            q: DQuat::IDENTITY
        };
        n
    ];
    for (frame, block) in poses.chunks_exact(n * width).enumerate() {
        local.clear();
        for bytes in block.chunks_exact(width) {
            local.push(Pose::unpack(bytes)?);
        }
        tree.forward(&local, &mut world)?;
        if !chains.is_empty() {
            for &chain in &chains {
                let goal = bytemuck::pod_read_unaligned(
                    targets.next().ok_or_else(|| invalid("missing goal"))?,
                );
                tree.solve(&mut local, &world, chain, goal)
                    .map_err(|err| invalid(&format!("frame {frame}, chain {chain:?}: {err}")))?;
            }
            tree.forward(&local, &mut world)?;
            rotations.extend(local.iter().map(|pose| pose.q.to_array()));
        }
        output.extend(world.iter().map(|pose| pose.array()));
    }
    Ok((
        PyBytes::new(py, bytemuck::cast_slice(&output)),
        PyBytes::new(py, bytemuck::cast_slice(&rotations)),
    ))
}
