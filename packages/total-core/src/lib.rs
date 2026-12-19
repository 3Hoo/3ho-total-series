#![forbid(unsafe_code)]

mod kinematics;
mod motion;

use glam::{DMat3, DMat4, DVec3, Mat4};
use gltf::{
    Document, Semantic,
    accessor::{DataType, Dimensions},
    mesh::Mode,
};
use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyBytes, PyDict, PyList},
};

fn invalid(msg: &str) -> PyErr {
    PyValueError::new_err(msg.to_owned())
}

fn validate(doc: &Document, bin: &[u8]) -> PyResult<()> {
    if doc.as_json().asset.version != "2.0" || doc.extensions_required().next().is_some() {
        return Err(invalid("unsupported glTF version or required extension"));
    }
    let buffer = doc
        .buffers()
        .next()
        .ok_or_else(|| invalid("missing buffer"))?;
    if doc.buffers().len() != 1
        || !matches!(buffer.source(), gltf::buffer::Source::Bin)
        || !matches!(bin.len().checked_sub(buffer.length()), Some(0..=3))
    {
        return Err(invalid("expected a self-contained binary buffer"));
    }
    for v in doc.views() {
        if v.offset()
            .checked_add(v.length())
            .is_none_or(|end| end > buffer.length())
        {
            return Err(invalid("invalid buffer view range"));
        }
    }
    Ok(())
}

fn check_accessor(a: &gltf::Accessor) -> PyResult<()> {
    if a.sparse().is_some() {
        return Err(invalid("sparse accessors are not supported"));
    }
    let v = a.view().ok_or_else(|| invalid("missing accessor view"))?;
    let stride = v.stride().unwrap_or(a.size());
    let size = a.data_type().size();
    let end = a
        .count()
        .checked_sub(1)
        .and_then(|last| last.checked_mul(stride))
        .and_then(|n| n.checked_add(a.size()))
        .and_then(|n| n.checked_add(a.offset()));
    if end.is_none_or(|n| n > v.length())
        || stride < a.size()
        || stride > 252
        || stride % size != 0
        || !(a.offset() + v.offset()).is_multiple_of(size)
    {
        return Err(invalid("invalid accessor range or stride"));
    }
    Ok(())
}

fn matrix(m: [[f32; 4]; 4]) -> PyResult<DMat4> {
    let m = Mat4::from_cols_array_2d(&m).as_dmat4();
    if !m.is_finite() || m.row(3) != glam::DVec4::W {
        return Err(invalid("expected finite affine transform"));
    }
    Ok(m)
}

fn worlds(doc: &Document, scene: gltf::Scene) -> PyResult<Vec<Option<DMat4>>> {
    let mut worlds = vec![None; doc.nodes().len()];
    let mut stack: Vec<_> = scene.nodes().map(|n| (n, DMat4::IDENTITY)).collect();
    while let Some((node, parent)) = stack.pop() {
        let raw = &doc.as_json().nodes[node.index()];
        if raw.matrix.is_some()
            && (raw.translation.is_some() || raw.rotation.is_some() || raw.scale.is_some())
        {
            return Err(invalid("node mixes matrix and TRS"));
        }
        let transform = node.transform();
        if let gltf::scene::Transform::Decomposed { rotation, .. } = &transform
            && (glam::Quat::from_array(*rotation).length_squared() - 1.).abs() > 1e-4
        {
            return Err(invalid("invalid node rotation"));
        }
        let world = parent * matrix(transform.matrix())?;
        if worlds[node.index()].replace(world).is_some() {
            return Err(invalid("cycle or repeated scene node"));
        }
        stack.extend(node.children().map(|n| (n, world)));
    }
    Ok(worlds)
}

fn palette(skin: gltf::Skin, worlds: &[Option<DMat4>], bin: &[u8]) -> PyResult<Vec<DMat4>> {
    let mut result = skin
        .joints()
        .map(|joint| worlds[joint.index()].ok_or_else(|| invalid("joint outside scene")))
        .collect::<PyResult<Vec<_>>>()?;
    if let Some(acc) = skin.inverse_bind_matrices() {
        check_accessor(&acc)?;
        if acc.dimensions() != Dimensions::Mat4
            || acc.data_type() != DataType::F32
            || acc.count() != result.len()
        {
            return Err(invalid("invalid inverse bind accessor"));
        }
        let matrices = skin
            .reader(|_| Some(bin))
            .read_inverse_bind_matrices()
            .ok_or_else(|| invalid("missing inverse bind data"))?;
        for (joint, inv) in result.iter_mut().zip(matrices) {
            *joint *= matrix(inv)?;
        }
    }
    Ok(result)
}

fn check_layout(p: &gltf::Primitive) -> PyResult<usize> {
    use DataType::{F32, U8, U16, U32};
    use Dimensions::{Scalar, Vec2, Vec3, Vec4};
    let count = p
        .get(&Semantic::Positions)
        .ok_or_else(|| invalid("missing positions"))?
        .count();
    if p.mode() != Mode::Triangles || count > u32::MAX as usize {
        return Err(invalid("expected triangle mesh"));
    }
    if let Some(a) = p.indices() {
        check_accessor(&a)?;
        if a.dimensions() != Scalar || !matches!(a.data_type(), U8 | U16 | U32) || a.normalized() {
            return Err(invalid("invalid index type"));
        }
    }
    for (key, a) in p.attributes() {
        check_accessor(&a)?;
        let float = a.data_type() == F32 && !a.normalized();
        let unsigned = matches!(a.data_type(), U8 | U16);
        let unit = float || (unsigned && a.normalized());
        let valid = match key {
            Semantic::Positions | Semantic::Normals => a.dimensions() == Vec3 && float,
            Semantic::Tangents => a.dimensions() == Vec4 && float,
            Semantic::TexCoords(_) => a.dimensions() == Vec2 && unit,
            Semantic::Joints(_) => a.dimensions() == Vec4 && unsigned && !a.normalized(),
            Semantic::Weights(_) => a.dimensions() == Vec4 && unit,
            _ => true,
        };
        if !valid || a.count() != count {
            return Err(invalid("invalid vertex attribute layout"));
        }
    }
    Ok(count)
}

fn vertex_worlds(
    p: &gltf::Primitive,
    count: usize,
    bin: &[u8],
    palette: &[DMat4],
) -> PyResult<Vec<DMat4>> {
    let reader = p.reader(|_| Some(bin));
    let mut matrices = vec![DMat4::ZERO; count];
    let mut sums = vec![0.; count];
    let has_float = p
        .attributes()
        .any(|(key, a)| matches!(key, Semantic::Weights(_)) && a.data_type() == DataType::F32);
    // A UNORM sum differs from one by at least 1/65535 unless exact, before f32 decoding.
    let tolerance = if has_float {
        1e-4
    } else {
        f64::from(f32::EPSILON)
    };
    for (key, _) in p.attributes() {
        if let Semantic::Weights(i) = key
            && p.get(&Semantic::Joints(i)).is_none()
        {
            return Err(invalid("unpaired skin weights"));
        }
        let Semantic::Joints(i) = key else { continue };
        let joints = reader
            .read_joints(i)
            .ok_or_else(|| invalid("missing joints"))?
            .into_u16();
        let weights = reader
            .read_weights(i)
            .ok_or_else(|| invalid("missing weights"))?
            .into_f32();
        for (v, (ids, ws)) in joints.zip(weights).enumerate() {
            for (id, w) in ids.into_iter().zip(ws) {
                let joint = palette
                    .get(id as usize)
                    .ok_or_else(|| invalid("joint out of range"))?;
                if !w.is_finite() || w < 0. {
                    return Err(invalid("invalid skin weight"));
                }
                matrices[v] += *joint * f64::from(w);
                sums[v] += f64::from(w);
            }
        }
    }
    for (m, sum) in matrices.iter_mut().zip(sums) {
        if (sum - 1.).abs() > tolerance {
            return Err(invalid("missing or unnormalized skin weights"));
        }
        *m *= sum.recip();
    }
    Ok(matrices)
}

fn unit(v: DVec3) -> PyResult<DVec3> {
    v.try_normalize()
        .ok_or_else(|| invalid("invalid surface direction"))
}

fn surface<'py>(
    py: Python<'py>,
    p: gltf::Primitive,
    bin: &[u8],
    world: DMat4,
    joints: Option<&[DMat4]>,
    axis: DMat3,
) -> PyResult<Bound<'py, PyDict>> {
    let count = check_layout(&p)?;
    let reader = p.reader(|_| Some(bin));
    let positions = reader
        .read_positions()
        .ok_or_else(|| invalid("missing positions"))?;
    let normals = reader.read_normals().map(|it| it.collect::<Vec<_>>());
    let tangents = reader.read_tangents().map(|it| it.collect::<Vec<_>>());
    let skin = joints
        .map(|j| vertex_worlds(&p, count, bin, j))
        .transpose()?;
    let out = PyDict::new(py);
    let mut xyz = Vec::with_capacity(count);
    let mut ns = Vec::new();
    let mut ts = Vec::new();
    let mut reflected = None;
    for (i, position) in positions.enumerate() {
        let m = skin.as_ref().map_or(world, |mats| mats[i]);
        let linear = axis * DMat3::from_mat4(m);
        let det = linear.determinant();
        if !det.is_finite()
            || det == 0.
            || reflected.replace(det < 0.).is_some_and(|s| s != (det < 0.))
        {
            return Err(invalid("singular or inconsistent orientation"));
        }
        let point = axis * m.transform_point3(glam::Vec3::from(position).as_dvec3());
        if !point.is_finite() {
            return Err(invalid("invalid position"));
        }
        xyz.push(point.to_array());
        if let Some(normals) = &normals {
            let n = unit(linear.inverse().transpose() * glam::Vec3::from(normals[i]).as_dvec3())?;
            ns.push(n.to_array());
        }
        if let Some(tangents) = &tangents {
            let [x, y, z, w] = tangents[i];
            if w.abs() != 1. {
                return Err(invalid("invalid tangent sign"));
            }
            let t = unit(linear * DVec3::new(x.into(), y.into(), z.into()))?;
            ts.push(t.extend(f64::from(w) * det.signum()).to_array());
        }
    }
    let mut ids: Vec<u32> = match reader.read_indices() {
        Some(indices) => indices.into_u32().collect(),
        None => (0..count as u32).collect(),
    };
    if !ids.len().is_multiple_of(3) || ids.iter().any(|&x| x as usize >= count) {
        return Err(invalid("invalid triangle indices"));
    }
    if reflected == Some(true) {
        for face in ids.chunks_exact_mut(3) {
            face.swap(1, 2);
        }
    }
    let uvs = PyDict::new(py);
    for (key, _) in p.attributes() {
        if let Semantic::TexCoords(i) = key {
            let uv: Vec<_> = reader
                .read_tex_coords(i)
                .ok_or_else(|| invalid("invalid UV"))?
                .into_f32()
                .collect();
            if !uv.iter().flatten().all(|x| x.is_finite()) {
                return Err(invalid("non-finite UV"));
            }
            uvs.set_item(
                format!("TEXCOORD_{i}"),
                PyBytes::new(py, bytemuck::cast_slice(&uv)),
            )?;
        }
    }
    out.set_item("primitive", p.index())?;
    out.set_item("material_index", p.material().index())?;
    out.set_item("positions", PyBytes::new(py, bytemuck::cast_slice(&xyz)))?;
    out.set_item("normals", PyBytes::new(py, bytemuck::cast_slice(&ns)))?;
    out.set_item("tangents", PyBytes::new(py, bytemuck::cast_slice(&ts)))?;
    out.set_item("indices", PyBytes::new(py, bytemuck::cast_slice(&ids)))?;
    out.set_item("uv_sets", uvs)?;
    Ok(out)
}

struct Source<'a> {
    doc: Document,
    bin: std::borrow::Cow<'a, [u8]>,
    scene_id: usize,
    worlds: Vec<Option<DMat4>>,
}

// gltf-json 1.4 narrows u64 indices and enum discriminants to u32 before validation.
fn check_integer_width(value: &serde_json::Value) -> PyResult<()> {
    use serde_json::Value;
    match value {
        Value::Object(fields) => {
            for (name, child) in fields {
                if !matches!(name.as_str(), "extensions" | "extras") {
                    check_integer_width(child)?;
                }
            }
        }
        Value::Array(items) => {
            for child in items {
                check_integer_width(child)?;
            }
        }
        Value::Number(n) if n.as_u64().is_some_and(|i| i > u32::MAX as u64) => {
            return Err(invalid("GLB integer outside 32-bit range"));
        }
        _ => {}
    }
    Ok(())
}

fn open_glb(data: &[u8], scene_index: Option<usize>) -> PyResult<Source<'_>> {
    if data.len() < 28 || data.get(8..12) != Some((data.len() as u32).to_le_bytes().as_slice()) {
        return Err(invalid("invalid GLB length"));
    }
    let glb = gltf::Glb::from_slice(data).map_err(|e| invalid(&e.to_string()))?;
    check_integer_width(&serde_json::from_slice(&glb.json).map_err(|e| invalid(&e.to_string()))?)?;
    let root = gltf::json::Root::from_slice(&glb.json).map_err(|e| invalid(&e.to_string()))?;
    let doc = Document::from_json(root).map_err(|e| invalid(&e.to_string()))?;
    let bin = glb.bin.ok_or_else(|| invalid("missing GLB binary data"))?;
    if !glb.json.len().is_multiple_of(4)
        || !bin.len().is_multiple_of(4)
        || 28 + glb.json.len() + bin.len() != data.len()
    {
        return Err(invalid("invalid GLB chunk lengths"));
    }
    validate(&doc, &bin)?;
    let scene_id = scene_index
        .or_else(|| doc.default_scene().map(|s| s.index()))
        .unwrap_or(0);
    let scene = doc
        .scenes()
        .nth(scene_id)
        .ok_or_else(|| invalid("missing scene"))?;
    let worlds = worlds(&doc, scene)?;
    Ok(Source {
        doc,
        bin,
        scene_id,
        worlds,
    })
}

fn basis(blender: bool) -> DMat3 {
    if blender {
        DMat3::from_cols(DVec3::X, DVec3::Z, DVec3::NEG_Y)
    } else {
        DMat3::IDENTITY
    }
}

#[pyfunction]
fn decode<'py>(
    py: Python<'py>,
    data: &[u8],
    blender: bool,
    scene_index: Option<usize>,
) -> PyResult<Bound<'py, PyDict>> {
    let Source {
        doc,
        bin,
        scene_id,
        worlds,
    } = open_glb(data, scene_index)?;
    let bin = bin.as_ref();
    let axis = basis(blender);
    let surfaces = PyList::empty(py);
    for node in doc.nodes() {
        let Some(world) = worlds[node.index()] else {
            continue;
        };
        let Some(mesh) = node.mesh() else { continue };
        if node
            .weights()
            .or_else(|| mesh.weights())
            .is_some_and(|w| w.iter().any(|&v| v != 0.))
        {
            return Err(invalid("nonzero default morph weights are not supported"));
        }
        let joints = node
            .skin()
            .map(|skin| palette(skin, &worlds, bin))
            .transpose()?;
        for primitive in mesh.primitives() {
            let row = surface(py, primitive, bin, world, joints.as_deref(), axis)?;
            row.set_item("node", node.index())?;
            row.set_item("mesh", mesh.index())?;
            row.set_item("node_name", node.name())?;
            row.set_item("mesh_name", mesh.name())?;
            surfaces.append(row)?;
        }
    }
    if surfaces.is_empty() {
        return Err(invalid("scene contains no mesh surfaces"));
    }
    let images = PyList::empty(py);
    for image in &doc.as_json().images {
        if image.uri.is_some() || image.mime_type.is_none() {
            return Err(invalid("expected embedded image with MIME type"));
        }
        let view = image
            .buffer_view
            .and_then(|id| doc.views().nth(id.value()))
            .ok_or_else(|| invalid("invalid image buffer view"))?;
        images.append(PyBytes::new(
            py,
            &bin[view.offset()..view.offset() + view.length()],
        ))?;
    }
    let root = doc.as_json();
    let metadata = serde_json::to_string(&(&root.materials, &root.textures, &root.samplers))
        .map_err(|e| invalid(&e.to_string()))?;
    let output = PyDict::new(py);
    output.set_item("metadata", metadata)?;
    output.set_item("images", images)?;
    output.set_item("extensions_used", doc.extensions_used().collect::<Vec<_>>())?;
    output.set_item("surfaces", surfaces)?;
    output.set_item("scene_index", scene_id)?;
    Ok(output)
}

#[pymodule]
fn _glb(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(decode, m)?)?;
    m.add_function(wrap_pyfunction!(motion::decode_motion, m)?)?;
    m.add_function(wrap_pyfunction!(kinematics::evaluate, m)?)
}
