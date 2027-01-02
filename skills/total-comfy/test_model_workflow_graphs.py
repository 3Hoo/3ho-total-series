import json
import re
import unittest
from itertools import combinations
from pathlib import Path

from run_workflow import apply_set, apply_ui_var_overrides, compile_ui_to_api, inspect_ui_variables, resolve_workflow


EXPORTS = {
    '3d-gen-trellis2': (4526, 'Trellis2ExportMesh'),
    '3d-gen-trellis2-mv': (4726, 'Trellis2ExportMesh'),
    '3d-gen-pixal3d': (4450, 'Save3DAdvanced'),
    '3d-gen-pixal3d-mv': (4700, 'Save3DAdvanced'),
    '3d-gen-vecshape': (11, 'Save3DAdvanced'),
    '3d-refine-hi3d': (12, 'Hi3DExport'),
    '3d-refine-direct3d-v3': (11, 'Save3DAdvanced'),
    '3d-refine-direct3d-v3-mv': (23, 'Save3DAdvanced'),
    **{f'text-to-image-{model}': (527, 'SaveImage') for model in ('moss', 'krea2')},
    **{f'image-edit-{model}': (4082, 'SaveImage') for model in ('qwen', 'ph3')},
    'ref-to-image-moss-snapref': (10, 'SaveImage'),
    'video-gen-minimaxh3': (108, 'SaveVideo'),
    'video-long-minimaxh3': (80, 'SaveVideo'),
    'audio-from-video-minimaxh3': (43, 'SaveVideo'),
    'video-upscale-minimaxh3-latent': (48, 'SaveVideo'),
    'video-long-wan22-svi': (48, 'SaveVideo'),
    'video-guide-wan22-vace': (70, 'SaveVideo'),
}

VISUALBRUNO_EXPORTS = {
    '3d-gen-kandinsky3d': (5, 'SaveGLB'),
    '3d-gen-trellis2-visualbruno': (900, 'Trellis2ExportMesh'),
    '3d-gen-trellis2-mv-visualbruno': (900, 'Trellis2ExportMesh'),
    '3d-refine-direct3d-v3-visualbruno': (900, 'Save3DAdvanced'),
    '3d-refine-direct3d-v3-visualbruno-mv': (900, 'Save3DAdvanced'),
}


def read(name):
    return json.loads(resolve_workflow(f'{name}.json').read_bytes())


def compile(name, *variables):
    wf = read(name)
    apply_ui_var_overrides(wf, list(variables), '', can_upload=False)
    return compile_ui_to_api(wf, {})


class ModelWorkflows(unittest.TestCase):
    def test_saved_links_groups_and_outputs(self):
        for name, (node_id, output) in {**EXPORTS, **VISUALBRUNO_EXPORTS}.items():
            with self.subTest(workflow=name):
                wf = read(name)
                nodes = {n['id']: n for n in wf['nodes']}
                links = {n[0]: n for n in wf['links']}
                self.assertEqual(len(nodes), len(wf['nodes']))
                self.assertEqual(len(links), len(wf['links']))
                for lid, src, out, dst, inp, _ in wf['links']:
                    self.assertIn(lid, nodes[src]['outputs'][out]['links'])
                    self.assertEqual(nodes[dst]['inputs'][inp]['link'], lid)
                for n in nodes.values():
                    for slot, p in enumerate(n.get('inputs', [])):
                        if p.get('link') is not None:
                            self.assertEqual(links[p['link']][3:5], [n['id'], slot])
                    for slot, p in enumerate(n.get('outputs', [])):
                        for lid in p.get('links') or []:
                            self.assertEqual(links[lid][1:3], [n['id'], slot])
                report = inspect_ui_variables(wf, resolve_workflow(f'{name}.json'))
                self.assertFalse(report['orphan_gets'])
                self.assertIn((node_id, output), {(n['node_id'], n['type']) for n in report['output_nodes']})
                group_boxes = [g['bounding'] for g in wf['groups']]
                panel = {}
                for node in nodes.values():
                    x, y = node['pos']
                    group, = (i for i, (bx, by, bw, bh) in enumerate(group_boxes) if bx <= x < bx + bw and by <= y < by + bh)
                    panel[node['id']] = group
                for _, src, _, dst, _, _ in wf['links']:
                    self.assertEqual(panel[src], panel[dst], f'long cable between panels: {src} -> {dst}')
                for (x, y, w, h), (u, v, b, d) in combinations(group_boxes, 2):
                    self.assertTrue(x + w <= u or u + b <= x or y + h <= v or v + d <= y)

    def test_retired_generators_only_resolve_in_archive(self):
        for name in ('pixal3d', 'pixal3d-mv', 'vecshape'):
            path = resolve_workflow(f'3d-gen-{name}.json')
            self.assertEqual(path.parent.name, 'deprecated')
            self.assertTrue(path.with_suffix('.md').is_file())
        catalog = (Path(__file__).parent / 'nodes.txt').read_text(encoding='utf-8')
        self.assertFalse(any('VecShape' in line.split('#')[0] for line in catalog.splitlines()))

    def test_kandinsky_cutout_keeps_aspect_and_binds_both_outputs(self):
        name = '3d-gen-kandinsky3d'
        api = compile(name, 'image=bone.png', 'seed=51603', 'triangles=650000',
                      'SavePath=asset/part', 'ConditionPath=proof/input')
        self.assertEqual(api['1']['inputs']['image'], 'bone.png')
        self.assertEqual(api['2']['inputs'], {'image': ['1', 0], 'alpha': ['1', 1]})
        self.assertEqual(api['9']['inputs']['image'], ['1', 0])
        self.assertEqual(api['10']['inputs'], {'values.a': ['9', 0], 'values.b': ['9', 1],
                                              'expression': 'max(a, b)'})
        pad = api['11']['inputs']
        self.assertEqual(pad['image'], ['2', 0])
        self.assertEqual(pad['padding_color'], 'black')
        self.assertEqual(pad['target_width'], ['10', 1])
        self.assertEqual(pad['target_height'], pad['target_width'])
        self.assertEqual(api['3']['inputs'], {'model': 'Kandinsky3D-geo', 'precision': 'int8', 'offload': 'disk'})
        self.assertEqual(api['4']['inputs'], {'kandinsky3d_model': ['3', 0], 'image': ['11', 0],
                                              'tokens': 32768, 'seed': ['12', 0], 'steps': 10,
                                              'coarse_steps': 20, 'guidance_scale': 3})
        self.assertEqual(api['12']['inputs']['value'], 51603)
        self.assertEqual(api['7']['inputs']['target_face_count'], 650000)
        self.assertEqual(api['5']['inputs'], {'mesh': ['7', 0], 'filename_prefix': 'asset/part'})
        self.assertEqual(api['6']['inputs'], {'images': ['4', 1], 'filename_prefix': 'proof/input'})

    def test_3d_geometry_stages_and_view_binding(self):
        for name in (s for s in EXPORTS if s.startswith('3d-')):
            with self.subTest(workflow=name):
                is_mv = name.endswith('-mv')
                views = ('front', 'back', 'left', 'right') if is_mv else ('image',)
                options = [f'{v}={v}.png' for v in views] + ['SavePath=test/asset']
                if name.startswith('3d-refine-'):
                    options.append('MeshPath=3d/coarse.glb [output]')
                api = compile(name, *options)
                types = {n['class_type'] for n in api.values()}
                self.assertFalse(any('WTiVo' in t or 'FillHoles' in t or 'LODTailor' in t for t in types))
                exporter, kind = EXPORTS[name]
                node = api[str(exporter)]
                self.assertEqual(node['class_type'], kind)
                self.assertEqual(api[node['inputs']['filename_prefix'][0]]['inputs']['value'], 'test/asset')
                self.assertEqual({n['inputs']['image'] for n in api.values() if n['class_type'] == 'LoadImage'}, {v + '.png' for v in views})
                if name == '3d-gen-vecshape':
                    self.assertEqual(api['7']['inputs']['model'], 'VecShape_int8')
                    self.assertEqual(api['7']['inputs']['decoder_attention'], 'sage')
                    self.assertIs(api['8']['inputs']['keep_on_gpu'], True)
                    self.assertIs(api['9']['inputs']['keep_on_gpu'], True)
                if name.startswith('3d-gen-trellis2'):
                    model, = (n for n in api.values() if n['class_type'] == 'Trellis2LoadModel')
                    self.assertEqual(model['inputs']['modelname'], 'microsoft/TRELLIS.2-4B')
                if name.startswith('3d-refine-'):
                    mesh, = (n for n in api.values() if n['class_type'] == 'Load3DAdvanced')
                    self.assertEqual(mesh['inputs']['model_file'], '3d/coarse.glb [output]')
                    self.assertTrue(types.isdisjoint({'VecShapeSampler', 'Trellis2LoadModel', 'Pixal3DConditioning'}))
                if name.startswith('3d-refine-direct3d'):
                    cond, = (n['inputs'] for n in api.values() if n['class_type'] == 'Direct3DV3Conditioning')
                    self.assertEqual(cond['resolution'], '512')
                    clipv, = (n['inputs'] for n in api.values() if n['class_type'] == 'CLIPVisionLoader')
                    self.assertEqual(clipv['clip_name'], 'dino_v3_vit_h_bf16.safetensors')
                    unets = {n['inputs']['unet_name'] for n in api.values() if n['class_type'] == 'UNETLoader'}
                    self.assertEqual(unets, {
                        'direct3d_v3_1.1_512_int8_convrot.safetensors',
                        'direct3d_v3_1.1_1024_int8_convrot.safetensors',
                        'direct3d_v3_1.1_1536_int8_convrot.safetensors',
                    })
                    ups = sorted(n['inputs']['resolution'] for n in api.values() if n['class_type'] == 'Direct3DV3UpsampleStage')
                    self.assertEqual(ups, ['1024', '1536'])
                    self.assertIn('Direct3DV3Decode', types)
                    for v in views:
                        prefix = 'front_' if v in ('image', 'front') else v + '_'
                        image = cond[prefix + 'image']
                        self.assertEqual(api[image[0]]['inputs']['image'], v + '.png')
                        mask = api[cond[prefix + 'mask'][0]]['inputs']
                        self.assertEqual(api[mask['on_true'][0]]['inputs']['image'], image)
                        self.assertEqual(api[mask['on_false'][0]]['inputs']['mask'], [image[0], 1])

    def test_native_1024_override_connects_the_second_stage_to_decode(self):
        for suffix, decoder, full, medium in (('', '145', '144', '141'), ('-mv', '175', '174', '171')):
            with self.subTest(suffix=suffix):
                graph = compile('3d-refine-direct3d-v3' + suffix)
                self.assertEqual(graph[decoder]['inputs']['samples'], [full, 0])
                apply_set(graph, f'{decoder}.inputs.samples=["{medium}",0]')
                sampler, _ = graph[decoder]['inputs']['samples']
                self.assertEqual(graph[decoder]['class_type'], 'Direct3DV3Decode')
                self.assertEqual(graph[sampler]['class_type'], 'KSampler')
                stage, _ = graph[sampler]['inputs']['latent_image']
                self.assertEqual(graph[stage]['inputs']['resolution'], '1024')

    def test_direct_modeling_enters_refinement_without_a_generator(self):
        for name in ('3d-refine-direct3d-v3-visualbruno', '3d-refine-direct3d-v3-visualbruno-mv'):
            with self.subTest(name=name):
                views = ('front', 'back', 'left', 'right') if name.endswith('-mv') else ('image',)
                api = compile(name, 'MeshPath=3d/part.glb', 'RemoveBackground=false', 'resolution=1024',
                              *(f'{view}={view}.png' for view in views))
                pending, visited = ['900'], set()
                while pending:
                    key = pending.pop()
                    if key in visited:
                        continue
                    visited.add(key)
                    pending.extend(v[0] for v in api[key]['inputs'].values()
                                   if isinstance(v, list) and len(v) == 2 and v[0] in api)
                nodes = [api[key] for key in visited]
                mesh, = (n for n in nodes if n['class_type'] == 'Load3DAdvanced')
                self.assertEqual(mesh['inputs']['model_file'], '3d/part.glb')
                self.assertEqual({n['inputs']['image'] for n in nodes if n['class_type'] == 'LoadImage'},
                                 {view + '.png' for view in views})
                self.assertFalse(any(n['class_type'].startswith(('Trellis2', 'VecShape', 'Pixal3D'))
                                     for n in nodes))

    def test_pixal_explicit_fov_disconnects_noncommercial_estimator(self):
        for name, node, field in [('3d-gen-pixal3d', '4402', 'camera_angle_x'),
                                  ('3d-gen-pixal3d-mv', '4640', 'fov')]:
            with self.subTest(name=name):
                graph = compile(name)
                apply_set(graph, f'{node}.inputs.{field}=20.0')
                pending = [str(EXPORTS[name][0])]
                seen = set()
                while pending:
                    key = pending.pop()
                    if key in seen:
                        continue
                    seen.add(key)
                    self.assertNotIn('MoGe', graph[key]['class_type'])
                    for value in graph[key]['inputs'].values():
                        if isinstance(value, list) and len(value) == 2 and value[0] in graph:
                            pending.append(value[0])
                self.assertIn(node, seen)
                self.assertEqual(graph[node]['inputs'][field], 20.0)

    def test_image_routes_keep_only_their_own_controls(self):
        moss = compile('text-to-image-moss')
        self.assertIn('CreateBoundingBoxes', {n['class_type'] for n in moss.values()})
        self.assertEqual(moss['516']['inputs']['unet_name'], 'moss\\MossYume_v02.safetensors')
        self.assertEqual(moss['539']['inputs']['clip_name'], 'qwen\\qwen3.5_9b_bf16.safetensors')
        self.assertEqual(moss['540']['inputs']['vae_name'], 'flux2-vae.safetensors')
        self.assertEqual(moss['544']['inputs']['steps'], 30)
        self.assertEqual(moss['544']['inputs']['cfg'], 4)
        krea = compile('text-to-image-krea2','general_style=true')
        self.assertNotIn('CreateBoundingBoxes', {n['class_type'] for n in krea.values()})
        for model in ('qwen','ph3'):
            name = f'image-edit-{model}'
            edit = compile(name, 'width=784', 'height=512', 'ref_count=6', 'ref6_image=last.png')
            self.assertEqual(edit['4083']['inputs']['value'], 784)
            self.assertEqual(edit['4086']['inputs']['value'], 512)
            self.assertEqual(edit['4068']['inputs']['image'], 'last.png')
        switch = krea['700']['inputs']['switch']
        self.assertTrue(krea[switch[0]]['inputs']['value'])
        pixel = compile('pixel-art-moss')
        self.assertEqual(pixel['1']['inputs']['value'], '')
        self.assertEqual(pixel['21']['inputs']['unet_name'], 'moss\\moss_image_sft_bf16.safetensors')
        self.assertEqual(pixel['24']['inputs']['clip_name'], 'qwen\\qwen3.5_9b_w4a8_gptq.safetensors')
        self.assertEqual(pixel['25']['inputs']['vae_name'], 'flux2-vae.safetensors')

    def test_h3_continuation_freezes_the_carried_latent(self):
        api = compile('video-long-minimaxh3', 'continue=true', 'prev_video_latent=a_video_1.latent [output]')
        of = lambda kind: [n['inputs'] for n in api.values() if n['class_type'] == kind]
        # 39 frames are 12 video latents and 65 audio latents; the same counts are kept, regenerated after and cut off.
        cuts = {(c['dim'], c['index'], c['amount']) for c in of('LatentCut')}
        self.assertEqual(cuts, {('t', -12, 12), ('t', 12, 16384), ('x', -65, 65), ('x', 65, 16384)})
        expressions = {e['expression'] for e in of('ComfyMathExpression')}
        self.assertIn('a - 12', expressions)
        self.assertIn('39 if a else 0', expressions)
        # Every reachable length holds a whole number of audio latents (5/3 per frame), so parts never drift.
        for step in range(1, 8):
            frames = 39 + 51 * step
            self.assertEqual((frames % 17, frames * 5 % 3), (5, 0))
        self.assertEqual({c.get('audio') is None for c in of('CreateVideo')}, {True})
        self.assertEqual(len(of('SaveAudio')), 1)

    def test_optional_video_inputs_only_feed_switches(self):
        for name in ('video-long-minimaxh3', 'video-upscale-minimaxh3-latent', 'video-long-wan22-svi', 'video-guide-wan22-vace'):
            with self.subTest(workflow=name):
                api = compile(name)
                for nid, node in api.items():
                    if node['class_type'] not in ('LoadVideo', 'LoadLatent') or node['_meta']['title'] in ('video_latent', 'audio_latent'):
                        continue
                    users = {n['class_type'] for n in api.values() for v in n['inputs'].values() if v == [nid, 0]}
                    self.assertEqual(users, {'ComfySwitchNode'}, node['_meta']['title'])

    def test_video_presets_share_the_same_graph(self):
        text = compile('video-gen-minimaxh3','ref_count=0')
        reference = compile('video-gen-minimaxh3','ref_count=9')
        self.assertEqual(text.keys(), reference.keys())
        self.assertEqual([key for key in text if text[key] != reference[key]], ['15'])
        self.assertEqual(text['97']['class_type'], 'MiniMaxH3ReferenceToVideo')

    def test_visualbruno_trellis2_workflows_preserve_meshonly_cumesh_and_rgba(self):
        for name in ('3d-gen-trellis2-visualbruno', '3d-gen-trellis2-mv-visualbruno'):
            with self.subTest(workflow=name):
                is_mv = '-mv-' in name
                views = ('front', 'back', 'left', 'right') if is_mv else ('image',)
                base_vars = [f'{v}={v}.png' for v in views] + ['SavePath=test/vb_t2']
                api = compile(name, *base_vars)
                types = {n['class_type'] for n in api.values()}
                self.assertFalse(any(bad in t for t in types for bad in ('Meshlib', 'WTiVo', 'LODTailor', 'MoGe')))

                model, = (n['inputs'] for n in api.values() if n['class_type'] == 'Trellis2LoadModel')
                self.assertEqual(model['modelname'], 'microsoft/TRELLIS.2-4B')
                self.assertIs(model['pixal3d_multiview'], False)

                # Exact visualbruno MeshOnly.json sampling defaults on Sparse / Shape / Cascade
                sparse_cls = 'Trellis2SparseMultiViewGenerator' if is_mv else 'Trellis2SparseGenerator'
                shape_cls = 'Trellis2ShapeMultiViewGenerator' if is_mv else 'Trellis2ShapeGenerator'
                casc_cls = 'Trellis2ShapeCascadeMultiViewGenerator' if is_mv else 'Trellis2ShapeCascadeGenerator'
                sparse, = (n['inputs'] for n in api.values() if n['class_type'] == sparse_cls)
                shape, = (n['inputs'] for n in api.values() if n['class_type'] == shape_cls)
                casc, = (n['inputs'] for n in api.values() if n['class_type'] == casc_cls)
                self.assertEqual((sparse['sparse_structure_steps'], sparse['sparse_structure_sampler'],
                                  sparse['sparse_structure_guidance_strength'], sparse['sparse_structure_rescale_t'],
                                  sparse['dino_lock'], sparse['dino_substeps']),
                                 (12, 'heun', 7.5, 5.0, 1.0, 8))
                self.assertEqual((shape['shape_steps'], shape['shape_sampler'],
                                  shape['shape_guidance_strength'], shape['shape_guidance_rescale'],
                                  shape['shape_rescale_t']),
                                 (12, 'heun', 7.5, 0.01, 3.0))
                self.assertEqual((casc['to_resolution'], casc['shape_steps'], casc['shape_sampler'],
                                  casc['shape_guidance_strength'], casc['shape_guidance_rescale'],
                                  casc['shape_rescale_t']),
                                 (1024, 12, 'heun', 7.5, 0.01, 3.0))

                # RGBA mask recombination: JoinImageWithAlpha receives LoadImage[0] and LoadImage[1] directly
                preps = [n['inputs'] for n in api.values() if n['class_type'] == 'Trellis2PreProcessImage']
                self.assertEqual(len(preps), len(views))
                for prep in preps:
                    self.assertEqual((prep['padding'], prep['max_size']), (10, 1024))
                    rem_flag = api[prep['remove_background'][0]]['inputs']['value']
                    self.assertIs(rem_flag, False)
                    sw = api[prep['image'][0]]['inputs']
                    join = api[sw['on_false'][0]]['inputs']
                    self.assertEqual(api[sw['on_false'][0]]['class_type'], 'JoinImageWithAlpha')
                    load_id = sw['on_true'][0]
                    self.assertEqual(api[load_id]['class_type'], 'LoadImage')
                    self.assertEqual(join['image'], [load_id, 0])
                    self.assertEqual(join['alpha'], [load_id, 1])

                # Selectable MIT CuMesh post-processing defaults
                fill, = (n['inputs'] for n in api.values() if n['class_type'] == 'Trellis2FillHolesWithCuMesh')
                quad, = (n['inputs'] for n in api.values() if n['class_type'] == 'Trellis2ReconstructMeshWithQuad')
                simp, = (n['inputs'] for n in api.values() if n['class_type'] == 'Trellis2SimplifyMesh')
                self.assertEqual(fill['max_permieters'], 1.0)
                self.assertEqual((quad['remesh_band'], quad['resolution'], quad['remove_floaters'], quad['remove_inner_faces']),
                                 (1.0, 1024, True, True))
                self.assertEqual(simp['method'], 'Cumesh')
                self.assertEqual(api[simp['target_face_num'][0]]['inputs']['value'], 500000)

                # Raw comparison & RGB override propagation
                raw_api = compile(
                    name, *base_vars,
                    'RemoveBackground=true', 'FillHoles=false', 'ReconstructQuad=false',
                    'SimplifyMesh=true', 'target_face_num=250000', 'seed=777',
                )
                self.assertEqual(
                    {api_val['inputs']['value'] for api_val in raw_api.values()
                     if api_val['class_type'] == 'PrimitiveInt' and api_val['inputs']['value'] in (777, 250000)},
                    {777, 250000},
                )
                for prep in (n['inputs'] for n in raw_api.values() if n['class_type'] == 'Trellis2PreProcessImage'):
                    self.assertIs(raw_api[prep['remove_background'][0]]['inputs']['value'], True)

                # Overriding LoadImage slot 1 alpha SetNode must be rejected
                alpha_var = 'front_alpha' if is_mv else 'image_alpha'
                with self.assertRaises(SystemExit):
                    compile(name, f'{alpha_var}=bad.png')

    def test_visualbruno_direct3d_v3_workflows_resolution_and_offline_mask_contract(self):
        for name in ('3d-refine-direct3d-v3-visualbruno', '3d-refine-direct3d-v3-visualbruno-mv'):
            with self.subTest(workflow=name):
                is_mv = name.endswith('-mv')
                views = ('front', 'back', 'left', 'right') if is_mv else ('image',)
                args = [f'{v}={v}.png' for v in views] + ['MeshPath=3d/coarse.glb [output]', 'SavePath=test/d3d_vb']
                api = compile(name, *args)
                types = {n['class_type'] for n in api.values()}
                self.assertFalse(any(bad in t for t in types for bad in ('MoGe', 'Meshlib', 'WTiVo', 'FlashVDM', 'Hunyuan')))

                loader, = (n['inputs'] for n in api.values() if n['class_type'] == 'Direct3DV3ModelLoader')
                self.assertEqual(loader, {'model': 'Direct3D-V3-1.1-INT8', 'precision': 'auto', 'offload': 'model', 'image_encoder': 'auto'})
                mesh_loader, = (n['inputs'] for n in api.values() if n['class_type'] == 'Load3DAdvanced')
                self.assertEqual(mesh_loader['model_file'], '3d/coarse.glb [output]')
                self.assertEqual(api['900']['class_type'], 'Save3DAdvanced')
                self.assertEqual(api[api['900']['inputs']['filename_prefix'][0]]['inputs']['value'], 'test/d3d_vb')

                # Default resolution is 1024 (safe 512->1024 on 16 GB VRAM), with independent 512/1024/1536 branches
                cmps = [n['inputs'] for n in api.values() if n['class_type'] == 'StringCompare']
                self.assertEqual({c['string_b'] for c in cmps}, {'512', '1536'})
                self.assertTrue(all(c['string_a'] == '1024' and c['mode'] == 'Equal' for c in cmps))
                refine_cls = 'Direct3DV3RefineMeshMultiview' if is_mv else 'Direct3DV3RefineMesh'
                refiners = [n['inputs'] for n in api.values() if n['class_type'] == refine_cls]
                self.assertEqual(sorted(r['resolution'] for r in refiners), ['1024', '1536', '512'])
                for r in refiners:
                    self.assertEqual(r['start_from'], '512')
                    self.assertEqual(api[r['seed'][0]]['inputs']['value'], 2026)
                    self.assertEqual(api[r['steps'][0]]['inputs']['value'], 15)
                    self.assertEqual(api[r['guidance_scale'][0]]['inputs']['value'], 4.0)
                    self.assertEqual(api[r['target_faces'][0]]['inputs']['value'], 2000000)
                    self.assertEqual(api[r['max_tokens'][0]]['inputs']['value'], 150000)
                    # Foreground mask is ALWAYS wired (BiRefNet or InvertMask) to prevent runtime BiRefNet HF download
                    mask_sw = api[r['mask'][0]]['inputs']
                    self.assertEqual(api[mask_sw['on_false'][0]]['class_type'], 'InvertMask')
                    self.assertEqual(api[mask_sw['on_true'][0]]['class_type'], 'RemoveBackground')
                    if is_mv:
                        self.assertEqual(api[r['view_sharpness'][0]]['inputs']['value'], 2.0)
                        for extra_v in ('back', 'left', 'right'):
                            self.assertIn(f'{extra_v}_image', r)
                            self.assertIn(f'{extra_v}_mask', r)

                # Explicit 1536 and parameter overrides
                api_1536 = compile(
                    name, *args, 'resolution=1536', 'seed=99', 'steps=12',
                    'guidance_scale=3.5', 'target_faces=0', 'max_tokens=120000', 'RemoveBackground=false',
                )
                cmps_1536 = [n['inputs'] for n in api_1536.values() if n['class_type'] == 'StringCompare']
                self.assertTrue(all(c['string_a'] == '1536' for c in cmps_1536))
                r0 = next(n['inputs'] for n in api_1536.values() if n['class_type'] == refine_cls)
                self.assertEqual(api_1536[r0['seed'][0]]['inputs']['value'], 99)
                self.assertEqual(api_1536[r0['steps'][0]]['inputs']['value'], 12)
                self.assertEqual(api_1536[r0['guidance_scale'][0]]['inputs']['value'], 3.5)
                self.assertEqual(api_1536[r0['target_faces'][0]]['inputs']['value'], 0)
                self.assertEqual(api_1536[r0['max_tokens'][0]]['inputs']['value'], 120000)

                # Invalid resolution must fail cleanly
                with self.assertRaises(SystemExit):
                    compile(name, *args, 'resolution=2048')

    def test_no_personal_paths_in_visualbruno_files(self):
        here = Path(__file__).resolve().parent
        personal_re = re.compile(r'(?<!\w)[A-Za-z]:[\\/]|/Users/|/home/', re.IGNORECASE)
        targets = [
            here / 'samples.md',
            here / 'SKILL.md',
            *[here / 'workflows' / f'{name}.{ext}' for name in VISUALBRUNO_EXPORTS for ext in ('json', 'md')],
            here / 'workflows' / 'deprecated' / '3d-gen-pixal3d.md',
            here / 'workflows' / 'deprecated' / '3d-gen-pixal3d-mv.md',
        ]
        for path in targets:
            text = path.read_text(encoding='utf-8')
            self.assertIsNone(personal_re.search(text), f'Personal path leaked in {path.name}')


if __name__ == '__main__':
    unittest.main()
