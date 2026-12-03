from __future__ import unicode_literals
import csv
import io
import json
import os
import sys
import tempfile
import unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from model import build_catalog, group_export_selection, reference_feeders
from worker import write_hierarchy_summary


def references():
    rows = []
    for code, circle, division, subdivision, grid, grid_code in [
            ('001', 'Circle A', 'Division 1', 'Subdivision 1', 'Grid 1', '1'),
            ('002', 'Circle A', 'Division 1', 'Subdivision 1', 'Grid 2', '2'),
            ('003', 'Circle A', 'Division 2', 'Subdivision 2', 'Grid 3', '3'),
            ('004', 'Circle B', 'Division 1', 'Subdivision 1', 'Grid 1', '4')]:
        rows.append({'source': 'Fesco feeders 21012026', 'code': code, 'name': 'City',
                     'circle': circle, 'division': division, 'subdivision': subdivision,
                     'substation': grid, 'grid_code': grid_code})
    return rows


class WholeAreaScopeTests(unittest.TestCase):
    def setUp(self):
        self.reference = references()
        self.live = [{'id': identity, 'codes': [code], 'names': ['City']} for identity, code in [(18, '001'), (20, '002'), (30, '003'), (40, '004')]]
        self.catalog = build_catalog(self.live, self.reference)
    def test_whole_circle_includes_every_descendant(self):
        rows, summary = group_export_selection(self.catalog, self.reference, 'Whole circle',
                    {'circle': 'Circle A', 'division': 'Division 1', 'subdivision': 'Subdivision 1', 'substation': 'Grid 1 [1]'})
        self.assertEqual([r['id'] for r in rows], [18, 20, 30])
        self.assertEqual(summary['hierarchy'], {'circle': 'Circle A'})
        self.assertEqual(summary['unlinked_feeder_codes'], [])
    def test_division_and_subdivision_include_all_grids(self):
        for scope, levels in [('Whole division', {'circle': 'Circle A', 'division': 'Division 1'}),
                              ('Whole subdivision', {'circle': 'Circle A', 'division': 'Division 1', 'subdivision': 'Subdivision 1'})]:
            rows, summary = group_export_selection(self.catalog, self.reference, scope, levels)
            self.assertEqual([r['id'] for r in rows], [18, 20])
            self.assertNotIn('substation', summary['hierarchy'])
    def test_unique_name_resolves_its_parent_hierarchy(self):
        rows, summary = group_export_selection(self.catalog, self.reference, 'Whole division', {'division': 'Division 2'})
        self.assertEqual([r['id'] for r in rows], [30])
        self.assertEqual(summary['hierarchy']['circle'], 'Circle A')
    def test_duplicate_division_names_require_parent_choice(self):
        with self.assertRaises(ValueError):
            group_export_selection(self.catalog, self.reference, 'Whole division', {'division': 'Division 1'})
    def test_grid_names_with_codes_are_distinct(self):
        rows, summary = group_export_selection(self.catalog, self.reference, 'Whole grid', {'substation': 'Grid 1 [4]'})
        self.assertEqual([r['id'] for r in rows], [40])
        self.assertEqual(summary['hierarchy']['circle'], 'Circle B')
    def test_unlinked_reference_codes_are_reported(self):
        extra = dict(self.reference[0], code='005')
        rows, summary = group_export_selection(self.catalog, self.reference + [extra], 'Whole circle', {'circle': 'Circle A'})
        self.assertEqual(summary['unlinked_feeder_codes'], ['005'])
        self.assertEqual(summary['unlinked_feeders'][0]['circle'], 'Circle A')
    def test_id_code_bridge_counts_as_linked(self):
        link = {'source': 'Consumers', 'id': '18', 'code': '001', 'name': 'City'}
        catalog = build_catalog([{'id': 18, 'codes': ['old-code'], 'names': ['City']}], self.reference + [link])
        rows, summary = group_export_selection(catalog, self.reference, 'Whole grid', {'substation': 'Grid 1 [1]'})
        self.assertEqual(summary['unlinked_feeder_codes'], [])
    def test_missing_name_does_not_select_all_areas(self):
        with self.assertRaises(ValueError):
            group_export_selection(self.catalog, self.reference, 'Whole circle', {'circle': 'All'})
    def test_reference_dropdown_uses_explicit_ids(self):
        rows = reference_feeders(self.reference + [{'source': 'Consumers', 'id': '18', 'code': '001'}])
        self.assertEqual([r['id'] for r in rows], [18])
        self.assertEqual(rows[0]['circle'], 'Circle A')
    def test_csv_contains_hierarchy_counts_and_unlinked_codes(self):
        descriptor, path = tempfile.mkstemp(suffix='.csv')
        os.close(descriptor)
        try:
            manifest = {'selection': {'export_scope': 'Whole circle'},
                        'feeders': [dict(self.catalog[0], names=['City, "Quoted" \u062d'])],
                        'layers': [{'label': 'HT Poles', 'counts': {'18': 2}}],
                        'scope_summary': {'unlinked_feeders': [dict(self.reference[1], code='099')]}}
            write_hierarchy_summary(path, manifest)
            with io.open(path, encoding='utf-8-sig', newline='') as handle:
                value = handle.read()
            if sys.version_info[0] < 3:
                from StringIO import StringIO
                rows = list(csv.reader(StringIO(value.encode('utf-8'))))
                rows = [[cell.decode('utf-8') for cell in row] for row in rows]
            else:
                rows = list(csv.reader(io.StringIO(value)))
            self.assertEqual(rows[1][0], 'Whole circle')
            self.assertEqual(rows[1][1:5], ['Circle A', 'Division 1', 'Subdivision 1', 'Grid 1'])
            self.assertEqual(rows[1][8], 'City, "Quoted" \u062d')
            self.assertEqual(rows[1][10], '2')
            self.assertEqual(rows[2][7], '099')
            self.assertEqual(rows[2][10], '')
        finally:
            os.remove(path)
