use std::collections::{HashMap, HashSet};

use glam::{DMat3, DQuat, DVec3};
use gltf::{
    accessor::{DataType, Dimensions},
    animation::{Interpolation, Property, util::ReadOutputs},
    json::validation::Checked,
    scene::Transform,
};
use pyo3::{
    prelude::*,
    types::{PyBytes, PyDict},
};

use super::{Source, basis, check_accessor, invalid, kinematics::Pose, matrix, open_glb, palette};

const MAX_KEYS: usize = 4_000_000;
const MAX_POSES: usize = 1_000_000;
const UNIT_TOLERANCE: f64 = 1e-5;

fn rotation(raw: [f32; 4]) -> PyResult<DQuat> {
    let q = DQuat::from_array(raw.map(f64::from));
    if !q.is_finite() || (q.length() - 1.).abs() > 1e-4 {
        return Err(invalid("invalid motion quaternion"));
    }
    Ok(q.normalize())
}

fn check_scale(raw: [f32; 3]) -> PyResult<()> {
    if !raw
        .iter()
        .all(|&s| (f64::from(s) - 1.).abs() <= UNIT_TOLERANCE)
    {
        return Err(invalid("motion requires unit scale"));
    }
    Ok(())
}

fn rest_pose(node: &gltf::Node) -> PyResult<Pose> {
    match node.transform() {
        Transform::Decomposed {
            translation,
            rotation: q,
            scale,
        } => {
            check_scale(scale)?;
            Ok(Pose {
                t: DVec3::from_array(translation.map(f64::from)),
                q: rotation(q)?,
            })
        }
        Transform::Matrix { matrix: m } => {
            let m = matrix(m)?;
            let r = DMat3::from_mat4(m);
            if r.determinant() <= 0.
                || !(r.transpose() * r).abs_diff_eq(DMat3::IDENTITY, UNIT_TOLERANCE)
            {
                return Err(invalid("expected rigid joint matrix"));
            }
            Ok(Pose {
                t: m.w_axis.truncate(),
                q: DQuat::from_mat3(&r).normalize(),
            })
        }
    }
}

struct Joint {
    parent: i32,
    chain: Vec<usize>,
}

struct Rig {
    nodes: Vec<usize>,
    joints: Vec<Joint>,
    rest: Vec<Pose>,
    slots: HashMap<usize, usize>,
    skin_index: usize,
}

impl Rig {
    fn load(src: &Source, selection: Option<usize>) -> PyResult<Self> {
        let nodes: Vec<_> = src.doc.nodes().collect();
        let mut parent = vec![None; nodes.len()];
        let mut skins = HashSet::new();
        for node in &nodes {
            if src.worlds[node.index()].is_none() {
                continue;
            }
            for child in node.children() {
                parent[child.index()] = Some(node.index());
            }
            if let (Some(_), Some(skin)) = (node.mesh(), node.skin()) {
                skins.insert(skin.index());
            }
        }
        let skin_index = match selection {
            Some(id) if skins.contains(&id) => id,
            None if skins.len() == 1 => *skins.iter().next().unwrap(),
            _ => return Err(invalid("select one skin used by the scene")),
        };
        let skin = src
            .doc
            .skins()
            .nth(skin_index)
            .ok_or_else(|| invalid("missing skin"))?;
        palette(skin.clone(), &src.worlds, &src.bin)?;
        let ids: Vec<_> = skin.joints().map(|j| j.index()).collect();
        let indices: HashMap<_, _> = ids
            .iter()
            .enumerate()
            .map(|(i, &node)| (node, i as i32))
            .collect();
        if ids.is_empty() || indices.len() != ids.len() || ids.len() > MAX_POSES {
            return Err(invalid("invalid skin joints"));
        }
        let mut slots = HashMap::new();
        let mut rest = Vec::new();
        let mut joints = Vec::new();
        let mut links = 0;
        for &id in &ids {
            let mut chain = Vec::new();
            let mut current = Some(id);
            let mut ancestor = -1;
            while let Some(n) = current {
                if n != id
                    && let Some(&index) = indices.get(&n)
                {
                    ancestor = index;
                    break;
                }
                links += 1;
                if links > MAX_POSES {
                    return Err(invalid("joint chain limit exceeded"));
                }
                if let std::collections::hash_map::Entry::Vacant(slot) = slots.entry(n) {
                    slot.insert(rest.len());
                    rest.push(rest_pose(&nodes[n])?);
                }
                chain.push(slots[&n]);
                current = parent[n];
            }
            chain.reverse();
            joints.push(Joint {
                parent: ancestor,
                chain,
            });
        }
        let mut roots = joints.iter().filter(|j| j.parent == -1);
        let root = roots
            .next()
            .filter(|_| roots.next().is_none())
            .ok_or_else(|| invalid("motion requires a single joint root"))?;
        if let Some(node) = skin.skeleton()
            && !slots
                .get(&node.index())
                .is_some_and(|slot| root.chain.contains(slot))
        {
            return Err(invalid("skin skeleton must be a common ancestor"));
        }
        Ok(Self {
            nodes: ids,
            joints,
            rest,
            slots,
            skin_index,
        })
    }

    fn append(&self, local: &[Pose], axis: DQuat, out: &mut Vec<[f64; 7]>) {
        for joint in &self.joints {
            let mut pose = Pose {
                t: DVec3::ZERO,
                q: if joint.parent < 0 {
                    axis
                } else {
                    DQuat::IDENTITY
                },
            };
            for &slot in &joint.chain {
                pose = pose.compose(local[slot]);
            }
            out.push(pose.array());
        }
    }
}

enum Values {
    Translation(Vec<DVec3>),
    Rotation(Vec<DQuat>),
}

struct Track {
    slot: usize,
    step: bool,
    times: Vec<f32>,
    values: Values,
}

impl Track {
    fn apply(&self, time: f64, local: &mut [Pose]) {
        let next = self.times.partition_point(|&t| t <= time as f32);
        let i = next.saturating_sub(1);
        let j = if self.step || next == self.times.len() {
            i
        } else {
            next
        };
        let a = f64::from(self.times[i]);
        let b = f64::from(self.times[j]);
        let u = if i == j {
            0.
        } else {
            ((time - a) / (b - a)).clamp(0., 1.)
        };
        let pose = &mut local[self.slot];
        match &self.values {
            Values::Translation(v) => pose.t = v[i].lerp(v[j], u),
            Values::Rotation(v) => pose.q = v[i].slerp(v[j], u).normalize(),
        }
    }
}

fn read_tracks(
    src: &Source,
    rig: &Rig,
    animation: &gltf::Animation,
) -> PyResult<(Vec<Track>, Vec<f32>)> {
    let mut targets = HashSet::new();
    let mut tracks = Vec::new();
    let mut keys = Vec::new();
    let raw = &src.doc.as_json().animations[animation.index()];
    for channel in animation.channels() {
        let target = &raw.channels[channel.index()].target;
        let node = target.node.value();
        let slot = *rig
            .slots
            .get(&node)
            .ok_or_else(|| invalid("channel outside selected joint hierarchy"))?;
        if src.doc.as_json().nodes[node].matrix.is_some() {
            return Err(invalid("matrix node cannot be animated"));
        }
        let Checked::Valid(property) = target.path else {
            return Err(invalid("invalid animation path"));
        };
        if !targets.insert((node, property as u8)) {
            return Err(invalid("duplicate animation target"));
        }
        let sampler = channel.sampler();
        let input = sampler.input();
        let output = sampler.output();
        let expected = match property {
            Property::Rotation => Dimensions::Vec4,
            Property::Translation | Property::Scale => Dimensions::Vec3,
            Property::MorphTargetWeights => return Err(invalid("morph animation not supported")),
        };
        for acc in [&input, &output] {
            check_accessor(acc)?;
            if acc.normalized()
                || acc.data_type() != DataType::F32
                || acc.view().is_some_and(|v| v.stride().is_some())
            {
                return Err(invalid("expected dense float animation tracks"));
            }
        }
        if input.dimensions() != Dimensions::Scalar
            || output.dimensions() != expected
            || input.count() != output.count()
            || input.count() > MAX_KEYS - keys.len()
            || sampler.interpolation() == Interpolation::CubicSpline
        {
            return Err(invalid(
                "unsupported interpolation or invalid animation layout",
            ));
        }
        let reader = channel.reader(|_| Some(&src.bin));
        let times: Vec<_> = reader
            .read_inputs()
            .ok_or_else(|| invalid("missing key times"))?
            .collect();
        if times.len() != input.count()
            || times.iter().any(|&t| !t.is_finite() || t < 0.)
            || times.windows(2).any(|p| p[0] >= p[1])
        {
            return Err(invalid("invalid animation times"));
        }
        keys.extend_from_slice(&times);
        let values = match reader
            .read_outputs()
            .ok_or_else(|| invalid("missing key values"))?
        {
            ReadOutputs::Translations(v) => {
                let data: Vec<_> = v.map(|p| DVec3::from_array(p.map(f64::from))).collect();
                if data.iter().any(|p| !p.is_finite()) {
                    return Err(invalid("invalid translation"));
                }
                Values::Translation(data)
            }
            ReadOutputs::Rotations(v) => {
                Values::Rotation(v.into_f32().map(rotation).collect::<PyResult<_>>()?)
            }
            ReadOutputs::Scales(v) => {
                for s in v {
                    check_scale(s)?;
                }
                continue;
            }
            _ => return Err(invalid("unsupported animation track")),
        };
        tracks.push(Track {
            slot,
            step: sampler.interpolation() == Interpolation::Step,
            times,
            values,
        });
    }
    if keys.is_empty() {
        return Err(invalid("empty animation"));
    }
    keys.sort_unstable_by(f32::total_cmp);
    keys.dedup();
    Ok((tracks, keys))
}

fn timeline(keys: &[f32], rate: Option<f64>, limit: usize) -> PyResult<Vec<f64>> {
    let Some(hz) = rate else {
        if keys.len() > limit {
            return Err(invalid("motion sample limit exceeded"));
        }
        return Ok(keys.iter().copied().map(f64::from).collect());
    };
    let start = f64::from(keys[0]);
    let end = f64::from(keys[keys.len() - 1]);
    if !hz.is_finite() || hz <= 0. || (end - start) * hz > limit as f64 {
        return Err(invalid("invalid rate or motion sample limit exceeded"));
    }
    let mut times = Vec::new();
    for i in 0..limit {
        let t = start + i as f64 / hz;
        if t as f32 >= end as f32 {
            times.push(end);
            return Ok(times);
        }
        if times.last().is_some_and(|&p| t as f32 <= p as f32) {
            return Err(invalid("sample rate exceeds timestamp precision"));
        }
        times.push(t);
    }
    Err(invalid("motion sample limit exceeded"))
}

#[pyfunction]
pub(super) fn decode_motion<'py>(
    py: Python<'py>,
    data: &[u8],
    blender: bool,
    scene_index: Option<usize>,
    skin_index: Option<usize>,
    animation_index: Option<usize>,
    rate_hz: Option<f64>,
) -> PyResult<Bound<'py, PyDict>> {
    let src = open_glb(data, scene_index)?;
    let rig = Rig::load(&src, skin_index)?;
    let animation = match animation_index {
        Some(index) => src.doc.animations().nth(index),
        None if src.doc.animations().len() == 1 => src.doc.animations().next(),
        _ => None,
    }
    .ok_or_else(|| invalid("select one GLB animation"))?;
    let (tracks, keys) = read_tracks(&src, &rig, &animation)?;
    let limit = MAX_POSES / rig.joints.iter().map(|j| j.chain.len()).sum::<usize>();
    let times = timeline(&keys, rate_hz, limit)?;
    let mut local = rig.rest.clone();
    let axis = DQuat::from_mat3(&basis(blender));
    let mut poses = Vec::with_capacity((times.len() + 1) * rig.nodes.len());
    rig.append(&local, axis, &mut poses);
    for &time in &times {
        for track in &tracks {
            track.apply(time, &mut local);
        }
        rig.append(&local, axis, &mut poses);
    }
    let output = PyDict::new(py);
    let nodes = &src.doc.as_json().nodes;
    output.set_item("scene_index", src.scene_id)?;
    output.set_item("skin_index", rig.skin_index)?;
    output.set_item("animation_index", animation.index())?;
    output.set_item("animation_name", animation.name())?;
    output.set_item("nodes", &rig.nodes)?;
    output.set_item(
        "names",
        rig.nodes
            .iter()
            .map(|&id| nodes[id].name.as_deref())
            .collect::<Vec<_>>(),
    )?;
    output.set_item(
        "parents",
        rig.joints.iter().map(|j| j.parent).collect::<Vec<_>>(),
    )?;
    output.set_item("times", PyBytes::new(py, bytemuck::cast_slice(&times)))?;
    output.set_item("poses", PyBytes::new(py, bytemuck::cast_slice(&poses)))?;
    Ok(output)
}
