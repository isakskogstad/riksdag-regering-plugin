---
name: lagstiftningskedja
description: Följer ett svenskt lagstiftningsärende hela vägen från kommittédirektiv och utredning (SOU, Ds) via remiss, lagrådsremiss och proposition till utskottsbetänkande, riksdagsbeslut, votering och lag (SFS), med data från både regeringen.se och riksdagen. Används när användaren frågar ”vad hände med utredningen om …”, ”vilken SOU ligger bakom propositionen”, ”har förslaget blivit lag”, ”var i processen ligger …”, ”följ ärendet från direktiv till lag” eller anger en beteckning som prop. 2025/26:1, SOU 2025:113 eller dir. 2025:62 och vill se ärendets gång. Gäller även frågor på engelska om the legislative history or status of a Swedish bill.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" *)
---

# Lagstiftningskedja

Sammanställ ett lagstiftningsärendes väg från första direktiv till gällande lag, och visa var ärendet befinner sig nu. Arbetsflödet kombinerar två källor: regeringens publiceringar (via g0v.se) för förarbetena och riksdagens öppna data för behandlingen i utskott och kammare.

## Skript

Skillen har egna kopior av två skript i mappen `scripts/`. Kör dem så här:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" <kommando> [flaggor]
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" <kommando> [flaggor]
```

Står `${CLAUDE_SKILL_DIR}` kvar oersatt, använd sökvägen till mappen där den här filen ligger. Kör ett skriptanrop per kommando i exakt den formen, utan `cd`, variabler eller rör (`|`). Då körs skriptet utan behörighetsfråga i Claude Code. Båda använder bara Pythons standardbibliotek, gör enbart läsande GET-anrop (`regeringen.py` till `g0v.se`, `riksdagen.py` till `data.riksdagen.se`) och skriver ett JSON-dokument på stdout. `--help` visar alla kommandon och flaggor.

## Arbetsgång

### 1. Hitta ett dokument i ärendet

Kedjan slås upp med adressen till ett dokument på regeringen.se. Vilket steg i kedjan dokumentet är spelar ingen roll.

- **Adress på regeringen.se:** gå direkt till steg 2.
- **Beteckning** (prop., SOU, Ds, dir.): sök den ordagrant och begränsa till rätt typ.

  ```bash
  python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" sok --sok "prop. 2025/26:1" --typer propositioner
  ```

  Typnycklar: `propositioner`, `sou`, `ds`, `kommittedirektiv`, `lagradsremisser`, `remisser`, `skrivelser`.
- **Ämne:** sök i de typer som brukar ingå i en kedja och välj den träff som har `har_lagstiftningskedja`.

  ```bash
  python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" sok --sok "socialtjänstlag" --typer propositioner,sou,ds,kommittedirektiv,lagradsremisser,remisser
  ```

  Sökningen är ordagrann: pröva flera böjningsformer. Passar flera olika ärenden, fråga användaren vilket som avses i stället för att gissa.

### 2. Hämta kedjan

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" kedja "https://www.regeringen.se/…/"
```

Svaret har `kedjor` → `faser` → `aktorer` → `steg` → `dokument`. Varje dokument har titel, datum, `url` och antingen `beteckning` (prop., SOU, Ds, dir.) eller `diarienummer` (remisser, lagrådsremisser och promemorior utan nummer). `pagaende` markerar en fas som inte är avslutad, `efterfragat` det dokument som slogs upp och `harledd` en koppling som speglingen har härlett och som därför bör kontrolleras. Ett dokument kan ingå i flera kedjor (`antal_kedjor`): redovisa dem var för sig.

Speglingen slår ibland ihop besläktade ärenden i samma kedja, till exempel en ny lag och ett senare följdärende på samma område. Läs varje dokuments titel mot det ärende frågan gäller. Ta bara med de steg som hör dit, och säg vilka dokument i kedjan som hör till ett annat ärende. Ett diarienummer hör till det dokument det står på: flytta det inte från en remiss till den promemoria som remitterades.

Saknas kedja (fel av typen `saknas`): bygg den för hand. Läs dokumentet med `dokument URL`, leta efter hänvisningar till direktiv, utredning och proposition i texten och sök upp dem med `sok`.

### 3. Komplettera med riksdagens behandling

Regeringens sida slutar i praktiken vid propositionen. Hämta resten från riksdagen.

1. Hitta propositionen hos riksdagen med riksmöte och nummer ur beteckningen. Prop. 2025/26:1 blir:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-dokument --doktyp prop --rm 2025/26 --nummer 1
   ```

2. Läs ärendet med `dokument DOK_ID --utan-text`. `aktiviteter` visar bordläggning, hänvisning till utskott och beslut, och `relaterade_dokument` pekar på betänkandet och följdmotionerna.
3. Hämta betänkandet med `dokument` på dess `dok_id`, eller sök det med `sok-dokument --doktyp bet --rm 2025/26 --beteckning FiU1`. `utskottsforslag` visar förslagspunkterna, vilka partier som reserverade sig och `votering_id` när kammaren röstade.
4. Hämta röstsiffror per parti med `votering VOTERING_ID` för de punkter som frågan gäller.
5. Är ärendet inte avgjort: se efter i `kalender --organ <utskott>` och `kalender --aktivitet vo` om debatt eller beslut är planerat. Är det avgjort visar `debatt` i betänkandet debattdag och talare, och `dagordning ÅÅÅÅ-MM-DD` vad som mer behandlades samma dag.

Utredningar och direktiv finns också hos riksdagen, ofta med fulltext. De har kalenderår som riksmöte: `sok-dokument --doktyp sou --rm 2025 --sok …`.

Har kedjan redan ett steg för riksdagsbeslut eller SFS, använd det som facit och hämta detaljerna enligt ovan.

### 4. Redovisa

Presentera en tidslinje i kronologisk ordning, en rad per steg:

| Steg | Dokument | Datum | Källa |
| --- | --- | --- | --- |
| Kommittédirektiv | Dir. … – titel | ÅÅÅÅ-MM-DD | länk |
| Utredning | SOU … – titel | | länk |
| Remiss | | | länk |
| Lagrådsremiss | | | länk |
| Proposition | Prop. … | | länk |
| Betänkande | 2025/26:… | | länk |
| Riksdagsbeslut | bifall eller avslag, röstsiffror | | länk |
| Lag | SFS … | | länk |

Skriv därefter kort:

- **Läget nu:** vilket steg som är det senaste och vad som återstår.
- **Utfallet,** om riksdagen har beslutat: vad som bifölls, vilka partier som reserverade sig och röstsiffrorna.
- **Luckor:** steg som saknas i data. Säg då att steget saknas i källorna, inte att det inte har ägt rum.

Utelämna rader som inte finns i ärendet. Alla ärenden börjar inte med ett direktiv, och ärenden som bygger på EU-rätt har egna EU-steg i kedjan.

## Att tänka på

- Speglingen av regeringen.se uppdateras normalt en gång per dygn men kan släpa flera dygn. De senaste publiceringarna kan saknas, medan riksdagens data är aktuella.
- Datum från regeringen.se är publiceringsdatum, inte beslutsdatum.
- En proposition kan behandlas i flera betänkanden, och ett betänkande kan behandla flera propositioner. Kontrollera `relaterade_dokument` åt båda håll.
- Riksdagens beslut gäller utskottets förslag. ”Ja” i en votering är ja till utskottets förslag i den punkten.
- Att riksdagen har bifallit en proposition betyder inte att lagen har trätt i kraft. Ange ikraftträdandet bara när det står i ett hämtat dokument.

## Fel och nätverk

Vid fel skriver skripten `{"fel": {"typ", "meddelande", "atgard", "url"}}`. Följ `atgard`. Vid typen `natverk` når skriptet inte sin värd. I chatten och Cowork behöver då domänen tillåtas: **Settings > Capabilities**, slå på **Use the internet while making files** och lägg till `g0v.se` respektive `data.riksdagen.se` under **Allowed websites**. På Team och Enterprise gör en administratör det i organisationens inställningar. Förklara det för användaren. Erbjud att hämta enskilda adresser med webbhämtning i stället, den i `url` eller sidan på regeringen.se, och gör det först när användaren säger ja. Fungerar bara den ena källan, redovisa den delen av kedjan och säg vilken del som saknas. Hitta aldrig på steg, datum eller röstsiffror.

## Källor

Ange länk för varje steg: `url` på regeringen.se för regeringens dokument och `url` eller `dok_id` för riksdagens. Pluginen är inofficiell, så vid tveksamhet gäller originaldokumenten.
