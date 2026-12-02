# DISCO Pilot 0.1.0

A local Windows application for FESCO live feeder selection, fetching and shapefile export. The interface runs outside ArcMap using the Python and licence installed with ArcGIS Desktop 10.8.

## Start

1. Download the repository ZIP from GitHub using **Code > Download ZIP**, or extract the supplied pilot ZIP.
2. Connect your VPN and internet.
3. Double-click **Start_DISCO.bat**. The launcher searches the standard ArcGIS Python installation. If prompted, select `C:\Python27\ArcGIS10.8\python.exe`, adjusting the version or installation drive as needed.
4. Browse to your existing `FESCO_Db.mxd` or saved FESCO `.sde` connection.
5. If the MXD refers to a connection path that has moved, choose your `.sde` file under **SDE override**. Find the saved connection through ArcCatalog's Database Connections. Its usual Windows folder is `%APPDATA%\ESRI\Desktop10.8\ArcCatalog`.
6. Use **Import hierarchy workbook** if needed, then click **Load / refresh live feeders**.
7. Search by ID, code or name, or use the hierarchy filters. Add selected results, all matching results, or comma-separated IDs to the feeder selection.
8. Select any combination of the seven layers and click **Fetch selected live data**.
9. Review counts and up to 50 sample records per layer under **Fetched data**.
10. Click **Export fetched data as one ZIP** and choose a new filename.

ArcMap can remain closed. A compatible ArcGIS Desktop licence and an authenticated database connection must be available. No additional Python packages are needed on the ArcMap PC. If Windows blocks the downloaded ZIP, use its Properties > Unblock option before extracting, where available. Follow your organisation's Windows execution settings if PowerShell script execution is centrally restricted.

## Selection and export behaviour

The app reads seven fixed `dbo.V_*` views through the existing saved database connection. Existing MXD definition queries and feature selections do not restrict these reads. The saved source MXD is untouched. Database operations are SELECT queries.

Each fetch creates a local file geodatabase snapshot. Each selected layer combines all selected feeder IDs. One export ZIP contains the selected shapefiles, their companion files and a JSON manifest with feeder metadata, per-feeder counts, timestamps and field mappings. Shapefiles support one geometry type per layer, so points and lines are delivered as separate layers inside the ZIP.

Each query generates a unique row identifier, preserving repeated pole associations and conductor rows. Database counts and copied per-feeder counts are compared. A detected count change fails the fetch with a retry instruction. Layers are fetched in sequence. The result represents separate fetch times, and count comparisons cannot detect every concurrent edit. Export uses the completed stored fetch. Changing the selection requires a new fetch.

Shapefile field names have a 10-character limit. Nulls, Unicode text, numeric precision and date/time values follow ArcGIS conversion behaviour. `manifest.json` documents renamed fields. The geodatabase snapshot retains the fetched fields. The app preserves original associations and performs no automatic deduplication.

## Hierarchy supplied with this pilot

Use **Import hierarchy workbook** to select the supplied **FESCO Field Survey.xlsx** on your PC. The importer recognises the FID, Feeders List, Feeders Length and Consumers sheets. It extracts feeder reference columns and saves them locally. A separately delivered pilot package may include the pre-extracted hierarchy. The GitHub repository contains application code and the importer. Organisational hierarchy records stay outside the repository.

Importing a revised workbook clears the feeder selection so you can select against the revised mapping. Saved fetches retain their original mapping provenance.

The live database establishes available server feeder IDs, codes and names. Hierarchy matching uses exact feeder codes. Explicit `Feeder ID` / `FeederID` entries provide a fallback. The FID sheet's **Starting Serial Number** is excluded from server ID matching. FID hierarchy assignments take priority when available. Conflicting assignments are marked for review and excluded from hierarchy filters. Unmapped feeders remain searchable and selectable by their live identity. Names alone do not establish identity. Feeder names that repeat are displayed with their IDs, codes and available hierarchy.

## Local files and logs

Settings, imported hierarchy, operation logs, job diagnostics and fetched snapshots are stored under `%LOCALAPPDATA%\DISCO Pilot`. Settings contain local file paths. The app uses the saved connection's authentication. Fetch snapshots remain available through **Open snapshot folder**. You can remove old job folders manually when the app is closed. The interface shows first-50 record samples and per-feeder counts. Full records are in the snapshot and export.

If an operation fails, the app shows the error and job folder. `result.json` contains the error details. `operations.log` records progress. Cancellation stops the worker, leaving diagnostic job files. Incomplete fetches are unavailable for export. Connection failures should be checked against VPN, saved connection, SQL Server client and Desktop licence availability.

## Approved pilot scope

This version implements selection, hierarchy filtering, live fetching, preview, ZIP export and operation logs. Monitoring, scheduled refresh, QC rules, KML templates and HT/LT line losses are planned subsequent workflows requiring the user's approval of their rules.

## Verification

Platform-independent selection and hierarchy tests run with `python -m unittest discover -s tests -v`. A fake ArcPy adapter exercises fetch/export control flow, row-count checks and ZIP behaviour. Windows launcher and GUI syntax are reviewed. The package still needs first-run validation on the user's ArcMap PC with its VPN and live connection. ArcPy, Windows and the live database are unavailable in the build environment.

Official references

- [ArcMap Make Query Layer](https://desktop.arcgis.com/en/arcmap/10.7/tools/data-management-toolbox/make-query-layer.htm)
- [ArcMap Feature Class to Feature Class](https://desktop.arcgis.com/en/arcmap/latest/tools/conversion-toolbox/feature-class-to-feature-class.htm)
- [Shapefile conversion limitations](https://desktop.arcgis.com/en/arcmap/latest/tools/conversion-toolbox/feature-class-to-shapefile.htm)
