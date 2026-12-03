---
name: samla-underlag
description: Samlar, laddar ner och ordnar underlag från riksdagen och regeringen som filer – PDF-bilagor, dokumenttexter, ledamotsporträtt, öppna dataset och träfflistor som CSV eller JSON – i en mapp med innehållsförteckning. Används när användaren vill ”ladda ner”, ”spara som fil”, ”exportera till Excel”, ”få som CSV”, ”samla allt om …”, ”ta fram alla betänkanden från miljö- och jordbruksutskottet som en Excel-lista”, ”hämta propositionen med bilagor som pdf”, ”bygga en dokumentmapp”, ”skriv ett PM eller en briefing om … som fil” eller behöver hela texter och filer i stället för sammanfattningar. Gäller även förfrågningar på engelska om to download, export or collect Swedish parliament and government documents.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" *)
---

# Samla underlag

Bygg en ordnad mapp med underlag från riksdagen och regeringen: listor som går att sortera och filtrera, dokumenten som filer och en innehållsförteckning som visar vad som finns och varifrån det kommer.

Gäller begäran en enda fil eller en enda lista: hämta den direkt (steg 3 eller 4), hoppa över mappstrukturen och innehållsförteckningen, och säg var filen ligger.

Gäller begäran ett PM, en briefing eller ett beslutsunderlag: läs `assets/pm-mall.md` och `assets/kallformat.md` i den här skillens mapp innan du börjar skriva. Använd mallens rubriker i mallens ordning, och fyll bara i det som har belägg i det hämtade materialet.

## Skript

Skillen har egna kopior av två skript i mappen `scripts/`:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" <kommando> [flaggor]
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" <kommando> [flaggor]
```

Står `${CLAUDE_SKILL_DIR}` kvar oersatt, använd sökvägen till mappen där den här filen ligger. Kör ett skriptanrop per kommando i exakt den formen, utan `cd`, variabler eller rör (`|`). Då körs skriptet utan behörighetsfråga i Claude Code. Skripten använder bara Pythons standardbibliotek och gör enbart läsande GET-anrop: `riksdagen.py` till `data.riksdagen.se`, `regeringen.py` till `g0v.se` och, för bilagor, `www.regeringen.se`. `--help` på varje kommando visar alla flaggor.

## Arbetsgång

### 1. Avgränsa

Bestäm fyra saker innan något hämtas. Fråga bara om det som inte framgår.

- **Vad:** ett ämne, ett utskott, ett departement eller statsråd, en ledamot eller ett enskilt ärende.
- **Period:** riksmöte eller datum. Utan angiven period gäller innevarande riksmöte (`riksdagen.py referens` ger det och dagens datum).
- **Källor och typer:** till exempel bara betänkanden, eller propositioner med tillhörande utredningar och remisser.
- **Leverans:** en lista (CSV), filerna (PDF och text) eller båda.

### 2. Välj mapp

Lägg allt i en mapp som användaren kommer åt, och ange den med `--ut` och `--spara`:

- **Cowork:** den mapp som är kopplad till uppgiften.
- **Chatten:** katalogen för filer som ska lämnas till användaren. Presentera filerna när arbetet är klart.
- **Claude Code:** arbetskatalogen.

Använd strukturen nedan, med ett kort beskrivande mappnamn utan mellanslag:

```text
riksdag-regering-underlag/<ämne-eller-ärende>/
├── INNEHALL.md          innehållsförteckning med källor
├── listor/              träfflistor som CSV
├── riksdagen/           filer från riksdagen
└── regeringen/          filer från regeringen.se
```

### 3. Inventera först

Ta fram listorna innan filerna laddas ner. `--spara` skriver resultatet till fil och svarar med en kort sammanfattning i stället för hela listan. `--alla` hämtar samtliga träffar.

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-dokument --utskott MJU --doktyp bet --rm 2025/26 --alla --spara <mapp>/listor/betankanden-mju.csv
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" sok --amne jordbruk --typer propositioner,sou,ds,kommittedirektiv --from 2025-01-01 --alla --spara <mapp>/listor/regeringen-jordbruk.csv
```

CSV-filerna öppnas direkt i Excel och andra kalkylprogram. Använd `.json` som filändelse när datat ska bearbetas vidare. Behöver du själv veta vad listan innehåller, till exempel vilket dokument som är senast: kör samma sökning utan `--spara` med `--sortering datum --antal 5` i stället för att tolka filen med egen kod.

Berätta sedan hur många dokument listorna innehåller. **Fråga innan nedladdningen** om det rör sig om fler än ungefär 25 dokument. Föreslå då en snävare avgränsning eller enbart listor.

### 4. Hämta filerna

Hämta ett dokument i taget med id eller adress från listorna.

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" hamta DOK_ID --ut <mapp>/riksdagen
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" hamta "https://www.regeringen.se/…/" --ut <mapp>/regeringen
```

- `riksdagen.py hamta` hämtar bilagorna (oftast PDF). Saknas bilagor sparas dokumentets text. Välj själv med `--vad bilagor,text,html,json`.
- `regeringen.py hamta` hämtar bilagorna från regeringen.se och sidans text som Markdown.
- Filer över `--max-mb` hoppas över och redovisas under `hoppade_over`. Höj gränsen bara när användaren vill ha de stora filerna. Budgetpropositionen och stora betänkanden kan vara tiotals megabyte.
- Filer som redan finns hämtas inte igen, så ett avbrutet arbete kan fortsätta där det slutade.
- Var sparsam mot källorna: hämta det som efterfrågas, inte allt som går att hitta.

Andra hämtningar:

| Behov | Kommando |
| --- | --- |
| Porträtt av en ledamot | `riksdagen.py ledamot INTRESSENT_ID --bild --ut <mapp>` |
| Porträtt av alla i ett urval | `riksdagen.py sok-ledamoter --utskott MJU --bilder --ut <mapp>` |
| Alla röster i en votering | `riksdagen.py votering VOTERING_ID --ledamoter --spara <fil>.csv` |
| Ett utskotts läge i ett anrop | `riksdagen.py utskott MJU --spara <fil>.json` |
| Riksdagens öppna dataset (hela årgångar) | `riksdagen.py dataset --sok …` och `hamta-dataset` |
| Lista bilagorna utan att ladda ner | `regeringen.py bilagor URL` |

Dataset är stora zip-filer med hela årgångar av dokument, voteringar eller anföranden. Använd dem bara när användaren vill ha hela datamängden för egen analys, och säg hur stor filen är innan den hämtas.

### 5. Skriv innehållsförteckningen

Skapa `INNEHALL.md` i mappens rot. Utgå från mallen `assets/INNEHALL-mall.md` i den här skillens mapp. Den ska innehålla:

1. Rubrik, datum för hämtningen och avgränsningen (ämne, period, källor).
2. En tabell per källa, sorterad på datum med nyast först:

   | Beteckning | Titel | Datum | Typ | Fil | Källa |
   | --- | --- | --- | --- | --- | --- |
   | 2025/26:MJU5 | … | 2026-02-12 | Betänkande | `riksdagen/…pdf` | länk |

3. Vilka listor som finns under `listor/` och vad kolumnerna betyder.
4. Det som inte kom med: filer över storleksgränsen, dokument som saknade bilaga, källor som inte gick att nå.
5. En rad om att uppgifterna kommer från data.riksdagen.se och från regeringen.se via g0v.se, och när speglingen av regeringen.se senast uppdaterades (den uppdateras normalt en gång per dygn men kan släpa flera dygn).

Uppgifterna till tabellen finns i skriptens svar (`filer`, `kalla`, `hoppade_over`) och i listorna.

Skriv källor enligt `assets/kallformat.md`, som har ett format för varje slag av dokument. Ber användaren om ett PM, en briefing eller ett beslutsunderlag och inte bara om filerna: utgå från `assets/pm-mall.md` och fyll bara i det som har belägg i det hämtade materialet.

### 6. Lämna över

Sammanfatta kort: antal dokument och filer, total storlek, var mappen ligger och vad som saknas. Presentera filerna eller mappen på det sätt som ytan erbjuder. Erbjud nästa steg, till exempel en sammanfattning av innehållet eller en bevakning av nya dokument med skillen `bevakning`.

## Läsa det som hämtats

Nedladdade PDF-filer och texter kan läsas med de vanliga filverktygen för att sammanfatta eller citera. Ange då fil och sida eller avsnitt. Riksdagens dokument finns oftast också som text direkt i API:et (`riksdagen.py dokument DOK_ID`), vilket är snabbare än att läsa PDF:en.

## Fel och nätverk

Vid fel skriver skripten `{"fel": {"typ", "meddelande", "atgard", "url"}}`. Följ `atgard`. Vid typen `natverk` når skriptet inte sin värd. I chatten och Cowork behöver då domänen tillåtas: **Settings > Capabilities**, slå på **Use the internet while making files** och lägg till `data.riksdagen.se`, `g0v.se` och `www.regeringen.se` under **Allowed websites**. På Team och Enterprise gör en administratör det i organisationens inställningar. Går en fil inte att hämta, lägg länken i innehållsförteckningen så att användaren kan öppna den själv. Hitta aldrig på innehåll för dokument som inte gick att hämta.

## Källor

Varje fil och rad ska gå att spåra till en adress på riksdagen.se eller regeringen.se. Pluginen är inofficiell, så vid tveksamhet gäller originaldokumenten.
