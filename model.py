from __future__ import unicode_literals
import re

LAYERS = [
    ('ht_poles', 'HT Poles', 'V_HTPoles', 'POINT'),
    ('ht_lines', 'HT Lines', 'V_Sec_Primary', 'POLYLINE'),
    ('transformers', 'Transformers', 'V_FeederTransformers', 'POINT'),
    ('lt_poles', 'LT Poles', 'V_LTPoles', 'POINT'),
    ('lt_lines', 'LT Lines', 'V_Sec_Secondary', 'POLYLINE'),
    ('consumers', 'Consumers', 'V_LTConsumerMeter', 'POINT'),
    ('drop_lines', 'Consumer Drop Lines', 'V_Sec_DropLine', 'POLYLINE')
]
HIERARCHY = ['circle', 'division', 'subdivision', 'substation']
try:
    string_type = unicode
except NameError:
    string_type = str


def clean(value):
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return string_type(value).strip()


def feeder_ids(values):
    result = set()
    for value in values:
        value = clean(value)
        if not re.match(r'^\d+$', value):
            raise ValueError('Feeder IDs must be positive whole numbers.')
        number = int(value)
        if number <= 0:
            raise ValueError('Feeder IDs must be positive whole numbers.')
        result.add(number)
    if not result:
        raise ValueError('Select at least one feeder.')
    return sorted(result)


def build_catalog(live_rows, hierarchy):
    by_code = {}
    by_id = {}
    for row in hierarchy:
        if row.get('id'):
            by_id.setdefault(clean(row['id']), []).append(row)
        if row.get('code'):
            by_code.setdefault(clean(row['code']).lower(), []).append(row)
    result = []
    for live in live_rows:
        item = dict(live)
        item['id'] = int(item['id'])
        item['codes'] = sorted(set(clean(v) for v in item.get('codes', []) if clean(v)))
        item['names'] = sorted(set(clean(v) for v in item.get('names', []) if clean(v)))
        candidates = []
        for code in item['codes']:
            candidates.extend(by_code.get(code.lower(), []))
        # The workbook serial column is deliberately excluded from ID matching.
        if not candidates:
            candidates = by_id.get(str(item['id']), [])
        full = [r for r in candidates if all(r.get(k) for k in HIERARCHY)]
        preferred = [r for r in full if r.get('source') == 'FID']
        full = preferred or full
        assignments = set(tuple(clean(r.get(k)) for k in HIERARCHY) for r in full)
        item['mapping'] = 'Unmapped'
        if len(assignments) == 1:
            item.update(dict(zip(HIERARCHY, next(iter(assignments)))))
            item['mapping'] = 'Matched'
        elif len(assignments) > 1:
            item['mapping'] = 'Conflict - review hierarchy'
        for key in HIERARCHY:
            item.setdefault(key, '')
        item['mapping_sources'] = sorted(set(r.get('source', '') for r in full))
        result.append(item)
    return sorted(result, key=lambda r: r['id'])


def filter_catalog(rows, query='', levels=None, mode='All'):
    query = clean(query).lower()
    levels = levels or {}
    result = []
    for row in rows:
        if any(value and row.get(key) != value for key, value in levels.items()):
            continue
        tokens = {'ID': [str(row['id'])], 'Code': row.get('codes', []), 'Name': row.get('names', [])}
        values = tokens.get(mode, tokens['ID'] + tokens['Code'] + tokens['Name'])
        if not query or any(query in clean(value).lower() for value in values):
            result.append(row)
    return result
