# TectoniQ-Lite documentation

- `GeoDigitizerLite_Help.pdf`: user manual, opened by the `Help` button of the plugin. Built from `GeoDigitizerLite_Help.md`.
- `DATABASE_COMPATIBILITY.md`: for developers, how TectoniQ-Lite shares the database with TectoniQ-3D and which files are copies.
- `GeoDigitizerLite_Plugin_Structure_Report.md` / `.docx` and `TECTONIQ_LITE_REFACTOR_PLAN.md`: historical documents. They describe the plugin before version 0.2.

## Rebuilding the manual

Edit `GeoDigitizerLite_Help.md`, then run from the plugin folder with the Python of QGIS, which includes ReportLab:

```
"C:\Program Files\QGIS 3.44.16\bin\python-qgis-ltr.bat" docs\generate_docs.py
```

Add `--report` to rebuild the DOCX of the structure report too.
