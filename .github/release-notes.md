## Last ned

**[Kundedatabase-windows.zip](https://github.com/{REPO}/releases/download/{TAG}/Kundedatabase-windows.zip)** – for Windows 10 og 11.
Ikke last ned «Source code» under Assets; det er kildekoden, ikke programmet.

Veiledning: https://{OWNER}.github.io/{NAME}/

## Slik kommer du i gang

1. Last ned zip-filen og pakk den ut (høyreklikk → **Pakk ut alle…**).
2. Åpne den utpakkede mappen, deretter mappen **Kundedatabase**, og dobbeltklikk **Kundedatabase**.
3. Sier Windows «Windows beskyttet PC-en din»: klikk **Mer info** → **Kjør likevel**.
4. Velg **Fil → Importer fra Excel…** og velg Excel-filen med kundene.

Kundedataene lagres bare på din PC, i `%APPDATA%\Kundedatabase`. Har du en eldre versjon, beholdes kundene.

**Fra versjon 0.1 eller 0.2:** første start gjør om databasen. En kopi lagres først i
`%APPDATA%\Kundedatabase\backups` (navnet slutter på `for_v4` eller `for_v5`). Vil du være ekstra trygg, kopierer du mappen
`%APPDATA%\Kundedatabase` et annet sted før du starter den nye versjonen.

**Nytt i 0.3:** ruteplanlegging (raskeste rekkefølge, egen rekkefølge, kjøreliste, Google Maps-lenker, GPX/KML),
kommune som utvalgskriterium, Kartverkets kart, Morell som egen frukt og «Kopier e-postadresse».
