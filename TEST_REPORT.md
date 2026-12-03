# DISCO Pilot 0.1.6 test coverage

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

The suite contains 55 unittest tests. The combination test performs 381 fetch/export cases inside one test. Simulated ArcPy adapters supply test records and simulate geometry conversion.

## MXD field-resolution regression

The v0.1.3 live run reached ListFields and failed because the MXD display-layer name was resolved as a dataset. The new path registers a temporary geoprocessing layer, reads fields through Describe, and uses the registered name for source cursors. The regression adapter rejects direct mapping-layer field and cursor calls. Tests verify successful retrieval, the featureClass metadata fallback, and temporary-layer cleanup after a failure.

## Hierarchy update verification

The workbook importer was independently compared with openpyxl for all 4,772 extracted reference rows. The packaged reference data was checked against that import. The primary dated sheet contains 1,463 unique feeder codes. Six of its 13 missing grid names can be supplemented with compatible exact-code records. Seven remain incomplete.

New regressions cover primary-source precedence, source switching, hierarchy codes, explicit ID/code bridges, conservative grid supplementation, partial records, equal grid names with distinct codes, and offline hierarchy browsing with selection preservation after connection.

## Whole-area export verification

New tests exercise whole circle, division, subdivision and coded grid selection, complete descendant selection, unique-parent resolution, duplicate-name ambiguity, rejection of an unselected area, explicit workbook ID dropdown values, ID/code bridges and unlinked reference coverage. CSV tests cover hierarchy, per-layer counts, Unicode, commas and quotes.

Actual Tk tests exercise one-click whole-circle catalogue refresh, fetch and export across all seven layers; name-based division export; single-feeder dropdown selection with duplicate feeder names; unlinked-code reporting; and rejection of empty area selections. Fixed footer visibility is checked at three scale values in an 800x550 window.

## Execution results

Linux CPython 2.7.18 and Python 3 each passed all 55 tests with a real Tk display and simulated ArcPy. Each suite also performs the 381 layer/feeder selection combinations above. Windows Server 2025 with x86 CPython 2.7.18 also passed all 55 tests through both python.exe and pythonw.exe, with zero failures or errors.

[Successful native Windows run](https://github.com/mussadiqali958-ux/DISCO_info/actions/runs/47110311247)

The backend adapter supplies simulated records and geometry conversions. Actual ArcGIS/server access remains a live validation requirement.

## Validation still requiring the user's environment

- ArcGIS Desktop 10.8 licence and actual ArcPy/SQL Server client behaviour.
- VPN access, live database authentication, disconnections and server permissions.
- Real geometry, coordinate systems, shapefile attributes and source-view schema differences.
- Large circle/division downloads, disk capacity and concurrent live uploads.
- Site-specific connection failures and the Windows PowerShell launcher with the installed ArcGIS runtime.

These checks require the real server and ArcGIS installation. The automated suite establishes the coverage listed above. Further failures should be recorded as additional regression cases.
