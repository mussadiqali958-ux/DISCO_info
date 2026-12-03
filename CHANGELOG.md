# Changes

## 0.1.6

- Added explicit whole-circle, division, subdivision, grid and single/multiple feeder export scopes.
- Added a searchable feeder ID/name/code dropdown with explicit workbook IDs and live catalogue updates.
- Automatically select every mapped feeder within the chosen named area, ignoring lower filters.
- Added one-click live catalogue refresh, fetch and ZIP export.
- Included complete hierarchy and per-layer feeder counts in hierarchy_summary.csv.
- Reported workbook codes that could not be linked to live feeders without claiming zero records.
- Added 15 regressions for grouped scope, duplicate names, dropdown IDs, coverage and the complete GUI workflow.

## 0.1.5

- Added the dated feeder sheet, hierarchy codes and a selectable primary source.
- Populated Circle > Division > Subdivision > Grid dropdowns before connection.
- Preserved hierarchy choices when live feeders load and included grid codes in choices.
- Added explicit ID/code bridges, compatible missing-grid supplementation and provenance.
- Updated bundled feeder references from the latest supplied workbook.
- Added hierarchy and interface regression tests.

## 0.1.4

- Registered MXD query layers with geoprocessing before metadata and cursor access.
- Replaced mapping-layer ListFields calls with Describe field metadata, including the featureClass metadata fallback.
- Added a regression adapter that reproduces the reported mapping-layer lookup failure.
- Verified temporary-layer cleanup when metadata processing fails.
- Included exit codes in errors when a worker ends before producing its result.

## 0.1.3

- Removed the custom subprocess environment that Windows Python 2.7 rejects when it contains Unicode values.
- Redirected and closed worker stdin to support GUI launches with absent console handles.
- Logged worker launch failures in the visible status and operation log.
- Added the Windows launch regression and 381 layer/feeder selection cases.
- Added native Windows x86 Python 2.7.18 CI for console and pythonw execution.

## 0.1.2

- Fixed Python 2.7 Unicode text writes for settings, job requests, worker results and export manifests.
- Fixed startup error text writes and preserved the original worker traceback when ArcPy initialisation fails.
- Added regressions for ASCII settings and Unicode records.
- Ran all 24 tests under CPython 2.7.18 and Python 3, including the simulated GUI/worker/export flow.

## 0.1.1

- Fixed off-screen controls with a persistent Fetch/Export bar and scrollable selection and preview pages.
- Added screen-aware sizing, responsive hierarchy controls and debounced search.
- Added direct reads through MXD embedded live layers, including queries with repeated identifier values.
- Added direct ID fetching before catalogue loading.
- Switched background workers to python.exe when the GUI starts through pythonw.exe.
- Added immediate progress, visible callback errors and automatic error-log display.
- Added actual Tk GUI and worker-subprocess integration tests using simulated ArcPy records.

## 0.1.0

- Added a Windows launcher and standalone English desktop interface.
- Added live feeder discovery, ID/code/name searches, duplicate-name results, hierarchy filters and a multiple-feeder selection.
- Added local workbook import with source sheet and row provenance. The downloadable package includes the pre-extracted reference data.
- Added seven-layer selection, live fetch into a local geodatabase and first-50-record previews.
- Added combined-per-layer shapefile exports delivered in one ZIP with a manifest.
- Added per-feeder count validation, field-name mapping, operation logs and cancellation.
- Recorded subsequent monitoring, QC, KML and line-loss work as workflows to approve separately.

Live ArcGIS/VPN validation is pending on the user's Windows PC.
