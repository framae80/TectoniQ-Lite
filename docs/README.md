# GeoDigitizer Lite Docs

Questa cartella contiene la documentazione del plugin in formato finale e in formato sorgente.

File principali:
- `GeoDigitizerLite_Help.pdf`: manuale utente destinato al pulsante `Help` del plugin.
- `GeoDigitizerLite_Plugin_Structure_Report.docx`: report tecnico sulla struttura del plugin, pensato come base per una pubblicazione o una relazione formale.

File sorgente:
- `GeoDigitizerLite_Help.md`: testo sorgente del manuale utente.
- `GeoDigitizerLite_Plugin_Structure_Report.md`: testo sorgente del report tecnico.
- `generate_docs.py`: script locale che genera PDF e DOCX senza dipendenze esterne.

Rigenerazione:
- eseguire `.venv\Scripts\python.exe docs\generate_docs.py` dalla cartella del plugin

Nota:
- il contenuto e stato ricostruito sulla base del codice corrente del plugin, con particolare attenzione a `dock_widget.py`, `core_logic.py`, `map_tools.py` e `geo_section_digitizer.py`.
