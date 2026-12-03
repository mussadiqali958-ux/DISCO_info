from __future__ import print_function, unicode_literals
import collections
from contextlib import contextmanager
import datetime
import io
import json
import os
import shutil
import sys
import tempfile
import traceback
import uuid
import zipfile
from model import LAYERS, feeder_ids, clean, string_type


def write_json(path, value):
    with io.open(path, 'w', encoding='utf-8') as handle:
        handle.write(string_type(json.dumps(value, ensure_ascii=True, indent=2)))


def now():
    return datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')


def status(message):
    print(message)
    sys.stdout.flush()


def database_source(arcpy, request):
    path = request['source']
    override = request.get('connection', '').strip()
    if not os.path.isfile(path):
        raise ValueError('Source file does not exist. Select the MXD or SDE file on this PC.')
    if override:
        if not os.path.isfile(override) or not override.lower().endswith('.sde'):
            raise ValueError('The connection override must be an existing .sde file.')
        return override, None
    if path.lower().endswith('.sde'):
        return path, None
    document = arcpy.mapping.MapDocument(path)
    for layer in arcpy.mapping.ListLayers(document):
        if any(view.lower() in layer.name.lower() for key, label, view, shape in LAYERS):
            try:
                connection = layer.workspacePath
                if connection.lower().endswith('.sde') and os.path.isfile(connection):
                    return connection, document
            except (AttributeError, RuntimeError):
                pass
    raise ValueError('The MXD connection path is unavailable. Choose the existing FESCO .sde file in Connection override. Find it in ArcCatalog > Database Connections.')


def sql_rows(db, sql):
    values = db.execute(sql)
    if values is True or values is None:
        return []
    if values is False:
        raise RuntimeError('The database query failed.')
    if not isinstance(values, list):
        return [[values]]
    return values


def mxd_layers(arcpy, path):
    if not os.path.isfile(path):
        raise ValueError('The selected MXD file does not exist.')
    document = arcpy.mapping.MapDocument(path)
    found = {}
    for layer in arcpy.mapping.ListLayers(document):
        identities = []
        for property_name in ('name', 'datasetName', 'dataSource'):
            try:
                identities.append(clean(getattr(layer, property_name)))
            except (AttributeError, RuntimeError):
                pass
        for key, label, view, shape in LAYERS:
            if key not in found and any(view.lower() in value.lower() for value in identities):
                found[key] = layer
    if not found:
        raise ValueError('The MXD contains none of the seven FESCO network views. Select the original FESCO_Db.mxd.')
    return document, found


def prepare_mxd_layer(arcpy, layer, expression):
    if layer.isBroken:
        raise ValueError('This live layer is disconnected: ' + layer.name + '. Check VPN and its connection in ArcMap, or select the saved SDE connection.')
    if not layer.supports('DEFINITIONQUERY'):
        raise ValueError('The layer does not support feeder filtering: ' + layer.name)
    layer.definitionQuery = expression
    arcpy.SelectLayerByAttribute_management(layer, 'CLEAR_SELECTION')


@contextmanager
def registered_mxd_layer(arcpy, layer, expression):
    prepare_mxd_layer(arcpy, layer, expression)
    name = 'disco_' + uuid.uuid4().hex
    arcpy.MakeFeatureLayer_management(layer, name)
    try:
        yield name
    finally:
        arcpy.Delete_management(name)


def described_fields(description):
    if hasattr(description, 'fields'):
        return list(description.fields)
    if hasattr(description, 'featureClass') and hasattr(description.featureClass, 'fields'):
        return list(description.featureClass.fields)
    raise ValueError('The source layer did not expose field metadata through Describe.')


def catalog_from_mxd(arcpy, request):
    document, layers = mxd_layers(arcpy, request['source'])
    feeders = {}
    available = []
    warnings = []
    for key, label, view, geometry_type in LAYERS:
        if key not in layers:
            warnings.append(label + ': missing from the selected MXD')
            continue
        status('Reading live MXD layer: ' + label)
        try:
            layer = layers[key]
            with registered_mxd_layer(arcpy, layer, '') as source:
                names = set(field.name for field in described_fields(arcpy.Describe(source)))
                fields = ['FeederID']
                fields.extend(name for name in ('FeederCode', 'FeederName', 'Feeder') if name in names)
                with arcpy.da.SearchCursor(source, fields) as cursor:
                    for row in cursor:
                        if row[0] is None:
                            continue
                        identity = int(row[0])
                        item = feeders.setdefault(identity, {'id': identity, 'codes': set(), 'names': set()})
                        for name, value in zip(fields[1:], row[1:]):
                            target = 'codes' if name == 'FeederCode' else 'names'
                            if clean(value):
                                item[target].add(clean(value))
            available.append(key)
        except Exception as error:
            warnings.append(label + ': ' + clean(error))
    if not available:
        raise RuntimeError('No live MXD layers could be read.\n' + '\n'.join(warnings))
    for item in feeders.values():
        item['codes'] = sorted(item['codes'])
        item['names'] = sorted(item['names'])
    return {'feeders': list(feeders.values()), 'available': available, 'warnings': warnings,
            'fetched_at': now(), 'engine': 'MXD embedded live layers'}


def fetch_from_mxd(arcpy, request, job):
    ids = feeder_ids(request['ids'])
    chosen = [layer for layer in LAYERS if layer[0] in request['layers']]
    if not chosen or len(chosen) != len(set(request['layers'])):
        raise ValueError('Select valid network layers.')
    document, layers = mxd_layers(arcpy, request['source'])
    missing = [label for key, label, view, shape in chosen if key not in layers]
    if missing:
        raise ValueError('Missing selected layers in the MXD: ' + ', '.join(missing))
    arcpy.CreateFileGDB_management(job, 'snapshot.gdb')
    geodatabase = os.path.join(job, 'snapshot.gdb')
    manifest = {'version': '0.1.6', 'started_at': now(), 'ids': ids, 'layers': [],
                'feeders': request.get('feeders', []), 'selection': request['selection'],
                'scope_summary': request.get('scope_summary'),
                'engine': 'MXD embedded live layers',
                'note': 'Layers are read in sequence through the saved MXD connection.'}
    expression = 'FeederID IN (' + ','.join(str(value) for value in ids) + ')'
    types = {'SmallInteger': 'SHORT', 'Integer': 'LONG', 'OID': 'LONG', 'Single': 'FLOAT',
             'Double': 'DOUBLE', 'String': 'TEXT', 'Date': 'DATE', 'GUID': 'GUID', 'GlobalID': 'GUID'}
    for key, label, view, geometry_type in chosen:
        status('Fetching live MXD layer: ' + label)
        started = now()
        layer = layers[key]
        with registered_mxd_layer(arcpy, layer, expression) as source:
            description = arcpy.Describe(source)
            arcpy.CreateFeatureclass_management(geodatabase, key, geometry_type,
                                               has_m='ENABLED' if getattr(description, 'hasM', False) else 'DISABLED',
                                               has_z='ENABLED' if getattr(description, 'hasZ', False) else 'DISABLED',
                                               spatial_reference=description.spatialReference)
            target = os.path.join(geodatabase, key)
            fields = [f for f in described_fields(description) if f.type not in ('Geometry', 'Blob', 'Raster')]
            source_fields = []
            target_fields = []
            used = set(f.name.lower() for f in arcpy.ListFields(target))
            field_mapping = []
            for field in fields:
                if field.type not in types:
                    raise ValueError('Unsupported field type: ' + field.name + ' (' + field.type + ')')
                target_name = field.name
                while target_name.lower() in used:
                    target_name = 'Source_' + target_name
                used.add(target_name.lower())
                options = {'field_is_nullable': 'NULLABLE'}
                if field.type == 'String':
                    options['field_length'] = max(1, field.length)
                arcpy.AddField_management(target, target_name, types[field.type], **options)
                source_fields.append(field.name)
                target_fields.append(target_name)
                field_mapping.append({'source': field.name, 'snapshot': target_name})
            if 'FeederID' not in source_fields:
                raise ValueError('FeederID is missing from ' + label)
            feeder_index = source_fields.index('FeederID')
            expected = collections.Counter()
            sample = []
            total = 0
            # Stream each record independently so a nonunique query-layer OID cannot
            # collapse repeated pole, transformer or conductor association records.
            with arcpy.da.SearchCursor(source, source_fields + ['SHAPE@']) as source_cursor:
                with arcpy.da.InsertCursor(target, target_fields + ['SHAPE@']) as destination_cursor:
                    for row in source_cursor:
                        identity = int(row[feeder_index])
                        if identity not in ids:
                            raise RuntimeError('The source returned a feeder outside the requested selection.')
                        destination_cursor.insertRow(row)
                        expected[identity] += 1
                        total += 1
                        if len(sample) < 50:
                            sample.append([serialize(value) for value in row[:-1]])
                        if total % 10000 == 0:
                            status(label + ': ' + str(total) + ' records fetched')
            copied = int(arcpy.GetCount_management(target).getOutput(0))
            if copied != total:
                raise RuntimeError('Stored row count does not match the fetched records for ' + label)
            actual = collections.Counter()
            with arcpy.da.SearchCursor(target, [target_fields[feeder_index]]) as cursor:
                for row in cursor:
                    actual[int(row[0])] += 1
            if actual != expected:
                raise RuntimeError('Stored per-feeder counts differ from fetched records for ' + label)
            manifest['layers'].append({'key': key, 'label': label, 'rows': total,
                                       'counts': dict((str(i), expected.get(i, 0)) for i in ids),
                                       'started_at': started, 'finished_at': now(),
                                       'fields': target_fields, 'sample': sample,
                                       'source_field_mapping': field_mapping})
    manifest['finished_at'] = now()
    write_json(os.path.join(job, 'manifest.json'), manifest)
    return {'snapshot': job, 'manifest': manifest}


def catalog(arcpy, request):
    if request['source'].lower().endswith('.mxd') and not request.get('connection', '').strip():
        return catalog_from_mxd(arcpy, request)
    connection, document = database_source(arcpy, request)
    db = arcpy.ArcSDESQLExecute(connection)
    feeders = {}
    available = []
    warnings = []
    for key, label, view, shape in LAYERS:
        status('Reading feeder catalogue from ' + label)
        try:
            columns = 'FeederID'
            if key in ('transformers', 'ht_lines', 'lt_lines', 'drop_lines'):
                columns += ', FeederCode, FeederName'
            elif key in ('ht_poles', 'lt_poles'):
                columns += ', Feeder'
            rows = sql_rows(db, 'SELECT DISTINCT ' + columns + ' FROM dbo.' + view + ' WHERE FeederID IS NOT NULL')
            for row in rows:
                identity = int(row[0])
                item = feeders.setdefault(identity, {'id': identity, 'codes': set(), 'names': set()})
                if len(row) == 3:
                    item['codes'].add(clean(row[1]))
                    item['names'].add(clean(row[2]))
                elif len(row) == 2:
                    item['names'].add(clean(row[1]))
            available.append(key)
        except Exception as error:
            warnings.append(label + ': ' + string_type(error))
    if not available:
        raise RuntimeError('No network views could be read. Check VPN, internet, saved connection and ArcGIS licence.\n' + '\n'.join(warnings))
    for item in feeders.values():
        item['codes'] = sorted(v for v in item['codes'] if v)
        item['names'] = sorted(v for v in item['names'] if v)
    return {'feeders': list(feeders.values()), 'available': available, 'warnings': warnings, 'fetched_at': now()}


def serialize(value):
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    return value


def fetch(arcpy, request, job):
    if request['source'].lower().endswith('.mxd') and not request.get('connection', '').strip():
        return fetch_from_mxd(arcpy, request, job)
    ids = feeder_ids(request['ids'])
    chosen = [layer for layer in LAYERS if layer[0] in request['layers']]
    if not chosen or len(chosen) != len(set(request['layers'])):
        raise ValueError('Select valid network layers.')
    connection, document = database_source(arcpy, request)
    db = arcpy.ArcSDESQLExecute(connection)
    geodatabase = os.path.join(job, 'snapshot.gdb')
    arcpy.CreateFileGDB_management(job, 'snapshot.gdb')
    manifest = {'version': '0.1.6', 'started_at': now(), 'ids': ids, 'layers': [],
                'feeders': request.get('feeders', []), 'selection': request['selection'],
                'scope_summary': request.get('scope_summary'),
                'note': 'Each layer is fetched separately. This is not a transactionally consistent database snapshot.'}
    where = 'FeederID IN (' + ','.join(str(value) for value in ids) + ')'
    for key, label, view, geometry_type in chosen:
        status('Fetching ' + label)
        started = now()
        # A generated row identifier preserves repeated asset associations and conductor rows.
        # Saved MXD definition queries and selections are not used for database reads.
        query = 'SELECT CAST(ROW_NUMBER() OVER (ORDER BY v.FeederID) AS int) AS PilotOID, v.* FROM dbo.' + view + ' v WHERE ' + where
        target = os.path.join(geodatabase, key)
        layer_name = 'pilot_' + uuid.uuid4().hex[:12]
        layer = None
        try:
            grouped = sql_rows(db, 'SELECT FeederID, COUNT_BIG(*) FROM dbo.' + view + ' WHERE ' + where + ' GROUP BY FeederID')
            counts = dict((int(r[0]), int(r[1])) for r in grouped)
            expected = sum(counts.values())
            if expected > 2147483647:
                raise ValueError('Selection exceeds the supported row count. Select a smaller area.')
            if expected:
                layer = arcpy.MakeQueryLayer_management(connection, layer_name, query, 'PilotOID', geometry_type).getOutput(0)
            else:
                # Discover geometry metadata from a populated row for an empty selection.
                template_query = 'SELECT TOP 1 CAST(1 AS int) AS PilotOID, v.* FROM dbo.' + view + ' v WHERE Shape IS NOT NULL'
                template = arcpy.MakeQueryLayer_management(connection, layer_name, template_query, 'PilotOID', geometry_type).getOutput(0)
                layer = template
                arcpy.SelectLayerByAttribute_management(layer, 'NEW_SELECTION', '1 = 0')
            arcpy.CopyFeatures_management(layer, target)
            copied = int(arcpy.GetCount_management(target).getOutput(0))
            if copied != expected:
                raise RuntimeError('Row count changed during fetch or rows were omitted. Expected {0}, received {1}. Fetch again.'.format(expected, copied))
            actual = collections.Counter()
            with arcpy.da.SearchCursor(target, ['FeederID']) as cursor:
                for row in cursor:
                    actual[int(row[0])] += 1
            if dict(actual) != counts:
                raise RuntimeError('Per-feeder counts changed during fetch. Fetch again.')
            fields = [f for f in arcpy.ListFields(target) if f.type not in ('Geometry', 'Blob', 'Raster')]
            sample = []
            with arcpy.da.SearchCursor(target, [f.name for f in fields]) as cursor:
                for index, row in enumerate(cursor):
                    if index == 50:
                        break
                    sample.append([serialize(value) for value in row])
            record = {'key': key, 'label': label, 'rows': copied, 'counts': dict((str(i), counts.get(i, 0)) for i in ids),
                      'started_at': started, 'finished_at': now(), 'fields': [f.name for f in fields], 'sample': sample}
            manifest['layers'].append(record)
        finally:
            if layer is not None:
                arcpy.Delete_management(layer)
    manifest['finished_at'] = now()
    write_json(os.path.join(job, 'manifest.json'), manifest)
    return {'snapshot': job, 'manifest': manifest}


def write_hierarchy_summary(path, manifest):
    columns = ['Export scope', 'Circle', 'Division', 'Subdivision', 'Grid', 'Grid code',
               'Feeder ID', 'Feeder code', 'Feeder name', 'Layer', 'Records', 'Status']
    records = [columns]
    scope = manifest.get('selection', {}).get('export_scope', 'Selected feeders')
    feeders = dict((int(row['id']), row) for row in manifest.get('feeders', []))
    for layer in manifest['layers']:
        for identity, count in sorted(layer['counts'].items(), key=lambda pair: int(pair[0])):
            feeder = feeders.get(int(identity), {})
            records.append([scope, feeder.get('circle'), feeder.get('division'), feeder.get('subdivision'),
                            feeder.get('grid', feeder.get('substation')), feeder.get('grid_code'), identity,
                            ', '.join(feeder.get('codes', [])), ', '.join(feeder.get('names', [])),
                            layer['label'], count, 'Fetched' if count else 'No records in this layer'])
    coverage = manifest.get('scope_summary') or {}
    for row in coverage.get('unlinked_feeders', []):
        records.append([scope, row.get('circle'), row.get('division'), row.get('subdivision'),
                        row.get('substation'), row.get('grid_code'), '', row.get('code'), row.get('name'),
                        '', '', 'Workbook code not linked to a live feeder'])
    # Always-quoted CSV preserves commas, quotes, newlines and Unicode on Python 2/3.
    with io.open(path, 'w', encoding='utf-8-sig', newline='') as handle:
        for row in records:
            cells = ['"' + clean(value).replace('"', '""') + '"' for value in row]
            handle.write(','.join(cells) + '\r\n')


def export(arcpy, request, job):
    snapshot = request['snapshot']
    with io.open(os.path.join(snapshot, 'manifest.json'), encoding='utf-8') as handle:
        manifest = json.load(handle)
    output = os.path.abspath(request['output'])
    if os.path.exists(output):
        raise ValueError('The output file already exists. Choose a new filename.')
    if not os.path.isdir(os.path.dirname(output)):
        raise ValueError('The output folder does not exist.')
    staging = os.path.join(job, 'shapefiles')
    os.mkdir(staging)
    mappings = {}
    for entry in manifest['layers']:
        key = entry['key']
        status('Exporting ' + entry['label'])
        source = os.path.join(snapshot, 'snapshot.gdb', key)
        fields = [f for f in arcpy.ListFields(source) if f.type not in ('OID', 'Geometry', 'Blob', 'Raster') and f.name.lower() not in ('pilotoid', 'shape_length', 'shape_area')]
        field_mappings = arcpy.FieldMappings()
        used = set()
        mappings[key] = []
        for field in fields:
            stem = ''.join(c if c.isalnum() else '_' for c in field.name)[:10] or 'Field'
            if stem[0].isdigit():
                stem = 'F' + stem[:9]
            name = stem
            suffix = 1
            while name.lower() in used:
                tail = str(suffix)
                name = stem[:10-len(tail)] + tail
                suffix += 1
            used.add(name.lower())
            mapping = arcpy.FieldMap()
            mapping.addInputField(source, field.name)
            outfield = mapping.outputField
            outfield.name = name
            outfield.aliasName = name
            mapping.outputField = outfield
            field_mappings.addFieldMap(mapping)
            mappings[key].append({'source': field.name, 'shapefile': name, 'type': field.type})
        arcpy.FeatureClassToFeatureClass_conversion(source, staging, key + '.shp', '', field_mappings)
        count = int(arcpy.GetCount_management(os.path.join(staging, key + '.shp')).getOutput(0))
        if count != entry['rows']:
            raise RuntimeError('Export count mismatch for ' + entry['label'])
    manifest = dict(manifest)
    manifest['exported_at'] = now()
    manifest['field_mapping'] = mappings
    manifest['shapefile_notes'] = 'Shapefile field names are limited to 10 characters. Null, Unicode, numeric and date/time representation follows ArcGIS shapefile conversion rules. The local geodatabase snapshot retains the fetched fields.'
    write_json(os.path.join(staging, 'manifest.json'), manifest)
    write_hierarchy_summary(os.path.join(staging, 'hierarchy_summary.csv'), manifest)
    # Build fully before publishing. Refuse replacement even if another export wins a race.
    descriptor, temporary = tempfile.mkstemp(prefix='.disco_export_', suffix='.zip', dir=os.path.dirname(output))
    os.close(descriptor)
    try:
        with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            for filename in sorted(os.listdir(staging)):
                if not filename.endswith('.lock'):
                    archive.write(os.path.join(staging, filename), filename)
        if os.name == 'nt':
            os.rename(temporary, output)
        else:
            os.link(temporary, output)
            os.remove(temporary)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return {'output': output, 'layers': len(manifest['layers']), 'rows': sum(e['rows'] for e in manifest['layers']),
            'unlinked_count': len((manifest.get('scope_summary') or {}).get('unlinked_feeder_codes', []))}


def main():
    request_path, result_path = sys.argv[1:3]
    job = os.path.dirname(request_path)
    try:
        with io.open(request_path, encoding='utf-8') as handle:
            request = json.load(handle)
        status('Loading ArcGIS runtime')
        import arcpy
        if arcpy.ProductInfo() in ('NotInitialized', 'Unavailable'):
            raise RuntimeError('ArcGIS Desktop licence could not be initialized.')
        arcpy.env.overwriteOutput = False
        action = request['action']
        if action == 'catalog':
            value = catalog(arcpy, request)
        elif action == 'fetch':
            value = fetch(arcpy, request, job)
        elif action == 'export':
            value = export(arcpy, request, job)
        else:
            raise ValueError('Unknown operation.')
        write_json(result_path, {'ok': True, 'data': value})
    except Exception as error:
        original_traceback = traceback.format_exc()
        try:
            details = arcpy.GetMessages(2)
        except Exception:
            details = ''
        write_json(result_path, {'ok': False, 'error': string_type(error), 'details': details, 'traceback': original_traceback})
        return 1
    return 0

if __name__ == '__main__':
    sys.exit(main())
