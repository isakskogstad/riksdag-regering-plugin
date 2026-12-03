---
name: partiernas-standpunkter
description: Kartlägger vad riksdagspartierna tycker i en sakfråga utifrån vad de faktiskt har föreslagit och hur de har röstat i riksdagen – motionsyrkanden, reservationer i utskotten och voteringar per parti – med källhänvisningar. Används när användaren frågar ”vad tycker partierna om …”, ”var står Socialdemokraterna i frågan om …”, ”vilka partier vill …”, ”jämför partiernas förslag om …”, ”hur ställer sig partierna till …” eller ber om en partijämförelse eller ståndpunktsöversikt i en sakfråga. Gäller även frågor på engelska om where the Swedish parties stand on an issue. Resultatet av en enskild votering hör till skillen riksdagen.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" *)
---

# Partiernas ståndpunkter

Ta fram en källbelagd översikt över riksdagspartiernas ståndpunkter i en sakfråga. Bygg den på riksdagens egna data: vad partierna har yrkat i motioner, var de har reserverat sig i utskotten och hur de har röstat i kammaren. Fyll aldrig luckor med allmän kunskap om partierna.

## Skript

Skillen har en egen kopia av skriptet `scripts/riksdagen.py`. Kör det så här:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" <kommando> [flaggor]
```

Står `${CLAUDE_SKILL_DIR}` kvar oersatt, använd sökvägen till mappen där den här filen ligger. Kör ett skriptanrop per kommando i exakt den formen, utan `cd`, variabler eller rör (`|`). Då körs skriptet utan behörighetsfråga i Claude Code. Skriptet använder bara Pythons standardbibliotek, gör enbart läsande GET-anrop till `data.riksdagen.se` och skriver ett JSON-dokument på stdout. `--help` visar alla kommandon och flaggor.

## Arbetsgång

### 1. Avgränsa frågan

Bestäm sakfråga och period. Utan angiven period gäller innevarande riksmöte: kör `referens` för aktuellt riksmöte och dagens datum. Är frågan bred (”skolan”, ”klimatet”), be användaren välja en delfråga eller välj de två–tre mest omdebatterade och säg vilka som valdes.

### 2. Samla partiernas motioner

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" partioversikt --sok "kärnkraft" --rm 2025/26
```

`partioversikt` söker motioner en gång per parti och ger de mest relevanta träffarna för vart och ett. Pröva synonymer och närliggande ord (kärnkraft, kärnkraftverk, reaktorer) om träffarna är få eller missvisande. Ger riksmötet lite, pröva föregående riksmöte och redovisa då vilket riksmöte varje uppgift kommer från.

Väg träffarna efter `subtyp`:

- **Partimotion** och **kommittémotion** uttrycker partiets linje.
- **Enskild motion** och **flerpartimotion** uttrycker undertecknarnas uppfattning. Redovisa dem som enskilda ledamöters förslag, inte som partiets ståndpunkt.

Ska jämförelsen göras grundligt och finns agenter tillgängliga: starta agenten `partiforskare` en gång per parti, högst fyra åt gången, med parti, sakfråga och riksmöte i uppdraget. Riksdagens API nekar anslutningar när för många anrop görs samtidigt. Varje körning gör steg 3–5 för sitt parti och svarar i samma format, så att svaren kan ställas samman i tabellen i steg 6. Gör annars stegen här.

### 3. Läs yrkandena

Hämta de två–tre mest relevanta motionerna per parti:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" dokument DOK_ID --utan-text --utan-debatt
```

`--utan-debatt` hoppar över talarlistan, som inte behövs här och gör svaret om ett betänkande mycket långt. `forslag` innehåller yrkandena ett och ett, med utskottets förslag och kammarens beslut. Det är yrkandena som visar vad partiet vill. Titeln räcker inte, och en motion på många sidor rymmer ofta bara ett par yrkanden om den aktuella frågan. Läs motiveringen (utan `--utan-text`) bara när yrkandet behöver förklaras.

### 4. Hämta regeringens linje

Partier i regeringen skriver sällan motioner mot sin egen politik. Deras ståndpunkt syns i propositioner och i hur de röstar:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-dokument --sok "kärnkraft" --doktyp prop --rm 2025/26
```

Ange vilka partier som bildar regering bara om det framgår av hämtade data eller av användaren. Skriv annars ”regeringen” utan att räkna upp partier.

### 5. Kontrollera mot utskott och kammare

Motioner visar vad partier föreslår. Reservationer och röster visar vad de står fast vid.

1. Hitta betänkandet som behandlade frågan: `sok-dokument --sok "kärnkraft" --doktyp bet --rm 2025/26`, eller följ `behandlas_i` i motionens `forslag`.
2. `dokument DOK_ID --utan-text --utan-debatt` på betänkandet ger `utskottsforslag` med förslagspunkter, `reservation_partier`, `rostning` (röster per parti) och `rostning_avser`, och `reservationer` med vilket parti som står bakom vilken reservation.
3. `blockrostning --rm … --beteckning … --grupper "S,V,MP,C;M,KD,L,SD"` summerar rösterna per block när frågan gäller hur partigrupperna höll ihop.

Tolka röster försiktigt. ”Ja” är ja till utskottets förslag, och utskottet föreslår ofta avslag på motioner. Ett parti som röstar nej har ofta röstat för sin egen reservation. Omröstningen ställer oftast utskottets förslag mot en enda reservation (`rostning_avser`), och partier bakom andra reservationer avstår då. Reservationen visar partiets ståndpunkt bättre än rösten. Läs förslagspunktens rubrik och `avser` först. Frånvaro och avstående är inte ställningstaganden i sak.

### 6. Redovisa

Börja med en mening om frågan och perioden. Ge sedan en tabell med alla riksdagspartier som `referens` listar, också de som saknar träffar:

| Parti | Ståndpunkt | Belägg |
| --- | --- | --- |
| S | En mening om vad partiet har yrkat eller hur det har röstat | Motion 2025/26:… yrkande 3 (länk), reservation i 2025/26:NU…, votering (länk) |
| M | … | … |

Regler för tabellen:

- Varje ståndpunkt ska ha minst ett belägg med länk eller `dok_id`.
- Skriv ”Inget hittat i riksdagens data för perioden” när belägg saknas. Sluta inte från tystnad till ståndpunkt.
- Återge yrkanden sakligt och nära originalets ordalydelse. Värdera inte förslagen och rangordna inte partierna.
- Markera när belägget är en enskild ledamots motion.
- Ange riksmöte för varje belägg när flera riksmöten har använts.

Avsluta med en kort sammanfattning av skiljelinjerna (vilka partier som står nära varandra i frågan och var de går isär) och med vad översikten inte täcker.

## Begränsningar att redovisa

- Översikten bygger på riksdagsdata. Partiprogram, valmanifest, utspel i medier och överenskommelser utanför riksdagen ingår inte.
- Motioner under allmänna motionstiden speglar läget när de lämnades. Partier ändrar sig.
- Sökningen hittar dokument där orden förekommer. Förslag som formuleras med andra ord kan saknas.
- Regeringens egna publiceringar (pressmeddelanden, utredningar, uppdrag) hämtas med skillen `regeringen` när frågan kräver det.

## Fel och nätverk

Vid fel skriver skriptet `{"fel": {"typ", "meddelande", "atgard", "url"}}`. Följ `atgard`. Vid typen `natverk` når skriptet inte `data.riksdagen.se`. I chatten och Cowork behöver då domänen tillåtas: **Settings > Capabilities**, slå på **Use the internet while making files** och lägg till `data.riksdagen.se` under **Allowed websites**. På Team och Enterprise gör en administratör det i organisationens inställningar. Förklara det för användaren. Erbjud att hämta adressen i `url` med webbhämtning i stället, om ett sådant verktyg finns, och gör det först när användaren säger ja. Går data inte att hämta, säg det. Skriv aldrig en ståndpunktsöversikt ur minnet.

## Källor

Länka varje belägg till dokumentet eller voteringen på riksdagen.se (`url`) eller ange `dok_id`. Pluginen är inofficiell, så vid tveksamhet gäller originaldokumenten.
