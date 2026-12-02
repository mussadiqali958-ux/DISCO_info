# DISCO Pilot 0.1.4 test coverage

The earlier v0.1.2 tests ran on Linux with CPython 2.7 and Python 3, a Tk display, and simulated ArcPy records. Windows CreateProcess behaviour was missing from that validation. The reported environment error exposed that gap.

## Fixes verified by the expanded suite

- Worker processes inherit the operating system environment. A custom dictionary containing Unicode environment entries caused Windows Python 2.7 to reject the launch.
- Worker stdin, stdout and stderr have explicit handles for pythonw launches.
- JSON text writers convert ASCII byte results into Unicode for Python 2.7 io.open streams.
- Fetch and Export stay in a fixed footer. The selection and preview pages scroll.
- Saved source queries and selections are cleared on the in-memory MXD before applying the requested feeder selection.

## Coverage

| Area | Cases exercised |
| --- | --- |
| Launch | Normal Python, pythonw-to-python worker choice, inherited environment, hidden-worker flags, redirected handles and visible launch failures |
| Selection | ID/code/name search, repeated names with distinct IDs, leading-zero codes, invalid IDs and empty layer selection |
| Hierarchy | Exact code mapping, explicit ID fallback, conflicting assignments, and exclusion of workbook serial numbers from server ID matching |
| Fetch/export combinations | Every non-empty subset of seven layers, tested against single-feeder, multiple-feeder and empty-result selections, giving 381 simulated fetch/export cases per suite run |
| Record preservation | Repeated query-layer IDs, shared association rows and copied per-feeder counts |
| Failures | Broken layers, missing source file, invalid layer key, count mismatches and selection changes before export |
| Output | Record preview, ZIP manifest, selected-layer contents, shortened field mappings and existing-output refusal |
| Interface | 800x550 windows, three Tk scaling values, mouse-wheel scrolling, fixed action buttons and displayed callback errors |
| Python compatibility | ASCII settings, Unicode records, worker request/result JSON and actual CPython 2.7 execution |

The suite contains 31 unittest tests. The combination test performs 381 fetch/export cases inside one test. Simulated ArcPy adapters supply test records and simulate geometry conversion.

## MXD field-resolution regression

The v0.1.3 live run reached ListFields and failed because the MXD display-layer name was resolved as a dataset. The new path registers a temporary geoprocessing layer, reads fields through Describe, and uses the registered name for source cursors. The regression adapter rejects direct mapping-layer field and cursor calls. Tests verify successful retrieval, the featureClass metadata fallback, and temporary-layer cleanup after a failure.

## Native Windows results

Passed on Windows Server 2025 with x86 Python 2.7.18, through both python.exe and pythonw.exe. Each run passed 31 tests, including the 381 simulated fetch/export selection cases and the mapping-layer field lookup regression.

The Linux CPython 2.7.18 and Python 3 runs also passed all 31 tests.

[Successful native Windows run](https://github.com/mussadiqali958-ux/DISCO_info/actions/runs/46906064020)

The ArcPy backend in these tests is simulated. The actual ArcGIS/server connection remains a live validation requirement.

## Validation still requiring the user's environment

- ArcGIS Desktop 10.8 licence and actual ArcPy/SQL Server client behaviour.
- VPN access, live database authentication, disconnections and server permissions.
- Real geometry, coordinate systems, shapefile attributes and source-view schema differences.
- Large circle/division downloads, disk capacity and concurrent live uploads.
- Site-specific connection failures and the Windows PowerShell launcher with the installed ArcGIS runtime.

These checks require the real server and ArcGIS installation. The automated suite establishes the coverage listed above. Further failures should be recorded as additional regression cases.
