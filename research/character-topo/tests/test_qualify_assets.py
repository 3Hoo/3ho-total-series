import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from qualify_assets import qualify

MANIFEST = ROOT / 'data/asset_candidates.json'


class AssetQualificationTests(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads(MANIFEST.read_text(encoding='utf-8'))
        self.rows = {r['id']: r for r in self.payload['candidates']}

    def preflight(self, rows, purpose):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'candidates.json'
            path.write_text(json.dumps({'schema': 1, 'candidates': rows}), encoding='utf-8')
            return qualify(path, purpose)

    def test_catalog_keeps_reference_and_screened_out_entries_out(self):
        decisions = {r['id']: r for r in qualify(MANIFEST, 'private-eval')['decisions']}
        self.assertEqual(decisions['zzz-miyabi']['reasons'], ['quality:reference-only', 'rights:restricted'])
        self.assertIn('quality:screened-out', decisions['crimson-witch']['reasons'])

    def test_cc0_is_not_art_approval(self):
        for purpose in ('private-eval', 'train'):
            akane = self.preflight([self.rows['akane']], purpose)['decisions'][0]
            self.assertFalse(akane['ready'])
            self.assertEqual(akane['reasons'], ['quality:shortlist'])

    def test_permission_is_purpose_specific_and_requires_pinned_source(self):
        manuka = self.rows['manuka']
        manuka['quality']['status'] = 'accepted'
        manuka['partition'] = 'private-eval'
        manuka['family'] = 'studio-jingo-manuka'
        manuka['rights']['private-eval'] = 'confirmed'
        manuka['rights']['train'] = 'unverified'
        manuka.pop('local_source', None)
        self.assertEqual(self.preflight([manuka], 'private-eval')['decisions'][0]['reasons'], ['source:not-pinned'])
        self.assertEqual(self.preflight([manuka], 'train')['decisions'][0]['reasons'], ['rights:unverified'])

    def test_shared_family_rejected_across_partitions(self):
        chocolat = self.rows['chocolat']
        chocolat['partition'] = 'private-eval'
        plum = dict(chocolat, id='komado-plum', source='https://booth.pm/ja/items/7770415', partition='train')
        with self.assertRaisesRegex(ValueError, 'shared asset family'):
            self.preflight([chocolat, plum], 'train')


if __name__ == '__main__':
    unittest.main()
