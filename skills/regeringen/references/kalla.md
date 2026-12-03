# regeringen.py – källan, flaggorna och fällorna

Läs den här filen när en sökning ger oväntat resultat, när täckningen ifrågasätts eller när en flagga ska väljas. `--help` på varje kommando är facit för flaggorna, och `referens` ger aktuella typer, departement och statsråd.

## Så hänger källorna ihop

| Vad | Varifrån | När |
| --- | --- | --- |
| Listor per dokumenttyp med titel, datum, avsändare, ämnen, sammanfattning, beteckning och bilagelänkar | `g0v.se/<typ>.json` | `sok`, `nytt`, `statistik`, `bilagor` |
| En sidas text som Markdown | `g0v.se/<sökväg>.md` | `dokument`, `hamta --vad text` |
| Lagstiftningskedjor | `g0v.se/api/chains.json` | `kedja` |
| Alla sidor i en fil (90 MB) | `g0v.se/api/items.json` | används inte, eftersom typlistorna innehåller samma sidor |
| Regeringsärenden | `g0v.se/api/regeringsarenden.json` | `arenden` |
| Koder för departement, statsråd och ämnen samt senaste uppdatering | `g0v.se/api/codes.json`, `api/latest_updated.json` | alla kommandon |
| Bilagor, oftast PDF | `www.regeringen.se/contentassets/…` | bara `hamta` |

g0v.se är ett ideellt projekt från Civic Tech Sweden som normalt speglar regeringen.se en gång per dygn. Uppdateringen kan utebli i flera dygn. `sok`, `nytt`, `statistik`, `arenden`, `remisser` och `referens` svarar då med `senast_uppdaterad` och `spegling_varning`. Sökning och filtrering görs lokalt i de nedladdade listorna. Inga sökord skickas till någon server.

## Cache och svarstider

Listorna är stora: från under en megabyte för tal och debattartiklar till ungefär 30 MB för remisser. De hämtas komprimerade, och en bantad kopia sparas i `riksdag-regering-cache` i systemets temporärkatalog. Kopian används i sex timmar och ligger kvar tills den skrivs över eller töms.

- En sökning i en enda typ tar några sekunder första gången och bråkdelen av en sekund därefter.
- En standardsökning i alla tolv typer hämtar ungefär 11 MB första gången, och cachen för dem tar ungefär 50 MB på disk.
- `kedja` behöver kedjefilen och de typlistor som dokumenten i kedjan tillhör, och tar därför längst tid första gången.
- `--ingen-cache` hämtar på nytt. `cache` visar vad som ligger sparat och `cache --rensa` tömmer.

## Flaggor per kommando

| Kommando | Flaggor |
| --- | --- |
| `sok` | `--sok`, `--typer a,b`, `--departement`, `--statsrad`, `--amne`, `--webbtv`, `--from`, `--tom`, `--antal` (1–100, standard 20), `--offset`, `--alla`, `--max-traffar` (standard 5 000), `--spara` |
| `nytt` | `--sedan ÅÅÅÅ-MM-DD` eller `--dagar N` (standard 7), `--typer`, `--departement`, `--statsrad`, `--amne`, `--sok`, `--antal` (standard 50), `--offset`, `--alla`, `--max-traffar`, `--spara` |
| `dokument URL` | `--offset`, `--max-tecken` (500–50 000, standard 8 000) |
| `remisser` | `--oppna`, `--departement`, `--amne`, `--sok`, `--dagar` (standard 180) eller `--from`, `--tom`, `--antal` (standard 30, högst 60), `--spara` |
| `bilagor URL` | `--matcha`, `--spara` |
| `hamta URL` | `--ut`, `--vad bilagor,text,genvagar` (standard bilagor och text), `--matcha`, `--max-filer` (standard 25, högst 500), `--max-mb` (standard 100, per fil) |
| `statistik` | `--gruppering departement\|statsrad\|amne\|typ\|manad\|ar` (krävs) och samma filter som `sok`, `--spara` |
| `kedja URL` | |
| `arenden` | `--sok`, `--departement`, `--statsrad`, `--diarienummer`, `--ar`, `--vecka`, `--from`, `--tom`, `--antal` (1–200, standard 20), `--offset`, `--alla`, `--spara` |
| `referens` | `--amnen` |
| `cache` | `--rensa` |

`--ingen-cache` fungerar på alla kommandon. Ogiltiga datum och `--from` senare än `--tom` ger indatafel. Noll träffar med `--statsrad` eller `--departement` får en `notering` om hur namnen matchas. `--alla` kräver `--spara` och kan inte kombineras med `--antal` eller `--offset`.

## Dokumenttyper

Standardtyper vid sökning: `pressmeddelanden`, `propositioner`, `skrivelser`, `lagradsremisser`, `sou`, `ds`, `kommittedirektiv`, `remisser`, `regeringsuppdrag`, `tal`, `debattartiklar`, `artiklar`.

Övriga, som måste anges med `--typer`: `forordningsmotiv`, `internationella_overenskommelser`, `regeringsarenden`, `rapporter`, `uttalanden`, `overenskommelser`, `faktapromemorior`, `informationsmaterial`, `kommenterade_dagordningar`, `ud_avrader`, `arendeforteckningar`, `bistandsstrategier`, `mr_granskningar`, `sakrad`.

## Fält i svaren

**`sok` och `nytt`:** `traffar`, `visar`, `offset`, `nasta_offset`, `kunde_inte_hamtas` och `dokument[]` med `titel`, `beteckning`, `diarienummer`, `typ`, `publicerad`, `uppdaterad`, `departement[]`, `avsandare[]`, `amnen[]`, `sammanfattning`, `url`, `antal_bilagor`, `har_lagstiftningskedja`, `webbtv`, `antal_genvagar`. `nytt` har dessutom `sedan`, `tom`, `per_typ` och `senast_uppdaterad`.

**`dokument`:** `titel`, `url`, `format`, `ingress`, `text`, `total_chars`, `offset`, `next_offset`, `typ`, `publicerad`, `uppdaterad`, `beteckning` eller `diarienummer`, `departement[]`, `avsandare[]`, `amnen[]`, `webbtv`, `genvagar[]` (`namn`, `url`, `slag`: sida, fil eller extern), `bilagor[]` och för remisser `sista_svarsdag` och `antal_remissvar`. Sidor som inte finns i någon lista ger bara text.

**`remisser`:** `idag`, `traffar`, `visar`, `genomsokta` och `remisser[]` med `titel`, `diarienummer`, `publicerad`, `sista_svarsdag`, `oppen`, `antal_bilagor`, `departement[]`, `url`, `har_lagstiftningskedja`.

**`bilagor`:** `titel`, `url`, `beteckning`, `typ`, `antal_bilagor` och `bilagor[]` med `namn`, `filtyp`, `storlek_text`, `url`.

**`hamta`:** `url`, `titel`, `beteckning`, `mapp`, `filer[]` (`fil`, `typ`, `byte`, `kalla`, `fanns_redan`), `hoppade_over[]` (`url`, `byte`, `anledning`) och `ej_hamtade` (`antal`, `tips`) när fler bilagor fanns än `--max-filer`. `notering` finns när ingen bilaga matchade `--matcha`.

**`kedja`:** `url`, `antal_kedjor`, `visar` och `kedjor[].faser[].aktorer[].steg[].dokument[]`. Dokumenten har `titel`, `beteckning` eller `diarienummer`, `datum`, `url` och vid behov `efterfragat` och `harledd`. `pagaende` ligger på fasen, inte på dokumentet.

**`arenden`:** `traffar`, `tacker_sammantraden` och `arenden[]` med `arende`, `sammantrade`, `departement`, `statsrad`, `ar`, `vecka`, `arendenummer`, `diarienummer`, `handlaggare`, `forteckning`.

**`statistik`:** `antal_dokument`, `gruppering`, `kunde_inte_hamtas`, `grupper[]` med `grupp` och `antal`.

## Fällor i datat

- **Statsråd anges med namn, inte titel.** Avsändarna är personnamn samt ”Regeringen” och ”Regeringskansliet”. Det finns ingen kod för ”finansminister”. Listan `statsrad_och_avsandare` i `referens` bygger på avsändarna i pressmeddelandena genom alla år. `avsandare_senaste_90_dagarna` visar vilka som publicerar nu, med datum för senaste pressmeddelande. En avsändare som inte längre är statsråd finns kvar i den första listan.
- **Beteckning saknas ofta.** Pressmeddelanden, tal och debattartiklar har ingen. Lagrådsremisser har det sällan. Remisser och regeringsuppdrag har diarienummer i stället. Sök då på ord i titeln.
- **Korta beteckningar matchar längre.** `prop. 2025/26:1` matchar även 2025/26:10–19. Den exakta träffen kommer först.
- **Platshållardatum.** En del äldre lagrådsremisser och Ds har datum som 2000-01-01 eller 1995-01-01. Lita inte på datumordningen för äldre material i de typerna.
- **Sammanfattningen** är sidans ingress och kan i enstaka fall höra till fel dokument. Kontrollera mot titeln och sidan innan den citeras.
- **Ingressen ligger för sig.** Speglingens Markdown börjar oftast efter ingressen, så `dokument` lämnar den separat i `ingress`. För en del sidor, till exempel propositioner, står samma stycke också först i `text`: återge det då en gång. För reseavrådan ligger nästan allt innehåll i `ingress`.
- **Regeringsärenden är planerade ärenden.** De kommer från föredragningslistorna och visar inte om eller hur regeringen beslutade.
- **Remisser har många bilagor.** I genomsnitt ett fyrtiotal och som mest flera hundra, eftersom remissvaren ligger där. Använd `--matcha` och `--max-filer`.
- **Sista svarsdag** läses ur remissidans text och saknas för enstaka remisser där datumet inte står på sidan.
- **Webb-tv** är en märkning på sidan. Sändningen finns bara på regeringen.se och ingår inte i datat.
- **Enstaka sidor finns inte i någon lista**, till exempel ett tiotal sidor under ”Regeringens politik”. De kan läsas med `dokument URL` men hittas inte med `sok`.
- **Sidtexten är inte dokumentet.** För propositioner, utredningar och direktiv innehåller Markdown-sidan bara ingress och länkar. Själva texten finns i bilagorna.
- **Täckning.** Pressmeddelanden finns från 2014 men i liten omfattning före 2022 och i full omfattning från 2023. Debattartiklar finns från 2022. SOU går tillbaka till 1921. Regeringsärenden finns från hösten 2024.
- **Dagens publiceringar** kommer med först vid nästa uppdatering av speglingen.
- **Ett dokument kan ha flera departement och ämnen.** I `statistik` räknas det en gång per grupp, så summan av grupperna kan överstiga `antal_dokument`.

## Nedladdning

- Bilagor hämtas bara från `https://www.regeringen.se/`. Omdirigeringar till andra värdar följs inte.
- Skriptet uppger sig för vad det är i sin User-Agent. Svarar regeringen.se med en HTML-sida i stället för filen sparas ingenting, och länken redovisas under `hoppade_over`.
- Filnamn byggs av beteckning, titel och bilagans namn, utan mellanslag och specialtecken.
- En fil som redan finns med samma storlek hämtas inte igen (`fanns_redan`).
- Skriptet pausar en halv sekund mellan filerna. Hämta inte fler bilagor än som efterfrågas.
