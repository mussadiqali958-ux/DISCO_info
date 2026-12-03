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


HIERARCHY_LABELS = {'circle': 'Circle', 'division': 'Division', 'subdivision': 'Subdivision', 'substation': 'Grid'}
DEFAULT_HIERARCHY_SOURCE = 'Fesco feeders 21012026'


def hierarchy_sources(hierarchy):
    return sorted(set(row.get('source', '') for row in hierarchy if any(row.get(key) for key in HIERARCHY)))


def hierarchy_token(value):
    return re.sub(r'[\W_]+', '', clean(value).lower(), flags=re.UNICODE)


def hierarchy_reference(hierarchy, primary_sheet):
    primary = [row for row in hierarchy if row.get('source') == primary_sheet]
    if not primary:
        return [row for row in hierarchy if row.get('source') == 'FID'] or hierarchy
    by_code = {}
    for row in hierarchy:
        if row.get('code') and row.get('source') != primary_sheet:
            by_code.setdefault(clean(row['code']).lower(), []).append(row)
    grid_names = {}
    for row in primary:
        if row.get('grid_code') and row.get('substation'):
            grid_names.setdefault(clean(row['grid_code']), set()).add(row['substation'])
    result = []
    for original in primary:
        row = dict(original)
        if not all(row.get(key) for key in HIERARCHY):
            compatible = [other for other in by_code.get(clean(row.get('code')).lower(), [])
                          if all(not row.get(key) or not other.get(key) or hierarchy_token(row[key]) == hierarchy_token(other[key]) for key in HIERARCHY)]
            for source in ('FID', 'Feeders List', 'Feeders Length'):
                choices = [other for other in compatible if other.get('source') == source and all(not row.get(key) or not other.get(key) or hierarchy_token(row[key]) == hierarchy_token(other[key]) for key in HIERARCHY)]
                if not choices:
                    continue
                filled = []
                for key in HIERARCHY + ['circle_code', 'division_code', 'subdivision_code', 'grid_code']:
                    values = set(clean(other.get(key)) for other in choices if other.get(key))
                    if not row.get(key) and len(values) == 1:
                        row[key] = next(iter(values))
                        filled.append(key)
                if filled:
                    row.setdefault('filled_from', []).append(source)
                    row.setdefault('filled_fields', []).extend(filled)
        names = grid_names.get(clean(row.get('grid_code')), set())
        if row.get('filled_fields') and 'substation' in row['filled_fields'] and len(names) == 1:
            row['substation'] = next(iter(names))
        result.append(row)
    return result


def hierarchy_name_index(reference):
    index = {}
    for row in reference:
        parents = []
        for key in HIERARCHY:
            value = clean(row.get(key))
            token = hierarchy_token(value)
            if value:
                index.setdefault((key, tuple(parents), token), set()).add(value)
            parents.append(token)
    return index


def canonical_hierarchy(item, index):
    parents = []
    for key in HIERARCHY:
        token = hierarchy_token(item.get(key))
        names = index.get((key, tuple(parents), token), set())
        if len(names) == 1:
            item[key] = next(iter(names))
        parents.append(token)


def build_catalog(live_rows, hierarchy, primary_sheet=DEFAULT_HIERARCHY_SOURCE):
    reference = hierarchy_reference(hierarchy, primary_sheet)
    name_index = hierarchy_name_index(reference)
    if any(row.get('source') == primary_sheet for row in hierarchy):
        hierarchy = [row for row in hierarchy if row.get('source') != primary_sheet] + reference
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
        primary = [row for row in candidates if row.get('source') == primary_sheet]
        basis = 'Feeder code'
        if not primary:
            # Explicit server IDs can bridge old/new feeder codes. Serial numbers
            # and similar names are excluded from identity matching.
            identified = by_id.get(str(item['id']), [])
            for row in identified:
                candidates.append(row)
                candidates.extend(by_code.get(clean(row.get('code')).lower(), []))
            primary = [row for row in candidates if row.get('source') == primary_sheet]
            if primary:
                basis = 'Explicit feeder ID/code mapping'
        chosen = primary
        if not chosen:
            full = [row for row in candidates if all(row.get(key) for key in HIERARCHY)]
            chosen = [row for row in full if row.get('source') == 'FID'] or full
            if chosen:
                basis = 'Fallback workbook mapping'
        assignments = set(tuple(clean(row.get(key)) for key in HIERARCHY) for row in chosen)
        item['mapping'] = 'Unmapped'
        if len(assignments) == 1:
            item.update(dict(zip(HIERARCHY, next(iter(assignments)))))
            item['mapping'] = 'Matched' if all(item.get(key) for key in HIERARCHY) else 'Partial hierarchy'
            for key in ('circle_code', 'division_code', 'subdivision_code', 'grid_code'):
                values = set(clean(row.get(key)) for row in chosen if row.get(key))
                item[key] = next(iter(values)) if len(values) == 1 else ''
        elif len(assignments) > 1:
            item['mapping'] = 'Conflict - review hierarchy'
        for key in HIERARCHY:
            item.setdefault(key, '')
        canonical_hierarchy(item, name_index)
        item['grid'] = item['substation']
        item['mapping_basis'] = basis if chosen else ''
        item['mapping_sources'] = sorted(set(row.get('source', '') for row in chosen))
        item['hierarchy_codes'] = sorted(set(clean(row.get('code')) for row in chosen if row.get('code')))
        item['hierarchy_source'] = primary_sheet
        item['hierarchy_filled_from'] = sorted(set(source for row in chosen for source in row.get('filled_from', [])))
        item['hierarchy_filled_fields'] = sorted(set(key for row in chosen for key in row.get('filled_fields', [])))
        result.append(item)
    return sorted(result, key=lambda row: row['id'])


def hierarchy_option(row, key):
    value = clean(row.get(key))
    if key == 'substation' and value and row.get('grid_code'):
        return value + ' [' + clean(row['grid_code']) + ']'
    return value


def hierarchy_value_matches(row, key, value):
    return value == clean(row.get(key)) or value == hierarchy_option(row, key)


def filter_catalog(rows, query='', levels=None, mode='All'):
    query = clean(query).lower()
    levels = levels or {}
    result = []
    for row in rows:
        if any(value and not hierarchy_value_matches(row, key, value) for key, value in levels.items()):
            continue
        tokens = {'ID': [str(row['id'])], 'Code': row.get('codes', []), 'Name': row.get('names', [])}
        values = tokens.get(mode, tokens['ID'] + tokens['Code'] + tokens['Name'])
        if not query or any(query in clean(value).lower() for value in values):
            result.append(row)
    return result


GROUP_SCOPES = {'Whole circle': 'circle', 'Whole division': 'division',
                'Whole subdivision': 'subdivision', 'Whole grid': 'substation'}
EXPORT_SCOPES = ['Selected feeders', 'Single feeder', 'Whole circle', 'Whole division',
                 'Whole subdivision', 'Whole grid']


def group_export_selection(catalog, reference, scope, levels):
    if scope not in GROUP_SCOPES:
        raise ValueError('Choose a valid whole-area export scope.')
    level = GROUP_SCOPES[scope]
    keys = HIERARCHY[:HIERARCHY.index(level) + 1]
    if not levels.get(level) or levels[level] == 'All':
        raise ValueError('Choose a ' + HIERARCHY_LABELS[level].lower() + ' name.')
    selected = dict((key, levels[key]) for key in keys if levels.get(key) and levels[key] != 'All')
    candidates = reference + catalog
    paths = set(tuple(hierarchy_option(row, key) for key in keys) for row in candidates
                if all(row.get(key) for key in keys)
                and all(hierarchy_value_matches(row, key, value) for key, value in selected.items()))
    if len(paths) > 1:
        raise ValueError('This name occurs in more than one hierarchy branch. Choose its parent names as well.')
    if not paths:
        raise ValueError('The selected hierarchy branch has no reference records.')
    filters = dict(zip(keys, next(iter(paths))))
    feeders = filter_catalog(catalog, levels=filters)
    expected = [row for row in reference if row.get('code')
                and all(hierarchy_value_matches(row, key, value) for key, value in filters.items())]
    linked = set()
    for feeder in feeders:
        linked.update(clean(code) for code in feeder.get('codes', []))
        linked.update(clean(code) for code in feeder.get('hierarchy_codes', []))
    missing = dict((clean(row['code']), row) for row in expected if clean(row['code']) not in linked)
    summary = {'scope': scope, 'hierarchy': filters, 'matched_live_feeders': len(feeders),
               'reference_feeder_codes': sorted(set(clean(row['code']) for row in expected)),
               'unlinked_feeder_codes': sorted(missing),
               'unlinked_feeders': [missing[code] for code in sorted(missing)]}
    return feeders, summary


def reference_feeders(hierarchy, primary_sheet=DEFAULT_HIERARCHY_SOURCE):
    known = {}
    for row in hierarchy:
        value = clean(row.get('id'))
        if not value.isdigit() or int(value) <= 0:
            continue
        item = known.setdefault(int(value), {'id': int(value), 'codes': [], 'names': []})
        if row.get('code'):
            item['codes'].append(clean(row['code']))
        if row.get('name'):
            item['names'].append(clean(row['name']))
    return build_catalog(list(known.values()), hierarchy, primary_sheet)
