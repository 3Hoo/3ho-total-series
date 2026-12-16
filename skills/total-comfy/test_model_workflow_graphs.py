import json
import unittest
from itertools import combinations

from run_workflow import apply_ui_var_overrides, compile_ui_to_api, inspect_ui_variables, resolve_workflow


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
}


def read(name):
    return json.loads(resolve_workflow(f'{name}.json').read_bytes())


def compile(name, *variables):
    wf = read(name)
    apply_ui_var_overrides(wf, list(variables), '', can_upload=False)
    return compile_ui_to_api(wf, {})


class ModelWorkflows(unittest.TestCase):
    def test_saved_links_groups_and_outputs(self):
        for name, (node_id, output) in EXPORTS.items():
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

    def test_video_presets_share_the_same_graph(self):
        text = compile('video-gen-minimaxh3','ref_count=0')
        reference = compile('video-gen-minimaxh3','ref_count=9')
        self.assertEqual(text.keys(), reference.keys())
        self.assertEqual([key for key in text if text[key] != reference[key]], ['15'])
        self.assertEqual(text['97']['class_type'], 'MiniMaxH3ReferenceToVideo')


if __name__ == '__main__':
    unittest.main()
