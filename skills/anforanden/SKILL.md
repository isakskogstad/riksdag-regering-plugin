---
name: anforanden
description: Tar fram vad som har sagts i riksdagens kammare – anföranden och repliker per ledamot, statsråd eller parti, med ordagranna citat, datum, protokoll, anförandenummer och länk. Används när användaren frågar ”vad sa finansministern i debatten om …”, ”hitta citatet där … sa …”, ”vad har Magdalena Andersson sagt i kammaren om …”, ”vilka talade i debatten om …”, ”sa hon verkligen så”, ”hur har partiets argument ändrats över tid” eller vill ha citat ur riksdagsdebatter till en artikel eller ett underlag. Gäller även frågor på engelska om speeches and debates in the Swedish Riksdag. Hur partierna röstade hör till skillen riksdagen, och partiernas förslag i sak till skillen partiernas-standpunkter.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" *)
---

# Anföranden och citat

Ta fram vad en ledamot, ett statsråd eller ett parti har sagt i riksdagens kammare, med ordagranna citat som går att kontrollera. Citera aldrig ur minnet och rätta aldrig till ett citat: hämta anförandet och återge texten som den står i protokollet.

## Skript

Skillen har en egen kopia av skriptet `scripts/riksdagen.py`. Kör det så här:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" <kommando> [flaggor]
```

Står `${CLAUDE_SKILL_DIR}` kvar oersatt, använd sökvägen till mappen där den här filen ligger. Kör ett skriptanrop per kommando i exakt den formen, utan `cd`, variabler eller rör (`|`). Då körs skriptet utan behörighetsfråga i Claude Code. Skriptet använder bara Pythons standardbibliotek, gör enbart läsande GET-anrop till `data.riksdagen.se` och skriver ett JSON-dokument på stdout. `--help` visar alla flaggor.

## Det viktigaste att veta

Riksdagens data har ingen fritextsökning i anföranden. `sok-anforanden` listar anföranden per talare, parti och riksmöte och visar debattens rubrik, inte texten. Ett ämne hittas därför på en av tre vägar:

1. **Via talaren:** lista talarens anföranden och välj på debattrubriken.
2. **Via ärendet:** hitta betänkandet eller interpellationen och läs vilka som talade i debatten.
3. **Via protokollet:** sök protokoll där ordet förekommer och läs anförandena den dagen.

## Arbetsgång

### 1. Slå upp talaren

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-ledamoter --namn "Svantesson"
```

Svaret ger `intressent_id`, parti och `status`. Statsråd och tidigare ledamöter kommer med när ingen tjänstgörande ledamot matchar. Finns flera träffar: visa dem och fråga vem som avses. Avgör aldrig ur minnet vem som har en post: en titel som ”finansministern” slås upp med skillen `regeringen` eller bekräftas i `status`.

### 2. Lista anförandena

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-anforanden --intressent-id 0899112324519 --rm 2025/26 --exkludera-repliker
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-anforanden --parti MP --rm 2025/26 --efter 2026-03-01 --antal 50
```

Varje rad har `dok_id` (protokollet), `anforande_nummer`, `datum`, `talare`, `debatt` (rubriken), `aktivitet`, `replik` och `url`. `behandlat_dok_id` pekar på betänkandet eller interpellationen som debatten gällde. Kör `referens` för aktuellt riksmöte när användaren inte anger period. Bläddra med `--sida`. Använd `--exkludera-repliker` för huvudanföranden och `--bara-repliker` för replikskiften.

### 3. Hitta debatten om ett ämne

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-dokument --sok "kärnkraft" --doktyp bet --rm 2025/26
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" dokument DOK_ID --utan-text
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-dokument --sok "kärnkraft" --doktyp prot --rm 2025/26
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" dagordning 2026-05-06
```

- `dokument DOK_ID --utan-text` på ett betänkande eller en interpellation ger `debatt` med dag, längd och talare. Hämta sedan talarnas anföranden den dagen med `sok-anforanden` och välj dem vars `behandlat_dok_id` är ärendet.
- `sok-dokument --doktyp prot` hittar protokoll där ordet förekommer. Träffen säger vilken dag, inte vilket anförande.
- `dagordning ÅÅÅÅ-MM-DD` visar vad kammaren behandlade en viss dag, också långt tillbaka.

### 4. Hämta texten

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" anforande HE0917 1
```

Svaret har `talare`, `datum`, `protokoll`, `debatt`, `url`, `text_url` och hela `text`. Läs hela anförandet innan något citeras. Ett påstående i en replik kan vara en återgivning av motståndarens ståndpunkt.

### 5. Redovisa

För varje citat:

> ”Ordagrant citat ur anförandet.”
> — Namn (parti), debattens rubrik, datum. Protokoll 2026/27:17, anförande 1. [Länk]

Regler:

- Citat återges ordagrant, inom citattecken. Utelämnade delar markeras med […]. Egna sammanfattningar skrivs utan citattecken.
- Ange alltid datum, protokoll och anförandets nummer. `url` leder till protokollets sida på riksdagen.se, som inte alltid hoppar till rätt anförande. `text_url` visar just det anförandet hos data.riksdagen.se. Länka protokollet och lägg till `text_url` när läsaren ska kunna kontrollera citatet direkt.
- Ange talarens roll som protokollet skriver den (”Finansministern Elisabeth Svantesson (M)”).
- Säg om citatet kommer ur en replik och vem repliken riktades till, när det påverkar tolkningen.
- Vid jämförelser över tid: ställ citaten i datumordning och låt dem tala för sig själva. Skriv inte att någon ”har ändrat sig” utan två citat som visar det.
- Hittas inget: skriv vilka riksmöten, talare och sökord som prövades. Att inget hittades betyder inte att det aldrig sades.

Erbjud nästa steg: spara listan över anföranden som CSV (`sok-anforanden … --alla --spara fil.csv`), kontrollera en hel text mot källorna (kommandot `faktakoll`) eller se hur partiet röstade i frågan (skillen `riksdagen`).

## Begränsningar att redovisa

- Bara det som sägs i kammaren finns i protokollen. Utskottsmöten, pressträffar, intervjuer och sociala medier ingår inte. Regeringens tal och pressmeddelanden hämtas med skillen `regeringen`.
- Ett protokoll är först preliminärt (snabbprotokoll) och justeras sedan. Ordalydelsen kan ändras något vid justeringen.
- Protokollet är en redigerad utskrift, inte en ordagrann transkribering av ljudet.
- Ljud och video från debatterna laddas inte ner av pluginen. Länken till debatten finns på dokumentets sida på riksdagen.se.

## Fel och nätverk

Vid fel skriver skriptet `{"fel": {"typ", "meddelande", "atgard", "url"}}`. Följ `atgard`. Vid typen `natverk` når skriptet inte `data.riksdagen.se`. I chatten och Cowork behöver då domänen tillåtas: **Settings > Capabilities**, slå på **Use the internet while making files** och lägg till `data.riksdagen.se` under **Allowed websites**. På Team och Enterprise gör en administratör det i organisationens inställningar. Förklara det för användaren. Går anförandet inte att hämta, säg det. Återge aldrig ett citat ur minnet.

## Källor

Länka varje citat till protokollet på riksdagen.se (`url`) och ange protokoll och anförandenummer, så att citatet går att hitta även när länken bara öppnar protokollets början. Pluginen är inofficiell, så vid tveksamhet gäller riksdagens protokoll.
