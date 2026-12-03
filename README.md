# DISCO Pilot 0.1.6

A local Windows application for FESCO live feeder selection, fetching and shapefile export. The interface runs outside ArcMap using the Python and licence installed with ArcGIS Desktop 10.8.

## Start

1. Download the repository ZIP from GitHub using **Code > Download ZIP**, or extract the supplied pilot ZIP.
2. Connect your VPN and internet.
3. Double-click **Start_DISCO.bat**. The launcher searches the standard ArcGIS Python installation. If prompted, select `C:\Python27\ArcGIS10.8\python.exe`, adjusting the version or installation drive as needed.
4. Browse to your existing `FESCO_Db.mxd` or saved FESCO `.sde` connection.
5. If the MXD refers to a connection path that has moved, choose your `.sde` file under **SDE override**. Find the saved connection through ArcCatalog's Database Connections. Its usual Windows folder is `%APPDATA%\ESRI\Desktop10.8\ArcCatalog`.
6. Use the bundled hierarchy or **Import hierarchy workbook** for a revised list.
7. Choose **Export scope** — **Whole circle**, **Whole division**, **Whole subdivision**, **Whole grid**, **Single feeder**, or **Selected feeders**.
8. For an area export, choose its name from the hierarchy dropdowns. Parent names resolve automatically when unique. If a name repeats across branches, select its parent first. Lower levels are disabled so they cannot accidentally narrow a whole-area export.
9. For feeder export, choose an ID/name/code from the feeder dropdown, or enter comma-separated IDs. **Single feeder** replaces the previous choice. **Selected feeders** supports a basket of multiple feeders.
10. Tick the layers you want, then click **Fetch & export ZIP**, choose a new filename and wait. Whole-area operations refresh the live feeder catalogue, select all mapped feeders in that area, fetch the chosen layers and export one ZIP automatically.
11. Alternatively, click **Fetch live data**, inspect **Fetched data**, and then **Export ZIP**. The fixed bottom controls remain visible while the page scrolls.


ArcMap can remain closed. A compatible ArcGIS Desktop licence and an authenticated database connection must be available. No additional Python packages are needed on the ArcMap PC. If Windows blocks the downloaded ZIP, use its Properties > Unblock option before extracting, where available. Follow your organisation's Windows execution settings if PowerShell script execution is centrally restricted.

## Selection and export behaviour

When you select an MXD, the app registers each embedded network layer as a temporary geoprocessing feature layer. It reads field metadata through Describe and data cursors through the registered layer name. Temporary layers are released after each read. It replaces the saved feeder filters in the in-memory document and clears feature selections. The file on disk is preserved. An explicit SDE connection or override uses the seven fixed `dbo.V_*` views through the saved database connection. All server access is read-only.

Each fetch creates a local file geodatabase snapshot. Each selected layer combines all selected feeder IDs. One export ZIP contains the selected shapefiles, their companion files, a JSON manifest and **hierarchy_summary.csv**. The CSV includes Circle, Division, Subdivision, Grid, grid code, feeder ID/code/name and per-layer counts for each feeder. Shapefiles support one geometry type per layer, so points and lines are delivered as separate layers inside the ZIP.

For MXD sources, rows are streamed into a new local feature class with its own unique row IDs. Source identifier fields, including a nonunique FeederID exposed as the query-layer OID, are retained as ordinary attributes. Repeated association records are preserved. Inserted row counts and per-feeder counts are validated against the fetched stream. SDE queries generate a unique row identifier and compare database counts with copied counts. Layers are fetched in sequence, and concurrent server changes can occur between reads. Export uses the completed stored fetch. Changing the selection requires a new fetch.

Shapefile field names have a 10-character limit. Nulls, Unicode text, numeric precision and date/time values follow ArcGIS conversion behaviour. `manifest.json` documents renamed fields. The geodatabase snapshot retains the fetched fields. The app preserves original associations and performs no automatic deduplication.

## Hierarchy supplied with this pilot

The application uses **Circle > Division > Subdivision > Grid > Feeder**. Grid is the UI label for the existing internal `substation` field. Grid choices include their supplied codes so identical grid names with different codes can be selected separately.

The download includes feeder reference columns extracted from the supplied **FESCO Field Survey(1).xlsx**. The default primary source is **Fesco feeders 21012026**, with 1,463 unique feeder codes. Use **Hierarchy source** to switch to another supplied list. The source list supplies branch names and hierarchy codes. Auxiliary sheets supply explicit server feeder ID/code links.

Hierarchy dropdowns are populated from the workbook before a live connection is made. Choose an export scope and hierarchy name. Whole-area fetching automatically refreshes live feeder identities. The feeder ID dropdown also contains explicit IDs from the workbook and updates with live results. Matching reference branches remain selected when live feeders load. Workbook serial numbers are never treated as feeder IDs.

Whole-area coverage shows workbook feeder codes that could not be linked to live feeder IDs. These are included in the CSV with a clear status and blank counts. They are not silently reported as zero-record feeders. A successful ZIP may therefore still have incomplete reference coverage; review the unlinked count and summary before treating it as a complete circle or division download.

The primary sheet has 13 missing grid names. Six can be supplemented by exact feeder-code matches with compatible parent branches in other supplied sheets. Seven remain marked as incomplete. Supplemented values retain source provenance. Similar names and workbook serial numbers are excluded from server ID matching. Codes, explicit ID/code bridges and provenance are included with exported feeder metadata.

Use **Import hierarchy** to load a revised workbook in the same format. Recognised sheets are Fesco feeders 21012026, FID, Feeders List, Feeders Length and Consumers. Source columns are checked before use. Importing or switching the reference source clears the selection and invalidates an older fetch.

Imported references in this version use `%LOCALAPPDATA%\DISCO Pilot\hierarchy_v2.json.gz`. The bundled update is used when that file is absent. This allows the new workbook to take effect while preserving older pilot reference files. Organisational reference records are delivered locally with the package and stay outside the GitHub source repository.

## Local files and logs

Settings, imported hierarchy, operation logs, job diagnostics and fetched snapshots are stored under `%LOCALAPPDATA%\DISCO Pilot`. Settings contain local file paths. The app uses the saved connection's authentication. Fetch snapshots remain available through **Open snapshot folder**. You can remove old job folders manually when the app is closed. The interface shows first-50 record samples and per-feeder counts. Full records are in the snapshot and export.

If an operation fails, the app shows the error and job folder. `result.json` contains the error details. `operations.log` records progress. Cancellation stops the worker, leaving diagnostic job files. Incomplete fetches are unavailable for export. Connection failures should be checked against VPN, saved connection, SQL Server client and Desktop licence availability.

## Approved pilot scope

This version implements selection, hierarchy filtering, live fetching, preview, ZIP export and operation logs. Monitoring, scheduled refresh, QC rules, KML templates and HT/LT line losses are planned subsequent workflows requiring the user's approval of their rules.

## Verification

Run `python -m unittest discover -s tests -v`. The suite includes actual Tk interface tests when a display is available and skips them on headless runs. GUI tests invoke the load, fetch and export buttons, whole-circle one-click refresh/fetch/export, division selection, feeder ID dropdown and unlinked coverage, launch worker subprocesses with a test-only ArcPy adapter, inspect previews and verify the resulting ZIP manifest. They cover 800x550 windows, multiple Tk scale values, mouse-wheel page scrolling, direct ID fetch, visible worker failures and pythonw launcher handling. Worker tests also cover embedded MXD connections, repeated IDs, empty results and source filters.

The suite contains 55 tests, including a loop over all 127 non-empty layer selections with single-feeder, multiple-feeder and empty-result scopes (381 fetch/export cases per run). Local runs passed on CPython 2.7.18 and Python 3. Windows-specific launch checks cover inherited environment values, redirected standard handles and pythonw-to-python worker selection. GitHub Actions runs the suite on Windows with x86 Python 2.7.18 through both python.exe and pythonw.exe. The current native run results are recorded in TEST_REPORT.md. Simulated ArcPy records exercise workflow integration. The PowerShell launcher with an actual ArcGIS installation, ArcGIS geometry conversion, and VPN-backed live server require validation on the user's PC.

Official references

- [ArcMap Make Query Layer](https://desktop.arcgis.com/en/arcmap/10.7/tools/data-management-toolbox/make-query-layer.htm)
- [ArcMap Feature Class to Feature Class](https://desktop.arcgis.com/en/arcmap/latest/tools/conversion-toolbox/feature-class-to-feature-class.htm)
- [Shapefile conversion limitations](https://desktop.arcgis.com/en/arcmap/latest/tools/conversion-toolbox/feature-class-to-shapefile.htm)
