# Test-only ArcPy adapter. Enabled exclusively by the GUI regression test's PYTHONPATH.
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from test_pilot import MXDArcPy, FakeMap, FakeMappings
_instance = MXDArcPy()
for _name in dir(_instance):
    if not _name.startswith('_'):
        globals()[_name] = getattr(_instance, _name)
FieldMap = FakeMap
FieldMappings = FakeMappings
