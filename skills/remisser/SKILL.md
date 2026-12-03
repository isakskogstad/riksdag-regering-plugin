---
name: remisser
description: Bevakar och går igenom regeringens remisser (regeringen.se via den öppna speglingen g0v.se) – vilka remisser som är öppna, sista svarsdag, vilka som har svarat och vad en viss organisation eller myndighet skrev i sitt remissvar. Används när användaren frågar ”vilka remisser är öppna just nu”, ”när går remisstiden ut för …”, ”vilka remisser har Finansdepartementet ute”, ”vad svarade Boverket på remissen om …”, ”hämta remissvaren från …”, ”vilka remissinstanser fick remissen” eller vill skriva ett eget remissvar och behöver underlaget. Gäller även frågor på engelska om Swedish government consultations (remisser) and consultation responses. Hela ärendets väg från direktiv till lag hör till skillen lagstiftningskedja.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" *)
---

# Remisser

Ta fram vilka remisser regeringen har ute, när de ska besvaras och vad remissinstanserna har svarat. Allt hämtas från remissernas sidor på regeringen.se via speglingen g0v.se. Återge aldrig ett remissvar ur minnet: hämta filen och läs den.

## Skript

Skillen har en egen kopia av skriptet `scripts/regeringen.py`. Kör det så här:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" <kommando> [flaggor]
```

Står `${CLAUDE_SKILL_DIR}` kvar oersatt, använd sökvägen till mappen där den här filen ligger. Kör ett skriptanrop per kommando i exakt den formen, utan `cd`, variabler eller rör (`|`). Då körs skriptet utan behörighetsfråga i Claude Code. Skriptet använder bara Pythons standardbibliotek, gör enbart läsande GET-anrop till `g0v.se` (och till `www.regeringen.se` när bilagor laddas ner med `hamta`) och skriver ett JSON-dokument på stdout. `--help` visar alla flaggor.

## Arbetsgång

### 1. Hitta remissen eller remisserna

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" remisser --oppna --departement Finansdepartementet
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" remisser --amne skola --dagar 365 --antal 20
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" remisser --sok "kärnkraft" --from 2025-01-01
```

- `--oppna` ger bara remisser där sista svarsdag är i dag eller senare.
- Filtrera med `--departement` (hela eller en del av namnet), `--amne` (regeringen.se:s ämnesord, listas med `referens --amnen`), `--sok` (ordagrann sökning i titel, diarienummer och sammanfattning) och `--dagar` eller `--from` och `--tom`. Utan datum gäller de senaste 180 dagarna.
- Svaret ger `titel`, `publicerad`, `diarienummer`, `departement`, `sista_svarsdag`, `oppen`, `antal_bilagor` och `url` för varje remiss, nyast först.
- Sista svarsdag läses ur varje remissida. Första körningen gör därför en sidhämtning per remiss, högst 60 per anrop. `genomsokta` visar hur många sidor som lästes, och `avbruten` att taket nåddes. Håll `--antal` lågt och smalna av med filter i stället för att köra om.
- Saknas `sista_svarsdag` står datumet inte i tolkbar form på sidan. Skriv då ”sista svarsdag framgår inte av datat” och länka till sidan.

Sökningen är ordagrann. Pröva flera ordformer och utredningens beteckning (`--sok "SOU 2026:36"`) innan du skriver att en remiss inte finns.

### 2. Se vad remissen innehåller

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" dokument "https://www.regeringen.se/remisser/…/"
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" bilagor "https://www.regeringen.se/remisser/…/"
```

`dokument` ger sidans ingress och text, där det står vad som remitteras och hur svaren ska lämnas. `bilagor` listar filerna: det remitterade förslaget, listan över remissinstanser (brukar heta ”Remissinstanser”) och, när svaren har kommit in, ett remissvar per fil. En stor remiss kan ha flera hundra bilagor.

### 3. Hitta och läs remissvar

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" bilagor "https://www.regeringen.se/remisser/…/" --matcha "Boverket"
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" hamta "https://www.regeringen.se/remisser/…/" --matcha "Boverket" --ut <mapp>
```

- `--matcha` väljer bilagor vars namn innehåller alla angivna ord, oavsett skiftläge. Organisationer skrivs olika i filnamnen (”SKR”, ”Sveriges Kommuner och Regioner”): pröva flera skrivsätt.
- `hamta` laddar ner filerna från `www.regeringen.se`, högst 25 per anrop (`--max-filer`). Hämta bara de svar som efterfrågas. Läs sedan PDF-filerna med de vanliga filverktygen.
- Ange `--ut` med en mapp som användaren kommer åt: uppgiftens mapp i Cowork, katalogen för filer till användaren i chatten och arbetskatalogen i Claude Code.
- Finns inga remissvar bland bilagorna har de inte publicerats än, eller så pågår remisstiden. Säg det i stället för att dra slutsatser.

### 4. Redovisa

För en lista över remisser: en tabell sorterad på sista svarsdag, närmast först.

| Sista svarsdag | Remiss | Departement | Diarienummer | Länk |
| --- | --- | --- | --- | --- |

För remissvar: en rad per instans med vad den tillstyrker, avstyrker eller har synpunkter på, med ordagranna citat inom citattecken för det som är viktigt och med filnamnet som källa. Skilj på vad instansen skriver och din sammanfattning. Räkna inte ”för” och ”emot” om inte svaren själva använder de orden.

Erbjud nästa steg: spara listan som CSV (`remisser … --spara fil.csv`), följa ärendet vidare (skillen `lagstiftningskedja`) eller lägga upp en bevakning av nya remisser inom ett område (skillen `bevakning`).

## Begränsningar att redovisa

- `sista_svarsdag` tolkas ur sidans text. Kontrollera datumet på remissens sida innan det används för en inlämning.
- Speglingen uppdateras normalt en gång per dygn men kan släpa flera dygn. `spegling_varning` i svaret från `referens` visar när den gör det. Mycket nya remisser och nyinkomna svar kan saknas.
- Remisser från myndigheter och från riksdagens utskott ingår inte, bara de som regeringen publicerar på regeringen.se.
- Remissvar som skickats in men inte publicerats finns inte i datat.

## Fel och nätverk

Vid fel skriver skriptet `{"fel": {"typ", "meddelande", "atgard", "url"}}`. Följ `atgard`. Vid typen `natverk` når skriptet inte `g0v.se` eller `www.regeringen.se`. I chatten och Cowork behöver då domänen tillåtas: **Settings > Capabilities**, slå på **Use the internet while making files** och lägg till `g0v.se` och, för remissvaren, `www.regeringen.se` under **Allowed websites**. På Team och Enterprise gör en administratör det i organisationens inställningar. Förklara det för användaren. Går data inte att hämta, säg det. Skriv aldrig en remissammanställning ur minnet.

## Källor

Länka varje remiss till sidan på regeringen.se (`url`) och ange diarienumret. Ange filnamnet för varje remissvar som citeras. Säg att uppgifterna kommer från regeringen.se via g0v.se. Pluginen är inofficiell, så vid tveksamhet gäller originalet på regeringen.se.
