# Kundedatabase

Kunderegister for landbruksrådgiving. Kundene lagres i en lokal SQLite-database, og Excel (.xlsx) brukes
til import og eksport. Programmet er bygd i samme stil som Gjødselplan.

## Kom i gang

Du trenger Python 3.11 eller nyere **med tkinter**. Installasjonen fra python.org har det.
(Homebrew-Python mangler tkinter.)

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt     # openpyxl, ttkbootstrap, tkintermapview, reportlab, pytest
.venv/bin/python app.py                       # start programmet
```

Andre kommandoer:

```sh
.venv/bin/python -m pytest                    # kjør testene
.venv/bin/python app.py --selftest            # sjekk installasjonen uten å klikke (skriver selftest.log)
.venv/bin/python app.py --geotest             # får vi kontakt med Kartverket? (krever internett)
.venv/bin/python tools/make_sample_xlsx.py    # lag sample/kunder_test.xlsx med OPPDIKTEDE kunder
```

## Nedlasting for Windows og Mac

Brukerne laster ned programmet fra nedlastingssiden **<https://jwestpla.github.io/kundedatabase/>**. Knappene der
peker alltid til nyeste versjon (`releases/latest/download/…`): `Kundedatabase-windows.zip`, `Kundedatabase-mac.zip`
(Apple-brikke) og `Kundedatabase-mac-intel.zip`. Siden er `docs/index.html` og vises med GitHub Pages (Settings → Pages → branch `main`, mappe `/docs`).

### Publisere en ny versjon

1. Sett versjonen i `kundedb/__init__.py` (f.eks. `0.3.2`), commit og push.
2. `git tag v0.3.2 && git push origin v0.3.2`
3. Arbeidsflyten **Bygg** (`.github/workflows/build.yml`) gjør resten, for Windows og begge Mac-typene:
   - kjører testene og bygger med PyInstaller;
   - pakker ut zip-filen og kjører `--selftest` uten Python på PATH, to ganger;
   - publiserer en GitHub-release med de tre zip-filene og teksten i `.github/release-notes.md`. Feiler ett av byggene,
     publiseres ingenting, så knappene på nedlastingssiden alltid virker.

   Den stopper hvis taggen og `__version__` ikke stemmer.

Vil du bare prøvebygge, kan du kjøre **Bygg** fra fanen Actions (*Run workflow*). Da legges zip-filene ved
kjøringen, uten at noe publiseres. Det samme skjer for hver pull request. Lokalt kan du kjøre `build_windows.bat` på en
Windows-PC og `./build_mac.sh` på en Mac (bygger for prosessortypen til Python-en som brukes).

Om bygget:

- Det bygges som en mappe, ikke én enkelt fil. Da starter programmet raskere og antivirus slår sjeldnere feil
  alarm.
- Exe-filen er ikke signert, så Windows SmartScreen spør første gang («Mer info» → «Kjør likevel»).
  Nedlastingssiden forklarer dette.
- Mac-programmet er heller ikke signert av en registrert Apple-utvikler (det krever et betalt Apple-medlemskap), så
  macOS stopper det første gang («Systeminnstillinger → Personvern og sikkerhet → Åpne likevel»).

## Oppgradere fra versjon 0.1

Første gang versjon 0.2 åpner en database fra 0.1, gjøres den om (skjemaversjon 3 → 4):

- **Kategori blir Status.** Hver Kategori-verdi blir en status med farge (Medlem, Støttemedlem, Utmeldt medlem,
  Rådgivningsenhet …), og hver kunde får sin status. Store/små bokstaver og mellomrom spiller ingen rolle.
- **Frukt blir tagger** i kategorien Frukt («epler og plommer» → Eple, Plomme).
- Alt skjer i én transaksjon. Før det lagres en kopi i `backups/` med `for_v4` i navnet. Den slettes aldri
  automatisk.
- **Region:** mange Firma-navn slutter med «, Østafjells» o.l. Etter oppgraderingen viser programmet en
  forhåndsvisning. Regionen flyttes til taggen Region og fjernes fra Firma **bare for radene du godkjenner**.
  Det kan også gjøres senere: **Innstillinger → Flytt region fra Firma til tagg…**.
- Første gang spør programmet om brukernavnet ditt. Det står i endringshistorikken og kontaktloggen.

Vil du være ekstra trygg, kopierer du hele datamappen før du starter den nye versjonen.

## Oppgradere fra versjon 0.2

Versjon 0.3 legger til ruteplanlegging (skjemaversjon 4 → 5, med kopi `for_v5` i `backups/` først):

- Nye tabeller for lagrede ruter og for kjøretider som er hentet (de huskes i 30 dager).
- **Morell** er en egen frukt, ikke lenger det samme som Kirsebær. «Moreller» og «surkirsebær» i Excel blir
  Morell. Har du importert moreller med versjon 0.2, står de som Kirsebær – rett dem i kundekortet eller importer
  Excel-filen på nytt.
- Kartet bruker **Kartverkets kart** som standard. Muligheten for Google Maps med API-nøkkel er fjernet: alt er
  gratis, og Google Maps åpnes bare som vanlige lenker i nettleseren.

## Importere Excel-filen din

1. Velg **Fil → Importer fra Excel…** og velg .xlsx-filen.
2. Programmet leter etter overskriftene i de 10 første radene. Disse kolonnene brukes:

   `Firma | Sted | Kategori | Fullt navn | E-post | Adresse 1 | Postnummer | Org.nr | Gnr og bnr | Kommunenr | Telefon - Mobilnr.`

   I tillegg leses én kolonne per taggkategori (f.eks. **Region** og **Frukt**), **Samtykke e-post**
   (Ja/Nei) og **Samtykkedato**. Alle kan mangle.

   - **Kategori** blir kundens status. En ukjent verdi blir en ny status, og oppsummeringen sier fra.
   - Store og små bokstaver, mellomrom og tegnsetting spiller ingen rolle («ORG.NR.» = «Org.nr»).
   - Kolonner som mangler, blir tomme. Andre kolonner blir ikke brukt; forhåndsvisningen viser hvilke.
   - Har filen flere ark, velger du ark øverst til høyre.
3. Sjekk forhåndsvisningen, og velg hvordan kundene skal importeres:
   - **Slå sammen** (anbefalt):
     - En kunde med samme Org.nr, eller samme Firma + Fullt navn når Org.nr mangler, blir oppdatert.
     - Tomme celler i filen sletter ingenting.
     - Notater, koordinater, kontaktlogg og tagger i kategorier som ikke står i filen, beholdes.
     - Alle andre rader blir nye kunder.
   - **Erstatt alle**: alle kunder slettes først, også notater, koordinater og kontaktlogg.
   - Det tas en sikkerhetskopi før hver import.
4. Etter importen får du en oppsummering: nye, oppdatert, hoppet over (uendret eller uten navn), feil, nye
   statuser og tagger, og advarsler. Programmet tilbyr så å hente koordinater for de nye kundene.

Detaljer om innholdet:

- **Ledende nuller:** Postnummer, Kommunenr, Org.nr og Telefon lagres som tekst. Har Excel lagret
  postnummer 0150 som tallet 150, blir det rettet til 0150 (det samme gjelder kommunenr).
- **Tagger:** flere verdier skilles med komma eller semikolon. Frukt forstår også flertall og andre
  skrivemåter, f.eks. «epler og plommer», «Pære/Plomme», «moreller» (= Morell, ikke Kirsebær).
- **Firma med «, region» til slutt** (f.eks. fra et gammelt Excel-ark): er regionen allerede en Region-tagg,
  fjernes den fra Firma og blir taggen. Da finner importen den samme kunden igjen.
- **Gnr og bnr** kan skrives som `12/3`, `12/3/0`, `12-3`, `gnr 12 bnr 3`, `4642-12/3`, eller flere adskilt med
  komma, semikolon eller «og».
- **Advarsler** stopper aldri en import eller lagring. Det gjelder ugyldig e-post, Org.nr som ikke er
  9 siffer eller har feil kontrollsiffer, og Postnummer eller Kommunenr som ikke er 4 siffer.

## Bruke programmet

Vinduet har en verktøylinje, boksen **Utvalg av kunder**, og tre kolonner: statuser og kundeliste til venstre,
kundekortet i midten og kartet til høyre.

- **Verktøylinjen:** *Sorter på* (Firma, Fullt navn, Postnummer), søk (Ctrl/Cmd+F; alle ordene må finnes i et
  felt, en status eller en tagg; Enter åpner første treff), *◀ Forrige | 1 av 14 | Neste ▶* (PgUp/PgDn),
  bryteren **Kart**, *Rediger (F2)* og *+ Ny kunde (F10)*.
- **Utvalg av kunder:**
  - Klikk på en **status** til venstre (Alle kunder, Medlem, …) for å vise bare den.
  - Kryss av og velg **Kommune**, **Region**, **Frukt** eller en annen **Tagg** i boksen. Hvilke taggkategorier
    som står der, velger du under *Innstillinger → Tagger*.
  - **Kommune** finnes ut fra Kommunenr, med dagens kommunenavn (en liste over alle 357 kommuner følger med
    programmet). Gamle kommunenummer fra før 2020 og 2024 gjelder også: 0821 Bø og 3817 blir Midt-Telemark.
  - **Flere kriterier…** gir felt + operator + verdi, kombinert med OG/ELLER. For status og kommune: *er*,
    *er ikke*, *er tom*. For tagger: *har tagg*, *har ikke tagg*, *er tom* (ingen tagg i kategorien).
  - **Kryss av treff** krysser av alle kundene i utvalget (status + kriterier + tagger + søk).
  - Alt dette sammen er utvalget. **Lagre utvalg** gir det et navn; finn det igjen under
    *Utvalg → Lagrede utvalg*. Lagrede utvalg virker også etter at en tagg har fått nytt navn eller er slått
    sammen.
- **Kundelisten:** kryss av i ruten (eller trykk mellomrom) for å velge kunder til e-post, mobilnumre, PDF,
  Excel og ruteplanlegging. Ruten øverst krysser av hele utvalget. Avkrysningen beholdes når utvalget endres.
- **Kundekortet:**
  - Leses bare, til du trykker **Rediger** (F2). Da kan alt endres; **Lagre** (Ctrl/Cmd+S) eller **Avbryt** (Esc).
    Går du til en annen kunde med ulagrede endringer, blir du spurt.
  - Seksjonene: Kunde, Adresse og eiendom (med koordinater og *Hent på nytt*), Kontakt (samtykke til e-post med
    dato, *Kopier e-postadresse*, *Kopier nr.*), Tagger, Kontaktlogg og Notater.
  - **Kontaktlogg:** *+ Ny oppføring* (dato, type, tekst, timer) lagres med en gang. Dobbeltklikk for å endre.
  - *Sist endret … av … · Historikk* viser alle endringer på kunden: hvem, når, felt, før og etter.
  - Nederst: *Vis i Google Maps*, *Kundekort (PDF)*, *Slett kunde…*.
- **Kopier e-post** (avkryssede): adressene med semikolon, klare for Bcc. Kunder uten samtykke, uten e-post eller
  med ugyldig adresse hoppes over, og programmet sier hvor mange. **Kopier mobilnr.** gir ett nummer per linje.
- **Kontroll** (under statusene, eller *Utvalg → Kontroll*): antall kunder som mangler e-post, mobilnr. eller
  koordinater, har ugyldig e-post, postnummer, kommunenr eller org.nr (mod11), har samme org.nr eller samme
  navn som en annen, eller mangler status eller tagger. Klikk på en kontroll for å vise bare de kundene.
- **Kundekort (PDF):** én A4-side per kunde med alle feltene, tagger, samtykke, de 5 siste i kontaktloggen og
  notatene. For avkryssede kunder: én PDF med én side per kunde.
- **GDPR** (menyen *Kunde*): *Eksporter kundens data* lagrer alt om én kunde (Excel eller JSON). *Slett alt om
  kunden* sletter kunden med tagger, kontaktlogg og endringshistorikk. Vanlig *Slett kunde…* beholder
  historikken.
- **Eksporter…** (menyen *Fil*): avkryssede, utvalget eller alle. Kolonnene er de samme som ved import, så filen
  kan importeres igjen. Koordinater og notater er valgfrie.
- **Innstillinger:** *Statuser og farger* (navn, farger, rekkefølge), *Tagger* (kategorier og tagger: ny, nytt
  navn, slå sammen, slett, med antall kunder per tagg), *Brukernavn*, *Kart* (bakgrunnskart) og
  *Ruteplanlegging* (nøkkel, startadresse, besøkstid, avreise, lenker).
- **Backup** (menyen *Fil*): det tas en backup ved hver oppstart, og du kan ta en selv med *Ta backup nå*.
  *Gjenopprett fra backup…* lagrer databasen slik den er nå før den erstattes, så du kan angre.

Hurtigtaster: Ctrl/Cmd+F søk · PgUp/PgDn forrige/neste · ↑/↓ i listen · mellomrom kryss av · F2 rediger ·
Ctrl/Cmd+S lagre · Esc avbryt · F10 eller Ctrl/Cmd+N ny kunde.

## Koordinater

Koordinatene hentes fra Kartverkets åpne tjenester. Det trengs ingen nøkkel. Programmet prøver i denne
rekkefølgen:

1. **Kommunenr + gnr/bnr** (Eiendom-API): punktet for eiendommens hovedteig. Det er mest nøyaktig for gårder.
2. **Adresse 1 + Postnummer** (Adresse-API). Uten eksakt treff prøves et omtrentlig søk.
3. **Postnummer**: midten av adressene i postnummeret. Uten postnummer brukes **Sted** (Stedsnavn-API).
   Begge gir bare en omtrentlig plassering.

Slik fungerer oppslagene:

- Velg **Kart → Hent manglende koordinater**. Oppslagene går i bakgrunnen, så programmet kan brukes
  mens de pågår. Det sendes høyst 4 forespørsler i sekundet.
- *Stopp* beholder det som er funnet så langt.
- Koordinatene lagres i databasen. Endrer du adressen, blir de hentet på nytt neste gang. Koordinater du har
  satt selv («Manuell»), beholdes.
- Bare adressefeltene sendes til Kartverket.

## Kart

- **Kartet i vinduet** (bryteren *Kart*, huskes til neste gang) viser kundene i utvalget som har koordinater:
  åpen kunde = oransje, avkrysset = mørk grønn, andre = lys grønn, alle med hvit kant. Hold musen over en nål for å
  se navnet, og klikk for å åpne kunden. *Vis alle* zoomer til utvalget, *Sentrer på valgt kunde* til den åpne
  kunden.
- **Bakgrunnskart:** Kartverket topo (standard), Kartverket gråtone eller OpenStreetMap – velg øverst i kartet
  eller under *Innstillinger → Kart*. Svarer ikke kartet, prøver programmet det neste og sier fra. Uten internett
  sier kartet fra, og resten av programmet virker. Alt er gratis.
- **Åpne stort kart** lager et kart over de avkryssede kundene (eller utvalget) og åpner det i nettleseren
  (Leaflet med de samme bakgrunnskartene, farge per status, tegnforklaring og popup med «Åpne i Google Maps»).
- **Eksporter KML…** lager en fil du kan importere i Google My Maps (mymaps.google.com: lag et nytt kart og
  velg *Importer*).

## Ruteplanlegging

Eksempel: alle morelldyrkere i Midt-Telemark.

1. Velg **Kommune = Midt-Telemark** og **Frukt = Morell** i *Utvalg av kunder*, og trykk **Kryss av treff**.
2. Trykk **Planlegg rute (N avkryssede)** under kundelisten (eller *Kart → Planlegg rute*). Fanen **Rute** åpnes
   til høyre. Kunder uten koordinater står listet med knappen *Hent koordinater*.
3. Programmet finner **raskeste rekkefølge** og viser ankomsttid, kjøretid fra forrige stopp og besøkstid for
   hvert stopp, og totalt antall km, kjøretid og når du er ferdig. Kartet viser nummererte nåler og ruten.
4. Endre rekkefølgen ved å **dra** et stopp, eller med **↑/↓**. Programmet regner om med en gang og viser
   forskjellen: «Din rekkefølge: 3 t 40 min (+12 min mot raskeste)». **Lås** holder et stopp på plassen når du
   trykker *Optimaliser (raskeste)*. **✕** tar stoppet ut av ruten. Dobbeltklikk på andre linje for å endre
   besøkstiden for ett stopp. *Tilbakestill* fjerner låser og egne besøkstider og går tilbake til raskeste.
5. **Endre ▾** øverst: start (startadressen fra innstillingene, eller en annen adresse), slutt (tilbake til
   start, hos siste kunde, eller en annen adresse), dato, avreise og besøkstid.
6. **Eksporter:**
   - *Åpne i Google Maps*: ruten i den rekkefølgen du har valgt (gratis lenke, ingen nøkkel). Google Maps tar
     inntil 9 mellomstopp per lenke på PC (3 på mobil, velg under *Innstillinger → Ruteplanlegging*), så lange
     ruter deles i «Del 1», «Del 2» … der hver del starter der forrige sluttet. *Kopier lenke* finnes for hver del.
   - *Kjøreliste (PDF)*: rekkefølge, ankomst, firma, navn, adresse, telefon og notat, totalen, og lenkene som
     klikkbare lenker og QR-koder.
   - *Excel*, *GPX* (GPS) og *KML* (Google My Maps).
7. **Lagre rute** (navn og dato) og *Lagrede ruter…* for å åpne den igjen. **Marker besøkt** legger en
   *Besøk*-oppføring datert rutens dag i kontaktloggen til alle stoppene (du blir spurt først).

**Kjøretider:**

- Med en **gratis nøkkel fra OpenRouteService** får du virkelige kjøretider langs veiene:
  1. Gå til <https://openrouteservice.org> og velg **Sign up**. Lag en konto (gratis, ingen betalingskort).
  2. Logg inn. I **Dashboard** finner du nøkkelen (*API key* / *token*). Kopier den.
  3. I programmet: **Innstillinger → Ruteplanlegging…**, lim inn nøkkelen og trykk **Test nøkkel**. Da står det
     hvor mange forespørsler du har igjen i dag.
- Gratisplanen har en daglig kvote og en grense per minutt (se kontoen din). Programmet samler forespørslene
  (én avstandstabell for hele ruten, og én for ruten på kartet), husker svarene i 30 dager, og bruker ingen nye
  forespørsler når du bare endrer rekkefølgen. Er kvoten brukt opp, sier programmet fra og bruker omtrentlige tider.
- **Uten nøkkel, eller uten nett:** omtrentlige tider (luftlinje × 1,3 i 60 km/t), merket «Omtrentlig
  (luftlinje)», og rette streker på kartet.
- **Startadressen** legges inn under *Innstillinger → Ruteplanlegging* og slås opp hos Kartverket (*Finn*).
- Til OpenRouteService sendes bare koordinatene for stoppene – ingen navn, telefon eller e-post.
- Nøkkelen lagres bare i databasen i datamappen (og dermed også i backupene der). Den står aldri i loggen,
  i eksporter eller i kildekoden.

## Personvern og datamappe

Kundedataene er personopplysninger. Slik er det ordnet:

- Alt programmet lagrer, ligger i datamappen:
  - `data/` når programmet kjøres fra kildekoden;
  - `%APPDATA%\Kundedatabase` i Windows-versjonen;
  - `~/Library/Application Support/Kundedatabase` i Mac-versjonen;
  - en annen mappe hvis miljøvariabelen `KUNDEDB_DATA` peker dit.
- Datamappen, `*.db`, `*.xlsx`, `*.kml` og kartfilene er utelatt fra git. Legg aldri ekte kundedata i repoet.
  Bruk `tools/make_sample_xlsx.py` for testdata.

| Fil / mappe | Innhold |
|---|---|
| `kundedatabase.db` | Kunder, statuser, tagger, kontaktlogg, endringshistorikk, lagrede utvalg og ruter, hentede kjøretider og innstillinger (SQLite) |
| `backups/` | Kopi ved hver oppstart, før hver import og når du ber om det (de 10 nyeste beholdes); kopier før en oppgradering (`for_v4`) slettes aldri automatisk |
| `export/` | Standardmappe for eksport og PDF; kartfilene `kart_*.html` (de 10 nyeste beholdes) |
| `kundedatabase.log` | Feillogg |

Ikke legg datamappen i en delt mappe (OneDrive, Dropbox, fellesdisk) uten å tenke over hvem som kan lese den.
