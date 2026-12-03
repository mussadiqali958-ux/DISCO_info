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
from model import build_catalog, filter_catalog, feeder_ids, string_type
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


class UpdatedHierarchyTests(unittest.TestCase):
    def reference(self):
        return {'source': 'Fesco feeders 21012026', 'code': '001', 'name': 'City',
                'circle': 'CIRCLE A', 'division': 'DIVISION A', 'subdivision': 'SUBDIVISION A',
                'substation': 'GRID A', 'circle_code': '1', 'division_code': '11',
                'subdivision_code': '111', 'grid_code': '7'}
    def test_primary_hierarchy_and_codes_override_legacy_assignments(self):
        primary = self.reference()
        legacy = dict(primary, source='FID', circle='Legacy Circle')
        live = [{'id': 18, 'codes': ['001'], 'names': ['City']}]
        current = build_catalog(live, [primary, legacy])[0]
        self.assertEqual(current['circle'], 'CIRCLE A')
        self.assertEqual(current['grid'], 'GRID A')
        self.assertEqual(current['grid_code'], '7')
        legacy_result = build_catalog(live, [primary, legacy], 'FID')[0]
        self.assertEqual(legacy_result['circle'], 'Legacy Circle')
    def test_explicit_id_can_bridge_a_changed_feeder_code(self):
        primary = self.reference()
        link = {'source': 'Consumers', 'id': '18', 'code': '001'}
        result = build_catalog([{'id': 18, 'codes': ['new-code'], 'names': ['City']}], [primary, link])[0]
        self.assertEqual(result['circle'], 'CIRCLE A')
        self.assertEqual(result['mapping_basis'], 'Explicit feeder ID/code mapping')
    def test_grid_fills_only_from_compatible_same_code_records(self):
        from model import hierarchy_reference, DEFAULT_HIERARCHY_SOURCE
        primary = dict(self.reference(), substation='', grid_code='')
        legacy = dict(self.reference(), source='FID', substation='GRID B')
        value = hierarchy_reference([primary, legacy], DEFAULT_HIERARCHY_SOURCE)[0]
        self.assertEqual(value['substation'], 'GRID B')
        self.assertEqual(value['filled_from'], ['FID'])
        conflicting = dict(legacy, division='OTHER DIVISION')
        unresolved = hierarchy_reference([primary, conflicting], DEFAULT_HIERARCHY_SOURCE)[0]
        self.assertEqual(unresolved['substation'], '')
    def test_partial_primary_retains_known_circle_and_marks_missing_grid(self):
        primary = dict(self.reference(), substation='', grid_code='')
        result = build_catalog([{'id': 18, 'codes': ['001'], 'names': ['City']}], [primary])[0]
        self.assertEqual(result['mapping'], 'Partial hierarchy')
        self.assertEqual(result['circle'], 'CIRCLE A')
        self.assertEqual(result['grid'], '')
    def test_every_hierarchy_level_filters_the_correct_feeders(self):
        hierarchy = [self.reference(), dict(self.reference(), code='002', substation='GRID B')]
        live = [{'id': 18, 'codes': ['001'], 'names': ['City']}, {'id': 20, 'codes': ['002'], 'names': ['City']}]
        rows = build_catalog(live, hierarchy)
        selected = filter_catalog(rows, levels={'circle': 'CIRCLE A', 'division': 'DIVISION A', 'subdivision': 'SUBDIVISION A', 'substation': 'GRID B'})
        self.assertEqual([r['id'] for r in selected], [20])

    def test_same_grid_name_with_different_codes_is_disambiguated(self):
        from model import hierarchy_option
        first = self.reference()
        second = dict(self.reference(), code='002', grid_code='8')
        rows = build_catalog([{'id': 18, 'codes': ['001']}, {'id': 20, 'codes': ['002']}], [first, second])
        self.assertEqual(hierarchy_option(rows[0], 'substation'), 'GRID A [7]')
        selected = filter_catalog(rows, levels={'substation': 'GRID A [8]'})
        self.assertEqual([row['id'] for row in selected], [20])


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

    def test_dated_hierarchy_sheet_imports_all_level_codes(self):
        from hierarchy_import import import_workbook
        directory = tempfile.mkdtemp()
        try:
            path = os.path.join(directory, 'hierarchy.xlsx')
            namespace = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('xl/workbook.xml', '<workbook xmlns="' + namespace + '" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Fesco feeders 21012026" sheetId="1" r:id="rId1"/></sheets></workbook>')
                archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
                headers = ['CIRCLE NAME', 'CIRCLE CODE', 'DIVISION NAME', 'DIVISION CODE', 'SUBDIVISION NAME', 'SUBDIVISION CODE', 'GRID NAME WITH CAPACITY', 'GRID CODE', 'FEEDER NAME', 'FEEDER CODE']
                values = ['Circle A', '1', 'Division A', '11', 'Subdivision A', '111', 'Grid A', '7', 'City', '001']
                xml = '<worksheet xmlns="' + namespace + '"><sheetData>'
                for number, cells in enumerate([headers, values], 1):
                    xml += '<row r="' + str(number) + '">'
                    for index, value in enumerate(cells):
                        cell = chr(65 + index) + str(number)
                        xml += '<c r="' + cell + '" t="inlineStr"><is><t>' + value + '</t></is></c>'
                    xml += '</row>'
                archive.writestr('xl/worksheets/sheet1.xml', xml + '</sheetData></worksheet>')
            result = import_workbook(path)[0]
            self.assertEqual(result['circle_code'], '1')
            self.assertEqual(result['division_code'], '11')
            self.assertEqual(result['subdivision_code'], '111')
            self.assertEqual(result['grid_code'], '7')
            self.assertEqual(result['code'], '001')
            self.assertNotIn('id', result)
        finally:
            shutil.rmtree(directory)


class JSONCompatibilityTests(unittest.TestCase):
    def test_worker_writes_ascii_settings_and_unicode_records(self):
        directory = tempfile.mkdtemp()
        try:
            path = os.path.join(directory, 'result.json')
            for value in ({'ok': True, 'rows': 18}, {'name': '\u0641\u06cc\u0688\u0631', 'error': '\u00e9'}):
                worker.write_json(path, value)
                with io.open(path, encoding='utf-8') as handle:
                    self.assertEqual(json.load(handle), value)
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


class LiveLayer(object):
    def __init__(self, name, rows):
        self.name = name
        self.datasetName = name
        self.isBroken = False
        self.definitionQuery = 'FeederID = 999'
        self.rows = rows
        self.selected = True
    def supports(self, name):
        return name == 'DEFINITIONQUERY'


class InsertCursor(object):
    def __init__(self, fake, target):
        self.fake = fake
        self.target = target
    def __enter__(self):
        return self
    def insertRow(self, row):
        self.fake.tables[self.target].append(list(row))
    def __exit__(self, *args):
        self.fake.persist(self.target)
        return False


class MXDArcPy(FakeArcPy):
    def __init__(self):
        FakeArcPy.__init__(self, [])
        self.layers = []
        self.registered = {}
        self.schemas = {}
        self.mapping = self
        self.env = type(str('Environment'), (object,), {})()
        for key, label, view, shape in worker.LAYERS:
            self.layers.append(LiveLayer('PDMS_FESCO.dbo.' + view, [(18, '001', 'City', (1, 2)), (18, '001', 'City', (1, 2)), (20, '002', 'City', (3, 4))]))
    def ProductInfo(self):
        return 'ArcView'
    def GetMessages(self, severity):
        return ''
    def MapDocument(self, path):
        return self
    def ListLayers(self, document):
        return self.layers
    def SelectLayerByAttribute_management(self, layer, action, *args):
        layer.selected = False
    def source_fields(self):
        result = [Field('FeederID', 'OID'), Field('FeederCode'), Field('FeederName')]
        for field in result:
            field.length = 150
        return result
    def MakeFeatureLayer_management(self, layer, name):
        self.registered[name] = layer
        return Result(name)
    def Delete_management(self, name):
        self.registered.pop(name, None)
    def Describe(self, layer):
        return type(str('Description'), (object,), {'spatialReference': 'fake-test-reference', 'fields': self.source_fields()})()
    def CreateFeatureclass_management(self, folder, name, shape, **kwargs):
        target = os.path.join(folder, name)
        self.tables[target] = []
        self.schemas[target] = [Field('OBJECTID', 'OID'), Field('Shape', 'Geometry')]
        self.persist(target)
    def AddField_management(self, target, name, field_type, **kwargs):
        field = Field(name, {'LONG': 'Integer', 'TEXT': 'String'}.get(field_type, field_type))
        self.schemas[target].append(field)
        self.persist(target)
    def persist(self, target):
        if os.path.isdir(os.path.dirname(target)):
            with io.open(target + '.test.json', 'w', encoding='utf-8') as handle:
                handle.write(string_type(json.dumps({'rows': self.tables[target], 'fields': [(f.name, f.type) for f in self.schemas.get(target, [])]})))
    def restore(self, target):
        if target not in self.tables:
            with io.open(target + '.test.json', encoding='utf-8') as handle:
                data = json.load(handle)
            self.tables[target] = data['rows']
            self.schemas[target] = [Field(name, kind) for name, kind in data['fields']]
    def ListFields(self, target):
        if isinstance(target, LiveLayer):
            raise IOError(target.name + ' does not exist')
        if target in self.registered:
            return self.source_fields()
        self.restore(target)
        return self.schemas[target]
    def SearchCursor(self, target, columns):
        if isinstance(target, LiveLayer):
            raise IOError(target.name + ' must be registered for geoprocessing')
        if target in self.registered:
            target = self.registered[target]
            rows = target.rows
            if target.definitionQuery:
                ids = [int(v) for v in target.definitionQuery.split('(')[1].rstrip(')').split(',')]
                rows = [r for r in rows if r[0] in ids]
            lookup = {'FeederID': 0, 'FeederCode': 1, 'FeederName': 2, 'SHAPE@': 3}
            return Cursor([tuple(row[lookup[name]] for name in columns) for row in rows])
        self.restore(target)
        fields = [f.name for f in self.schemas[target] if f.type not in ('OID', 'Geometry')] + ['SHAPE@']
        return Cursor([tuple(row[fields.index(name)] for name in columns) for row in self.tables[target]])
    def InsertCursor(self, target, columns):
        return InsertCursor(self, target)
    def GetCount_management(self, target):
        self.restore(target)
        return Result(len(self.tables[target]))
    def FeatureClassToFeatureClass_conversion(self, source, staging, filename, where, mapping):
        self.restore(source)
        FakeArcPy.FeatureClassToFeatureClass_conversion(self, source, staging, filename, where, mapping)


class MXDWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.path = os.path.join(self.directory, 'live.mxd')
        open(self.path, 'w').close()
        self.fake = MXDArcPy()
    def tearDown(self):
        shutil.rmtree(self.directory)
    def test_embedded_connection_catalogue_clears_saved_filters(self):
        data = worker.catalog(self.fake, {'source': self.path})
        self.assertEqual(sorted(r['id'] for r in data['feeders']), [18, 20])
        self.assertEqual(len(data['available']), 7)
        self.assertTrue(all(layer.definitionQuery == '' and not layer.selected for layer in self.fake.layers))
    def test_fetch_preserves_nonunique_feeder_oid_and_shared_rows(self):
        job = os.path.join(self.directory, 'fetch')
        os.mkdir(job)
        data = worker.fetch(self.fake, {'source': self.path, 'ids': [18], 'layers': ['ht_poles', 'lt_lines'], 'selection': {}}, job)
        self.assertEqual([r['rows'] for r in data['manifest']['layers']], [2, 2])
        self.assertEqual(data['manifest']['layers'][0]['fields'][0], 'FeederID')
        self.assertEqual(data['manifest']['layers'][0]['counts'], {'18': 2})
        output = os.path.join(self.directory, 'result.zip')
        export_job = os.path.join(self.directory, 'export')
        os.mkdir(export_job)
        worker.export(self.fake, {'snapshot': data['snapshot'], 'output': output}, export_job)
        with zipfile.ZipFile(output) as archive:
            self.assertIn('ht_poles.shp', archive.namelist())
            self.assertIn('lt_lines.shp', archive.namelist())
    def test_empty_mxd_fetch_creates_empty_schema(self):
        job = os.path.join(self.directory, 'fetch')
        os.mkdir(job)
        data = worker.fetch(self.fake, {'source': self.path, 'ids': [500], 'layers': ['consumers'], 'selection': {}}, job)
        self.assertEqual(data['manifest']['layers'][0]['rows'], 0)
    def test_broken_layer_is_reported(self):
        self.fake.layers[0].isBroken = True
        data = worker.catalog(self.fake, {'source': self.path})
        self.assertEqual(len(data['warnings']), 1)
        self.assertIn('disconnected', data['warnings'][0])

    def test_mapping_object_field_lookup_failure_is_reproduced(self):
        with self.assertRaises(IOError):
            self.fake.ListFields(self.fake.layers[0])
        data = worker.catalog(self.fake, {'source': self.path})
        self.assertEqual(len(data['feeders']), 2)
        self.assertEqual(self.fake.registered, {})

    def test_registered_layer_is_released_when_metadata_fails(self):
        class BadMetadata(MXDArcPy):
            def Describe(self, layer):
                value = MXDArcPy.Describe(self, layer)
                value.fields = [Field('Bad', 'Unsupported')]
                return value
        fake = BadMetadata()
        job = os.path.join(self.directory, 'fetch')
        os.mkdir(job)
        with self.assertRaises(ValueError):
            worker.fetch(fake, {'source': self.path, 'ids': [18], 'layers': ['ht_poles'], 'selection': {}}, job)
        self.assertEqual(fake.registered, {})

    def test_featureclass_description_fields_fallback(self):
        description = type(str('LayerDescription'), (object,), {})()
        description.featureClass = self.fake.Describe(self.fake.layers[0])
        self.assertEqual([field.name for field in worker.described_fields(description)], ['FeederID', 'FeederCode', 'FeederName'])


class LayerCombinationTests(unittest.TestCase):
    def test_all_nonempty_layer_sets_for_single_multiple_and_empty_feeders(self):
        directory = tempfile.mkdtemp()
        completed = 0
        try:
            path = os.path.join(directory, 'FESCO.mxd')
            open(path, 'w').close()
            for mask in range(1, 128):
                keys = [layer[0] for index, layer in enumerate(worker.LAYERS) if mask & (1 << index)]
                for ids, expected in (([18], 2), ([18, 20], 3), ([999], 0)):
                    case = os.path.join(directory, str(completed))
                    fetch_job = os.path.join(case, 'fetch')
                    export_job = os.path.join(case, 'export')
                    os.makedirs(fetch_job)
                    os.makedirs(export_job)
                    fake = MXDArcPy()
                    data = worker.fetch(fake, {'source': path, 'ids': ids, 'layers': keys, 'selection': {}}, fetch_job)
                    self.assertEqual([entry['key'] for entry in data['manifest']['layers']], keys)
                    self.assertTrue(all(entry['rows'] == expected for entry in data['manifest']['layers']))
                    output = os.path.join(case, 'selection.zip')
                    worker.export(fake, {'snapshot': data['snapshot'], 'output': output}, export_job)
                    with zipfile.ZipFile(output) as archive:
                        names = sorted(name for name in archive.namelist() if name.endswith('.shp'))
                        self.assertEqual(names, sorted(key + '.shp' for key in keys))
                    completed += 1
                    shutil.rmtree(case)
            self.assertEqual(completed, 381)
        finally:
            shutil.rmtree(directory)


if __name__ == '__main__':
    unittest.main()
