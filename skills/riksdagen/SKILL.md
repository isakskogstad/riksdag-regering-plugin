---
name: riksdagen
description: Hämtar och granskar öppna data från Sveriges riksdag (data.riksdagen.se) med ett medföljande Python-skript. Används när användaren frågar om motioner, propositioner, betänkanden, interpellationer, skriftliga frågor och svar, protokoll, riksdagsledamöter, utskott och utskottens underlag, anföranden och debatter i kammaren, voteringar (”hur röstade partierna om …”, ”hur röstade ledamoten …”) eller riksdagens kalender (”vad händer i riksdagen i veckan”, ”när röstar riksdagen om …”), eller nämner riksdagen, ett riksmöte, ett dok_id eller en beteckning som 2025/26:FiU1. Gäller även frågor på engelska om the Swedish parliament (Riksdag), its members, votes and documents. Regeringens egna publiceringar på regeringen.se hör till skillen regeringen.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" *)
---

# Riksdagen

Hämta uppgifter om riksdagens dokument, ledamöter, utskott, anföranden, voteringar och kalender direkt från riksdagens officiella öppna API. Svara aldrig ur minnet på frågor om vad riksdagen har beslutat, vem som sitter där eller hur någon har röstat. Hämta uppgiften och ange källan.

## Köra skriptet

Skriptet ligger i `scripts/riksdagen.py` i den här skillens mapp. Kör det så här:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" <kommando> [flaggor]
```

Står `${CLAUDE_SKILL_DIR}` kvar oersatt, använd sökvägen till mappen där den här filen ligger. Kör ett skriptanrop per kommando i exakt den formen, utan `cd`, variabler eller rör (`|`). Då körs skriptet utan behörighetsfråga i Claude Code. Skriptet använder bara Pythons standardbibliotek, anropar enbart `data.riksdagen.se` med läsande GET-anrop och skriver exakt ett JSON-dokument på stdout. `--help` på skriptet och på varje kommando visar alla flaggor med exempel.

## Kommandon

Varje sökkommando ger ett id som nästa kommando tar emot.

| Behov | Kommando | Ger vidare |
| --- | --- | --- |
| Hitta dokument | `sok-dokument` | `dok_id` |
| Läsa ett dokument med text, yrkanden, beslut och bilagor | `dokument DOK_ID` | `votering_id`, relaterade `dok_id` |
| Ett utskotts läge: ledamöter, betänkanden, kommande möten | `utskott KOD` | `dok_id`, `intressent_id` |
| Vad som är nytt sedan ett datum | `nytt --sedan …` eller `--dagar N` | `dok_id` |
| Hitta ledamöter | `sok-ledamoter` | `intressent_id` |
| En ledamots profil, biografi och uppdrag | `ledamot INTRESSENT_ID` | |
| Lista anföranden i kammaren | `sok-anforanden` | `dok_id` + `anforande_nummer` |
| Läsa ett anförande i fulltext | `anforande DOK_ID NUMMER` | |
| Röster, enskilda eller summerade | `sok-voteringar` | `votering_id` |
| Resultatet av en votering per parti | `votering VOTERING_ID` | |
| Röster per block av partier i ett betänkande | `blockrostning --rm … --beteckning … --grupper …` | `votering_id` |
| Kommande debatter, beslut och utskottsmöten | `kalender` | `dok_id` |
| Kammarens dagordning en viss dag, även långt tillbaka | `dagordning DATUM` | `dok_id` |
| Vad partierna föreslår om ett ämne, i ett anrop | `partioversikt --sok …` | `dok_id` per parti |
| Ladda ner bilagor (PDF), text, html eller json | `hamta DOK_ID --ut MAPP` | filer |
| Riksdagens öppna dataset (hela årgångar som zip) | `dataset`, `hamta-dataset` | filer |
| Giltiga koder, dagens datum och aktuellt riksmöte | `referens` | |

Kör `referens` först när frågan gäller ”nu”, ”i år” eller ”det här riksmötet”, så att riksmötet (t.ex. `2025/26`) och datumen blir rätt. `referens` gör inget nätverksanrop. `referens --live` hämtar riksdagens egna kodlistor när en kod saknas.

Riksmöte anges som `2025/26` för riksdagens egna dokument. SOU, Ds, kommittédirektiv, SFS, Riksrevisionens rapporter och kommissionsdokument har i stället kalenderår: `--doktyp sou --rm 2026`. Flera riksmöten och partier kan anges kommaseparerade.

## Vanliga uppgifter

**Motioner från ett parti om ett ämne**

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-dokument --sok kärnkraft --doktyp mot --parti M --rm 2025/26
```

**Ett utskotts underlag**

`utskott MJU` ger ordförande och ledamöter, riksmötets betänkanden, kommande möten och de senaste dokumenten som hänvisats till utskottet. Fler betänkanden: `sok-dokument --doktyp bet --utskott MJU --rm 2025/26`. Filtret `--utskott` fungerar för betänkanden, motioner och yttranden. Propositioner, interpellationer och frågor går inte att filtrera på utskott. Sök dem på ämnesord i stället.

**Ett betänkande och hur kammaren röstade**

1. `sok-dokument --doktyp bet --rm 2025/26 --beteckning FiU1` ger betänkandets `dok_id`.
2. `dokument DOK_ID --utan-text` ger `utskottsforslag`: en rad per förslagspunkt med utskottets förslag, `reservation_partier`, `vinnare` och, när kammaren röstade, `rostning` (röster per parti), `rostning_totalt`, `rostning_avser` och `votering_id`. `reservationer` listar varje reservation med nummer, partier och punkt. `debatt` visar debattdag, talare och talartider. Gäller frågan bara rösterna: lägg till `--utan-debatt`, så blir svaret ungefär hälften så långt.
3. `votering VOTERING_ID --ledamoter` ger alla 349 ledamöters röster. Utan `--ledamoter` ger kommandot samma partisiffror som `rostning`. Omröstningar utan betänkande, till exempel om talmannens förslag till statsminister, har beteckningar som `1015-1`. De hittas med `sok-voteringar --rm … --gruppering votering_id` och läses med `votering` på samma sätt.

Alternativt listar `sok-voteringar --rm 2025/26 --beteckning FiU1 --gruppering votering_id` betänkandets alla voteringar. `blockrostning --rm 2025/26 --beteckning FiU1 --grupper "S,V,MP,C;M,KD,L,SD"` summerar rösterna per block i varje votering. Summeringar med `--gruppering` räknar ihop alla voteringar som matchar filtret. Använd `votering` för siffrorna i en enskild votering.

**Hur en ledamot har röstat eller vad hen har sagt**

1. `sok-ledamoter --namn "Efternamn"` ger `intressent_id`. Statsråd och tidigare ledamöter kommer med automatiskt när ingen tjänstgörande ledamot matchar namnet.
2. `sok-voteringar --intressent-id ID --rm 2025/26` för röster, `sok-anforanden --intressent-id ID` för anföranden och `sok-dokument --intressent-id ID --doktyp mot` för motioner.

**Vad som sagts i kammaren om ett ämne**

Riksdagens API har ingen fritextsökning i anföranden. Det finns fyra vägar:

- `dokument DOK_ID` på betänkandet eller interpellationen ger `debatt` med alla talare, klockslag och talartid.
- `sok-dokument --sok "ämne" --webbtv` hittar debatter om ämnet, och `sok-dokument --talare Efternamn --rm 2025/26` debatter där en person har talat.
- `sok-dokument --sok "ämne" --doktyp prot` söker i protokollen.
- `sok-anforanden --intressent-id ID` listar en talares anföranden. `--efter DATUM` och `--bara-repliker` smalnar av.

Hämta sedan texten med `anforande`.

**Frågor till statsråd**

`--doktyp ip` (interpellation), `fr` (skriftlig fråga) och `frs` (svar på skriftlig fråga). Det finns inget filter på mottagande statsråd. Sök på statsrådets titel eller namn med `--sok`, eller på frågeställaren med `--intressent-id`. `status` visar om frågan är besvarad. I `dokument` visar `intressenter` vem frågan ställdes till (`stalldtill`), vem som svarade (`besvaradav`) och vem som frågade, och `aktiviteter` visar sista svarsdatum. Skriftliga frågor besvaras skriftligt (`frs`, se `relaterade_dokument` i `dokument`). Interpellationer besvaras muntligt i en interpellationsdebatt: sök protokollet med `--doktyp prot` eller statsrådets anföranden med `sok-anforanden --intressent-id`.

**Vad som är nytt**

`nytt --dagar 7` ger nya propositioner, betänkanden, motioner, interpellationer, frågor, svar, riksdagsskrivelser och protokoll den senaste veckan, med antal per typ och de närmaste händelserna i kalendern. `--uppdaterad-sedan DATUM` tar i stället med allt som ändrats sedan datumet, till exempel betänkanden som fått beslut. Smalna av med `--utskott`, `--doktyp`, `--parti`, `--intressent-id` eller `--sok`. För återkommande bevakning över både riksdag och regering, använd skillen `bevakning`.

**Långa dokument**

`dokument` ger texten i fönster om 8 000 tecken. Finns `text.next_offset` i svaret, kör samma kommando med `--offset <next_offset>` för att läsa vidare. Höj `--max-tecken` (högst 50 000) när hela texten behövs. Saknas text (`text_saknas`) finns dokumentet som PDF under `bilagor`. Hämta den då med `hamta`.

## Filer och export

- `hamta DOK_ID --ut MAPP` laddar ner dokumentets bilagor. Saknas bilagor sparas texten. Välj med `--vad bilagor,text,html,json`. Filer över `--max-mb` (standard 100) hoppas över och redovisas under `hoppade_over`.
- `ledamot ID --bild` och `sok-ledamoter … --bilder` laddar ner porträtt.
- `--spara FIL.csv` eller `FIL.json` finns på alla listkommandon. Resultatet skrivs då till fil, och svaret blir en kort sammanfattning med antal rader, kolumner och en förhandsvisning. CSV-filerna öppnas direkt i Excel.
- `--alla` tillsammans med `--spara` hämtar samtliga träffar i `sok-dokument`, `sok-anforanden` och `nytt`, upp till `--max-traffar`.
- `dataset --sok …` listar riksdagens bulkdataset, och `hamta-dataset NAMN --packa-upp` hämtar ett. De är till för egen analys av hela årgångar. Säg hur stor filen är innan den hämtas.

Ange `--ut` och `--spara` med en mapp som användaren kommer åt: uppgiftens mapp i Cowork, katalogen för filer till användaren i chatten och arbetskatalogen i Claude Code. Utan `--ut` hamnar filerna i `riksdag-regering-underlag/riksdagen/` i arbetskatalogen. För större insamlingar med innehållsförteckning, använd skillen `samla-underlag`.

Ljud och rörlig bild laddas inte ner. `debatt` i `dokument` och i träffar från `sok-dokument --webbtv` innehåller talare, tider, `video_id` och i förekommande fall en länk till ljudet. Länken `url` leder till riksdagen.se, där debatten kan ses.

## Tolka svaren

- **dok_id** är riksdagens id för ett dokument (t.ex. `HD024126`). **Beteckning** är numret inom riksmötet (`2025/26:FiU1`, motion `2025/26:39`).
- **Motioner:** `forslag` är yrkandena, ett per rad, med utskottets förslag och kammarens beslut. `undertecknare` visar vilka som står bakom. En enskild ledamots motion är inte detsamma som partiets linje. Parti- och kommittémotioner (se `subtyp`) är det.
- **Betänkanden:** `utskottsforslag` har en rad per förslagspunkt. `reservation_partier` visar vilka partier som reserverade sig mot utskottets förslag i punkten, och `reservationer` visar vilken reservation varje parti står bakom. Partier kan stå bakom olika reservationer i samma punkt. Finns inget `votering_id` avgjordes punkten utan rösträkning, oftast med acklamation.
- **Röstningen** i en punkt ställer oftast utskottets förslag mot en av reservationerna. `rostning_avser` säger vilken. Partier bakom andra reservationer avstår då ofta, vilket inte betyder att de saknar uppfattning.
- **Voteringar:** ”Ja” betyder ja till utskottets förslag i den punkten, inte ja till en motion eller till regeringens förslag. Läs `avser` och betänkandets förslagspunkt innan en röst tolkas som för eller emot en sakfråga. Frånvaro beror ofta på kvittning och säger inget om ståndpunkten.
- **Ledamöter:** standardurvalet är de 349 som tjänstgör i kammaren nu. Statsråd är lediga från sin plats och ingår först med `--inkludera-tidigare`.
- **Kalendern** innehåller planerade händelser och ungefär en månad bakåt. Äldre dagar i kammaren ges av `dagordning ÅÅÅÅ-MM-DD` (debatterade förslag, antal reservationer, beräknad talartid) och `dagordning DATUM --typ votering`.
- **Tomt svar** kan bero på en okänd kod. API:et ger noll träffar i stället för fel vid okända dokumenttyper och utskottskoder. Skriptet lägger då `okand_kod` i svaret. Kontrollera koden med `referens`.

Fler detaljer om koder, fält och API:ets egenheter finns i `references/api.md`.

## Fel och nätverk

Vid fel skriver skriptet `{"fel": {"typ", "meddelande", "atgard", "url"}}` och avslutar med en felkod. Följ `atgard`.

| `typ` | Betyder | Gör så här |
| --- | --- | --- |
| `indata` | Ett argument är ogiltigt | Rätta enligt meddelandet, slå upp koder med `referens` |
| `saknas` | Id:t finns inte | Sök fram rätt id med ett sökkommando |
| `natverk` | Skriptet når inte `data.riksdagen.se` | Se nedan |
| `kalla` | Riksdagens API svarade med fel | Försök igen strax, förenkla frågan |

I chatten och Cowork körs skriptet i en sandlåda där bara tillåtna webbplatser kan nås. Vid `natverk`: förklara för användaren att `data.riksdagen.se` behöver tillåtas under **Settings > Capabilities** (slå på **Use the internet while making files** och lägg till domänen under **Allowed websites**; på Team och Enterprise gör en administratör det i organisationens inställningar). Erbjud att hämta adressen i `url` med webbhämtning i stället, om ett sådant verktyg finns, och gör det först när användaren säger ja. Svaret är samma JSON som skriptet skulle ha läst. Hitta aldrig på uppgifter när data inte går att hämta.

## Redovisa källor

Ange alltid `dok_id` eller `url` för det som återges, och riksmöte och datum när det spelar roll. Skilj på vad ett dokument föreslår och vad riksdagen beslutade. Pluginen är inofficiell: vid tveksamhet gäller originaldokumentet på riksdagen.se.

## Avgränsning

Pressmeddelanden, SOU, direktiv, remisser, regeringsuppdrag och andra publiceringar från regeringen.se hämtas med skillen `regeringen`. Ett ärendes hela väg från direktiv till lag följs med skillen `lagstiftningskedja`, och partiernas hållning i en sakfråga sammanställs med `partiernas-standpunkter`. Propositioner finns hos båda källorna: riksdagen har ärendets gång och beslut, regeringen.se har pressmeddelanden och bakgrund.
