# Run the suite through native pythonw while preserving its absent console handles.
from __future__ import unicode_literals
import io
import json
import os
import sys
import unittest

if __name__ == '__main__':
    log_path, result_path = sys.argv[1:3]
    with open(log_path, 'w') as log:
        sys.stdout = log
        sys.stderr = log
        suite = unittest.defaultTestLoader.discover(os.path.dirname(os.path.abspath(__file__)))
        result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
        value = {'python': sys.version, 'platform': sys.platform, 'executable': sys.executable,
                 'tests': result.testsRun, 'failures': len(result.failures), 'errors': len(result.errors),
                 'successful': result.wasSuccessful()}
        with io.open(result_path, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps(value, ensure_ascii=True).decode('ascii'))
    sys.exit(0 if result.wasSuccessful() else 1)
