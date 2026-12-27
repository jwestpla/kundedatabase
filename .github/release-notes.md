## Last ned

- **Windows 10 og 11:** [Kundedatabase-windows.zip](https://github.com/{REPO}/releases/download/{TAG}/Kundedatabase-windows.zip)
- **Mac med Apple-brikke (M1 eller nyere):** [Kundedatabase-mac.zip](https://github.com/{REPO}/releases/download/{TAG}/Kundedatabase-mac.zip)
- **Mac med Intel-prosessor:** [Kundedatabase-mac-intel.zip](https://github.com/{REPO}/releases/download/{TAG}/Kundedatabase-mac-intel.zip)

Ikke last ned «Source code» under Assets; det er kildekoden, ikke programmet.

Veiledning: https://{OWNER}.github.io/{NAME}/

## Slik kommer du i gang på Windows

1. Last ned zip-filen og pakk den ut (høyreklikk → **Pakk ut alle…**).
2. Åpne den utpakkede mappen, deretter mappen **Kundedatabase**, og dobbeltklikk **Kundedatabase**.
3. Sier Windows «Windows beskyttet PC-en din»: klikk **Mer info** → **Kjør likevel**.

## Slik kommer du i gang på Mac

1. Last ned zip-filen, dobbeltklikk på den, og dra **Kundedatabase** til **Programmer**.
2. Åpne programmet. Når macOS stopper det, klikker du **Ferdig**.
3. Åpne **Systeminnstillinger → Personvern og sikkerhet**, bla ned og klikk **Åpne likevel**. Bare første gang.

## Kundene

Velg **Fil → Importer fra Excel…** og velg Excel-filen med kundene.

Kundedataene lagres bare på din egen maskin: i `%APPDATA%\Kundedatabase` på Windows og i
`~/Library/Application Support/Kundedatabase` på Mac. Har du en eldre versjon, beholdes kundene.

**Fra versjon 0.1 eller 0.2:** første start gjør om databasen. En kopi lagres først i
`%APPDATA%\Kundedatabase\backups` (navnet slutter på `for_v4` eller `for_v5`). Vil du være ekstra trygg, kopierer du mappen
`%APPDATA%\Kundedatabase` et annet sted før du starter den nye versjonen.

**Nytt i 0.3.2:** programmet finnes også for Mac.

**Nytt i 0.3:** ruteplanlegging (raskeste rekkefølge, egen rekkefølge, kjøreliste, Google Maps-lenker, GPX/KML),
kommune som utvalgskriterium, Kartverkets kart, Morell som egen frukt og «Kopier e-postadresse».
