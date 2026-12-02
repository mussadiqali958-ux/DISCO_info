from __future__ import unicode_literals
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from model import build_catalog, filter_catalog, feeder_ids
import worker


class SelectionTests(unittest.TestCase):
    def test_names_do_not_merge_different_ids(self):
        rows = [{'id': 1, 'codes': ['001'], 'names': ['City']}, {'id': 2, 'codes': ['002'], 'names': ['City']}]
        self.assertEqual(len(filter_catalog(rows, 'city', mode='Name')), 2)
        self.assertEqual(filter_catalog(rows, '002', mode='Code')[0]['id'], 2)

    def test_serial_is_not_a_server_id(self):
        hierarchy = [{'source': 'FID', 'code': '001', 'name': 'City', 'circle': 'A', 'division': 'B', 'subdivision': 'C', 'substation': 'D', 'row': 18}]
        rows = build_catalog([{'id': 18, 'codes': ['999'], 'names': ['City']}], hierarchy)
        self.assertEqual(rows[0]['mapping'], 'Unmapped')

    def test_conflicts_do_not_enter_a_circle(self):
        base = {'source': 'FID', 'code': '001', 'division': 'B', 'subdivision': 'C', 'substation': 'D'}
        hierarchy = [dict(base, circle='A'), dict(base, circle='X')]
        rows = build_catalog([{'id': 1, 'codes': ['001'], 'names': ['City']}], hierarchy)
        self.assertEqual(rows[0]['mapping'], 'Conflict - review hierarchy')
        self.assertEqual(filter_catalog(rows, levels={'circle': 'A'}), [])

    def test_code_matching_keeps_leading_zero(self):
        base = {'source': 'FID', 'code': '001', 'circle': 'A', 'division': 'B', 'subdivision': 'C', 'substation': 'D'}
        rows = build_catalog([{'id': 7, 'codes': ['001'], 'names': ['City']}], [base])
        self.assertEqual(rows[0]['circle'], 'A')

    def test_explicit_id_fallback(self):
        base = {'source': 'Feeders Length', 'id': '841', 'code': 'old', 'circle': 'A', 'division': 'B', 'subdivision': 'C', 'substation': 'D'}
        rows = build_catalog([{'id': 841, 'codes': ['new'], 'names': ['City']}], [base])
        self.assertEqual(rows[0]['mapping'], 'Matched')

    def test_id_validation(self):
        self.assertEqual(feeder_ids(['18', '18', '20']), [18, 20])
        for value in ['18 OR 1=1', '-1', '0', '', '18.5']:
            with self.assertRaises(ValueError):
                feeder_ids([value])


class WorkbookTests(unittest.TestCase):
    def test_local_workbook_import_ignores_serial(self):
        from hierarchy_import import import_workbook
        directory = tempfile.mkdtemp()
        try:
            path = os.path.join(directory, 'hierarchy.xlsx')
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('xl/workbook.xml', '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="FID" sheetId="1" r:id="rId1"/></sheets></workbook>')
                archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
                archive.writestr('xl/worksheets/sheet1.xml', '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>CircleName</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>Example Circle</t></is></c><c r="E2" t="inlineStr"><is><t>001</t></is></c><c r="F2" t="inlineStr"><is><t>Example Feeder</t></is></c><c r="G2"><v>18</v></c></row></sheetData></worksheet>')
            rows = import_workbook(path)
            self.assertEqual(rows[0]['code'], '001')
            self.assertNotIn('id', rows[0])
            self.assertEqual(rows[0]['circle'], 'Example Circle')
        finally:
            shutil.rmtree(directory)


class Field(object):
    def __init__(self, name, kind='String'):
        self.name = name
        self.type = kind
        self.aliasName = name


class Result(object):
    def __init__(self, value):
        self.value = value
    def getOutput(self, index):
        return self.value


class Cursor(object):
    def __init__(self, rows):
        self.rows = rows
    def __enter__(self):
        return iter(self.rows)
    def __exit__(self, *args):
        return False


class FakeMap(object):
    def __init__(self):
        self.outputField = Field('')
    def addInputField(self, source, name):
        pass


class FakeMappings(object):
    def __init__(self):
        self.fields = []
    def addFieldMap(self, mapping):
        self.fields.append(mapping.outputField.name)


class FakeArcPy(object):
    def __init__(self, rows):
        self.rows = rows
        self.current = rows
        self.tables = {}
        self.queries = []
        self.mapping = None
        self.da = self
        self.mapped = []
    def ArcSDESQLExecute(self, connection):
        return self
    def execute(self, sql):
        if 'COUNT_BIG' in sql:
            counts = {}
            for row in self.rows:
                counts[row[0]] = counts.get(row[0], 0) + 1
            return list(counts.items()) or True
        return True
    def CreateFileGDB_management(self, job, name):
        os.mkdir(os.path.join(job, name))
    def MakeQueryLayer_management(self, connection, name, query, *args):
        self.queries.append(query)
        self.current = self.rows
        return Result(name)
    def SelectLayerByAttribute_management(self, *args):
        self.current = []
    def CopyFeatures_management(self, layer, target):
        self.tables[target] = list(self.current)
    def GetCount_management(self, target):
        return Result(len(self.tables[target]))
    def ListFields(self, target):
        return [Field('FeederID', 'Integer'), Field('EquipmentID'), Field('EquipmentType')]
    def SearchCursor(self, target, columns):
        if columns == ['FeederID']:
            return Cursor([(r[0],) for r in self.tables[target]])
        return Cursor(self.tables[target])
    def Delete_management(self, layer):
        pass
    FieldMap = FakeMap
    FieldMappings = FakeMappings
    def FeatureClassToFeatureClass_conversion(self, source, staging, filename, where, mapping):
        path = os.path.join(staging, filename)
        self.tables[path] = self.tables[source]
        self.mapped.append(mapping.fields)
        with io.open(path, 'w', encoding='utf-8') as handle:
            handle.write('fake shapefile for export control-flow testing')


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.connection = os.path.join(self.directory, 'test.sde')
        open(self.connection, 'w').close()
    def tearDown(self):
        shutil.rmtree(self.directory)
    def fetch(self, fake, ids):
        job = os.path.join(self.directory, 'fetch')
        os.mkdir(job)
        request = {'source': self.connection, 'ids': ids, 'layers': ['lt_poles'], 'selection': {}}
        return worker.fetch(fake, request, job)
    def test_fetch_preserves_association_rows(self):
        fake = FakeArcPy([(18, 100, 'A'), (18, 101, 'A'), (20, 102, 'B')])
        result = self.fetch(fake, [18, 20])
        layer = result['manifest']['layers'][0]
        self.assertEqual(layer['rows'], 3)
        self.assertEqual(layer['counts'], {'18': 2, '20': 1})
        self.assertIn('ROW_NUMBER()', fake.queries[0])
        self.assertIn('FeederID IN (18,20)', fake.queries[0])
        export_job = os.path.join(self.directory, 'export')
        os.mkdir(export_job)
        output = os.path.join(self.directory, 'result.zip')
        worker.export(fake, {'snapshot': result['snapshot'], 'output': output}, export_job)
        with zipfile.ZipFile(output) as archive:
            self.assertIn('lt_poles.shp', archive.namelist())
            manifest = json.loads(archive.read('manifest.json').decode('utf-8'))
            self.assertEqual(manifest['layers'][0]['rows'], 3)
        self.assertEqual(len(set(n.lower() for n in fake.mapped[0])), 3)
        self.assertTrue(all(len(n) <= 10 for n in fake.mapped[0]))
        with self.assertRaises(ValueError):
            worker.export(fake, {'snapshot': result['snapshot'], 'output': output}, export_job)
    def test_empty_result(self):
        result = self.fetch(FakeArcPy([]), [18])
        self.assertEqual(result['manifest']['layers'][0]['rows'], 0)
        self.assertEqual(result['manifest']['layers'][0]['counts'], {'18': 0})
    def test_count_change_blocks_complete_manifest(self):
        class ChangingDatabase(FakeArcPy):
            def GetCount_management(self, target):
                return Result(999)
        with self.assertRaises(RuntimeError):
            self.fetch(ChangingDatabase([(18, 1, 'A')]), [18])
        self.assertFalse(os.path.exists(os.path.join(self.directory, 'fetch', 'manifest.json')))
    def test_per_feeder_change_blocks_manifest(self):
        class ChangedFeeder(FakeArcPy):
            def CopyFeatures_management(self, layer, target):
                self.tables[target] = [(20, 1, 'A')]
        with self.assertRaises(RuntimeError):
            self.fetch(ChangedFeeder([(18, 1, 'A')]), [18, 20])
    def test_invalid_layer(self):
        job = os.path.join(self.directory, 'fetch')
        os.mkdir(job)
        with self.assertRaises(ValueError):
            worker.fetch(FakeArcPy([]), {'source': self.connection, 'ids': [18], 'layers': ['invalid']}, job)


if __name__ == '__main__':
    unittest.main()
