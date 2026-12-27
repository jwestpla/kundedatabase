# Kundedatabase

Customer register for an agricultural advisor (replaces an Excel sheet). Standalone app, structured like
Gjødselplan (github.com/jwestpla/gjodselplan, local copy ~/Documents/gjodselplan_test); no domain logic is
shared. UI in Norwegian bokmål; code, comments and identifiers in English.

## Status
- v0.3.2 (2026-12-27): Mac download. Workflow "Bygg" (build.yml, was windows-build.yml) builds Windows + Mac
  (arm64 and Intel) for PRs, manual runs and v* tags; the release job needs all builds, because the page links to
  releases/latest/download/<fixed name>. build_mac.sh → Kundedatabase.app, zipped with ditto. Unsigned (ad hoc):
  users go through Personvern og sikkerhet → Åpne likevel. Cmd+Q goes to quit_app (::tk::mac::Quit).
- v0.3.1 (2026-12-07): fix for `KeyError: 'popdown'` (Windows, v0.2 and the v0.3.0 CI self-test): with an open
  combobox list, focus/pointer are in a Tk-internal widget, and tkinter's focus_get()/winfo_containing() raise.
  Use ui/widgets.focus_path/focus_widget/widget_at instead – never focus_get()/winfo_containing(). The self-test
  opens a combobox list to cover it. Each distinct unexpected error is shown once per session (all logged).
  The v0.3.0 tag exists but its build failed (no release); 0.3.1 is the first v0.3 release.
- v0.3.0 (2026-12-06): route planning (Rute tab), Kommune field, free map sources (Kartverket topo/gråtone, OSM)
  with fallback, Morell as its own fruit, "Kopier e-postadresse" (mailto removed), Google Maps API-key map removed
  (no billed APIs anywhere), self-test watchdog. Schema 5. Approved 2026-12-06 with: Morell ≠ Kirsebær; no billing
  keys; the right column must not get wider.
- v0.2.0 (2026-12-06): KLANTpro-inspired features and layout "design D". The user approved the plan on 2026-12-06.
  Statuses, tags, contact log, change history, consent, Kontroll, mailing lists, Kundekort PDF, GDPR export/delete,
  saved selections in the DB, backup/restore, and an embedded map. Schema 4.
- v0.1.0: import, CRUD, ☑ selection, criteria, geocoding, Google Maps, selection map + KML, Excel export, Frukt.
- Sharing: public repo jwestpla/kundedatabase. Download page docs/index.html on GitHub Pages (main, /docs).
  Pushing a v* tag runs Bygg and publishes a Release with Kundedatabase-windows/-mac/-mac-intel.zip (fixed asset names).
  The tag must match kundedb.__version__.
- The user's real data: `data/` (28 customers, schema 3 when v0.2 was built) AND a packaged install in
  %APPDATA%\Kundedatabase. Both migrate on the first v0.2 start (backup `*_for_v4.db` first). Never run the app on
  `data/` during development: always set KUNDEDB_DATA to a scratch folder.
- The first v0.2.0 Windows build hung in --selftest (cause unknown, no step log then); the user disabled the
  self-test (d40288f, 0b92c32) to release v0.2.0. v0.3 re-enables it with a watchdog, a step log and timeouts.
- Verified: a local PyInstaller build of v0.3 (macOS) passes --selftest. The spec must collect
  reportlab.graphics.barcode submodules (loaded by name at run time; the QR codes failed without them).
- Not verified: the Windows build of v0.3; OpenRouteService with a real key (tests use a fake with the documented
  request/response shapes); the UI by eye (no screenshots allowed; layout checked with winfo_* only).

## Environment
- `.venv` = python.org 3.11 (has tkinter) + requirements.txt. Homebrew python3 has no `_tkinter`.
  `.venv-build` = the exact build pins (requirements-build.txt) + PyInstaller; build/ and dist/ are gitignored.
- `.venv/bin/python -m pytest`, `.venv/bin/python app.py [--selftest|--geotest]`.
- `--selftest` must never use the network or hang: KUNDEDB_OFFLINE=1 (config.offline()) turns off tiles, geocoding
  and routing; a watchdog thread ends it after 120 s (60 s per step) with exit code 3 and a stack dump in
  selftest.log; each step is logged as it starts; message boxes/file dialogs raise; MainWindow(selftest=True)
  collects callback errors instead of showing them. CI steps have timeout-minutes.
- If tk.Tk() itself takes ~50 s at 0 % CPU on the Mac, the screen is locked/asleep (WindowServer); GUI checks
  then hang or crash on destroy – that is not the app. Re-run them when the screen is on.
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
- `geocode.py` (+ `find_place` free-text search for the route's start address), `map_export.py` (pins coloured by
  status fg colour; Leaflet only). `map_sources.py`: the free tile sources (URLs verified against Kartverket's WMTS
  capabilities: …/{topo|topograatone}/default/webmercator/{z}/{y}/{x}.png) in fallback order.
- `kommuner.py` + `data/kommuner.csv` (357 municipalities + old numbers since 2018 → today's; rebuilt by
  tools/make_kommuner_csv.py from Kartverket kommuneinfo + SSB Klass 131; bundled in the PyInstaller spec).
  Filter field `kommune` stores today's kommunenr as int ids.
- Routes: `route_opt.py` (pure: Held-Karp ≤ 12 stops, else nearest neighbour + 2-opt + Or-opt + iterated local
  search within ~2 s; fixed start, round trip/open/fixed end, locked positions), `routing_service.py`
  (OpenRouteService matrix/directions, key in the Authorization header only, batching ≤ 3500 pairs / ≤ 50
  waypoints, ≤ 35 req/min, RoutingError kinds key/quota/network/offline; straight-line estimate ×1.3 @ 60 km/h),
  `routes.py` (RoutePlan, TravelTable keyed by rounded coordinates so reordering costs no requests, 30-day
  SQLite cache, schedule/ETA, Google links split at 9 (PC) / 3 (mobile) waypoints, save/load, GPX/KML/Excel,
  mark visited), `route_pdf.py` (kjøreliste with links + QR codes).
- UI (`ui/`, ttkbootstrap with a custom theme in `theme.py`; `enable_global_api()`; plain ttk.Button = calm
  outline, `bootstyle="primary"` for the main action, `style="Danger.TButton"` for delete):
  `app_window.MainWindow(tb.App)` holds all customers, `checked`, `current`, `selection`, `kontroll`;
  `toolbar`, `selection_box` (Kommune + quick tag criteria; fit() drops the title, narrows comboboxes, then wraps
  the buttons to a 2nd row; deterministic widths – an earlier width estimate oscillated; never pack(in_=…) a
  widget into a frame that isn't its parent: destroying that made Tk segfault on macOS),
  `status_nav`, `customer_list` (Canvas, virtual rows, 44 px), `customer_card` (read-only until F2; layouts
  map/wide/narrow), `map_panel` (tabs Kart | Rute sharing one map via grid(in_=slot); SafeMapView subclass of
  TkinterMapView: 2 download threads, PIL only in threads, Tk images on the main thread, source fallback after 4
  failed tiles; MapMarker shows the name on hover; markers removed without tkintermapview's `marker.delete()`
  because it calls `canvas.update()`), `route_panel` (Rute tab: compact for the 320–400 px column; StopList
  Canvas with drag, ↑/↓, lock, remove; network and optimisation via `ui/worker.Worker`; SQLite only on the main
  thread), `dialogs/` (incl. route_settings_dialog, routes_dialog).
- Threads: cyclic GC is disabled for the app's lifetime and run from the main thread every 5 s (Tk objects must
  not be freed from worker threads). MainWindow.destroy cancels all `after` jobs at Tcl level (not after_cancel).
- Schema 4 tables: statuses, tag_categories, tag_values, customer_tags, contact_types, contact_log, change_log
  (no FK on customer_id), saved_selections. Schema 5: travel_cache, route_geometry_cache, routes, route_stops
  (cascade on customer delete). Settings: user_name, show_map, offer_region_move, map_source, route_source,
  ors_api_key (local only, never logged/exported), start_address/start_lat/start_lon, visit_minutes, departure,
  google_links. Ask before changing the schema.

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
- Route planning uses the ticked customers with coordinates (others are listed with "Hent koordinater"). Default
  order = fastest. "Tilbakestill" = remove locks and own visit lengths, back to fastest. Without a start address
  the route starts at the first stop (dummy node with zero cost). The Kart tab shows the selection; the Rute tab
  shows numbered pins and the line (road line from ORS directions, cached; straight lines for estimates).
- Morell is its own fruit (morell/moreller/surkirsebær); søtkirsebær/cherries stay Kirsebær. Data migrated in
  v0.2 may have moreller stored as Kirsebær; it can't be told apart.
- Kommune list duplicates (Våler, Herøy) are shown with the county.
- Small windows: below 1250 px wide the toolbar/Utvalg row use short labels; below 700 px high the status list
  becomes a dropdown; the card body scrolls; the route panel shrinks its map to keep 3 stop rows.
- Geocode fallback c): postnummer = median of up to 1000 address points; without a postnummer, Stedsnavn API.
  Failed lookups are stored (date + note) so batches don't retry them.
- Entry point is `app.py` (Gjødselplan convention).
