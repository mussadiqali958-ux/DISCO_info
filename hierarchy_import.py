from __future__ import unicode_literals
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from model import clean

MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
SPECS = {
    'Fesco feeders 21012026': ({'circle': 0, 'circle_code': 1, 'division': 2, 'division_code': 3, 'subdivision': 4, 'subdivision_code': 5, 'substation': 6, 'grid_code': 7, 'name': 8, 'code': 9}, 'CIRCLE NAME'),
    'FID': ({'circle': 0, 'division': 1, 'subdivision': 2, 'substation': 3, 'code': 4, 'name': 5}, 'CircleName'),
    'Feeders List': ({'code': 1, 'name': 2, 'substation': 10, 'subdivision': 14, 'division': 16, 'circle': 18, 'circle_code': 17, 'division_code': 15, 'subdivision_code': 13, 'grid_code': 9}, 'Sr. #'),
    'Feeders Length': ({'id': 0, 'name': 1, 'code': 2, 'substation': 4, 'subdivision': 6, 'division': 8, 'circle': 10, 'circle_code': 11, 'division_code': 9, 'subdivision_code': 7, 'grid_code': 5}, 'Feeder ID'),
    'Consumers': ({'name': 0, 'code': 1, 'id': 2}, 'FeederName')
}


def column_number(reference):
    letters = re.match(r'[A-Z]+', reference).group(0)
    value = 0
    for letter in letters:
        value = value * 26 + ord(letter) - ord('A') + 1
    return value - 1


def import_workbook(path):
    result = []
    with zipfile.ZipFile(path) as archive:
        shared = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
            shared = [''.join(node.itertext()) if node.tag == MAIN + 't' else ''.join(t.text or '' for t in node.iter(MAIN + 't')) for node in root]
        workbook = ET.fromstring(archive.read('xl/workbook.xml'))
        relationships = ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
        paths = dict((node.attrib['Id'], node.attrib['Target']) for node in relationships)
        for sheet in workbook.find(MAIN + 'sheets'):
            name = sheet.attrib['name']
            if name not in SPECS:
                continue
            target = paths[sheet.attrib[REL + 'id']]
            target = target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/' + target)
            root = ET.fromstring(archive.read(target))
            mapping, expected_header = SPECS[name]
            checked = False
            for row in root.iter(MAIN + 'row'):
                values = {}
                for cell in row.findall(MAIN + 'c'):
                    kind = cell.attrib.get('t')
                    value_node = cell.find(MAIN + 'v')
                    value = value_node.text if value_node is not None else ''
                    if kind == 's':
                        value = shared[int(value)] if value else ''
                    elif kind == 'inlineStr':
                        value = ''.join(node.text or '' for node in cell.iter(MAIN + 't'))
                    elif kind == 'e':
                        value = ''
                    if kind not in ('s', 'inlineStr', 'e') and value:
                        try:
                            numeric = float(value)
                            if numeric.is_integer():
                                value = str(int(numeric))
                        except ValueError:
                            pass
                    values[column_number(cell.attrib['r'])] = clean(value)
                row_number = int(row.attrib.get('r', '0'))
                if row_number == 1:
                    if values.get(0, '').lower() != expected_header.lower():
                        raise ValueError('Unexpected columns in ' + name + '. Use the supplied FESCO Field Survey workbook format.')
                    checked = True
                    continue
                if not checked:
                    raise ValueError('Missing header in ' + name)
                item = dict((key, values.get(index, '')) for key, index in mapping.items())
                if not item.get('code') and not item.get('id'):
                    continue
                item.update(source=name, row=row_number)
                result.append(item)
    if not result:
        raise ValueError('No recognised feeder hierarchy sheets were found.')
    return result
