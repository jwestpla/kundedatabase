# Kundedatabase

Customer register for an agricultural advisor (replaces an Excel sheet). Standalone app, structured like
Gjødselplan (github.com/jwestpla/gjodselplan, local copy ~/Documents/gjodselplan_test); no domain logic is
shared. UI in Norwegian bokmål; code, comments and identifiers in English.

## Status
- v0.2.0 (2026-12-06): KLANTpro-inspired features and layout "design D". The user approved the plan on 2026-12-06.
  Statuses, tags, contact log, change history, consent, Kontroll, mailing lists, Kundekort PDF, GDPR export/delete,
  saved selections in the DB, backup/restore, and an embedded map. Schema 4.
- v0.1.0: import, CRUD, ☑ selection, criteria, geocoding, Google Maps, selection map + KML, Excel export, Frukt.
- Sharing: public repo jwestpla/kundedatabase. Download page docs/index.html on GitHub Pages (main, /docs).
  Pushing a v* tag runs Windows-bygg and publishes a Release with Kundedatabase-windows.zip (fixed asset name).
  The tag must match kundedb.__version__.
- The user's real data: `data/` (28 customers, schema 3 when v0.2 was built) AND a packaged install in
  %APPDATA%\Kundedatabase. Both migrate on the first v0.2 start (backup `*_for_v4.db` first). Never run the app on
  `data/` during development: always set KUNDEDB_DATA to a scratch folder.
- Verified: a local PyInstaller build (macOS) passes --selftest, including the map panel and the PDF.
  Not verified: the Windows build of v0.2; the Google Maps JS map (needs a real API key); the UI by eye (no
  screenshots allowed; layout checked with winfo_* only).

## Environment
- `.venv` = python.org 3.11 (has tkinter) + requirements.txt. Homebrew python3 has no `_tkinter`.
  `.venv-build` = the exact build pins (requirements-build.txt) + PyInstaller; build/ and dist/ are gitignored.
- `.venv/bin/python -m pytest`, `.venv/bin/python app.py [--selftest|--geotest]`.
- Never commit customer data: `data/`, `*.db`, `*.xlsx`, `*.kml`, `*.pdf`, `kart_*.html`, `sample/`,
  `Kundedata_*.json` are gitignored. Tests and development use FAKE data only: `tools/make_sample_xlsx.py`
  (synthetic mod11-valid org.nr starting with 8, invented names, statuses with odd spelling, ", region" suffixes).
- Never take screenshots of the whole screen. Check layout with winfo_* geometry; give probe windows
  `attributes("-alpha", 0)`. Stub webbrowser/open_path/messagebox/filedialog in UI scripts.

## Architecture
- `models.py`: `Customer` (10 text fields + status_id, consent_mailings, consent_date, coordinates, notes;
  `tag_ids` is not a column), `FIELD_LABELS` (Excel headers without Kategori), `Status`, `TagCategory`
  (`quick_filter`, `role` 'fruit'/'region'), `TagValue`, `ContactType`, and `Lookups` (snapshot with name lookups).
  Code refers to statuses/tags by id; names are for display and for reading Excel/legacy data.
- `db.py`: connect (foreign_keys ON), `transaction()` (nests as SAVEPOINT), migrations (SQL text or a Python
  function, each in one transaction; append only), `open_database` (backup labelled `for_v<N>` when a migration
  is pending). `backup.py`: backups (keep 10 plain; `for_v*` never pruned), restore into the open connection
  (backs up the current DB first, then migrates an older backup).
- `repo.py`: customers + tags + change_log. `save_customer(conn, c, user=…)` normalises, writes tags, logs every
  changed field (status/tag names as text snapshots; manual coordinates; not geocode results), clears auto
  coordinates when an address field changes, doesn't bump `updated` when nothing changed.
  `delete_customers(…, erase_history=False)`: keeps history + a 'deleted' row; GDPR erases history too.
- `lookups.py`: statuses/tags CRUD, usage counts, merge (rewrites saved selections), Unicode-aware case-insensitive
  name checks (SQLite NOCASE doesn't fold æøå). `contacts.py`: contact log. `selections.py`: saved selections (JSON
  with ids) + one-time import of v0.1 `utvalg.json` (renamed `.json.flyttet`).
- `filters.py` (pure): `Criterion` (text fields; `status`; `tag:<category_id>` with ids), `FilterSpec`,
  `Selection` (status + quick criteria + advanced spec), `search_matches` (incl. status/tag names).
- `checks.py` (Kontroll), `mailing.py` (BCC list: consent + valid address; phone list), `region.py` (", region"
  suffix candidates), `pdf_card.py` (reportlab; one A4 page per customer, shrunk to fit), `gdpr.py`.
- `excel_io.py`: standard 11 columns (Kategori = status name), one column per tag category, Samtykke e-post /
  Samtykkedato, optional coordinates/notes. `read_sheet(…, lk=)` needs the lookups for tag columns.
- `geocode.py` (unchanged + `route_url`), `map_export.py` (pins coloured by status fg colour).
- UI (`ui/`, ttkbootstrap with a custom theme in `theme.py`; `enable_global_api()`; plain ttk.Button = calm
  outline, `bootstyle="primary"` for the main action, `style="Danger.TButton"` for delete):
  `app_window.MainWindow(tb.App)` holds all customers, `checked`, `current`, `selection`, `kontroll`;
  `toolbar`, `selection_box`, `status_nav`, `customer_list` (Canvas, virtual rows, 44 px), `customer_card`
  (read-only until F2; layouts map/wide/narrow), `map_panel` (SafeMapView subclass of TkinterMapView: 2 download
  threads, PIL only in threads, Tk images on the main thread; markers removed without tkintermapview's
  `marker.delete()` because it calls `canvas.update()`), `dialogs/`.
- Threads: cyclic GC is disabled for the app's lifetime and run from the main thread every 5 s (Tk objects must
  not be freed from worker threads). MainWindow.destroy cancels all `after` jobs at Tcl level (not after_cancel).
- Schema 4 tables: statuses, tag_categories, tag_values, customer_tags, contact_types, contact_log, change_log
  (no FK on customer_id), saved_selections; settings keys user_name, show_map, offer_region_move. Ask before
  changing the schema.

## Decisions (where the spec was silent)
- Merge: empty cells never erase stored values; columns not in the file are untouched (also tag categories).
  Firma + Fullt navn fallback only matches customers without a different Org.nr. Ambiguous matches are row errors.
- Import: unknown Kategori → new status (reported). Firma ending ", <existing Region value>" → stripped + tag.
  Tag cells split on comma/semicolon only ("og" is part of names like "Sogn og Fjordane"); Frukt keeps the
  plural/alias parsing (`validation.fruit_names`).
- Statuses keep the data's names ("Utmeldt medlem", "Rådgivningsenhet"). The four default statuses are seeded in
  every DB with the agreed colours; other Kategori values get colours from a small palette.
- Consent defaults to Nei for migrated customers. Ticking consent sets today's date when none is given.
- Region move is never automatic: preview dialog once after the upgrade (setting offer_region_move), and from
  Innstillinger. Suffixes used by ≥2 customers (or equal to a known region) are pre-selected.
- Selection = status (left list) AND quick criteria AND advanced (OG/ELLER) AND search; Kontroll is an extra
  filter shown as a chip. "Lagre utvalg" saves status + quick + advanced (not search/Kontroll).
- Kontroll "N avvik" = customers with at least one issue. Possible duplicates = same Firma, or same Fullt navn.
- Tags are edited in edit mode and saved with Lagre; contact log entries are saved at once (own dialog).
- Copy e-mail: ticked customers with consent and a valid address, each address once; reports skipped counts.
- Route in Google Maps: ticked customers with coordinates in list order, max 10 points.
- Small windows: below 1250 px wide the toolbar/Utvalg row use short labels; below 700 px high the status list
  becomes a dropdown; the card body scrolls.
- Geocode fallback c): postnummer = median of up to 1000 address points; without a postnummer, Stedsnavn API.
  Failed lookups are stored (date + note) so batches don't retry them.
- Entry point is `app.py` (Gjødselplan convention).
