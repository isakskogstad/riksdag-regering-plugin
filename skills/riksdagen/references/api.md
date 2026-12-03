# riksdagen.py – flaggor, koder och API:ets egenheter

Läs den här filen när ett kommando ger oväntat resultat, när en kod behövs eller när en flagga ska väljas. Aktuella koder ges alltid av `riksdagen.py referens`, och `--help` på varje kommando är facit för flaggorna.

## Flaggor per kommando

| Kommando | Flaggor |
| --- | --- |
| `sok-dokument` | `--sok`, `--exakt`, `--doktyp a,b`, `--subtyp`, `--rm a,b`, `--utskott`, `--beteckning`, `--nummer`, `--parti a,b`, `--intressent-id`, `--talare`, `--webbtv`, `--from`, `--tom`, `--uppdaterad-sedan`, `--facetter`, `--sortering relevans\|datum\|systemdatum\|beslutsdag\|debattdag\|publiceringsdatum\|beteckning`, `--ordning fallande\|stigande`, `--sida` (1–500), `--antal` (1–200, standard 20), `--alla`, `--max-traffar`, `--spara` |
| `dokument DOK_ID` | `--utan-text`, `--utan-debatt`, `--offset`, `--max-tecken` (500–50 000, standard 8 000) |
| `dagordning DATUM` | `--typ arbetsplenum\|votering\|interpellationsdebatt` |
| `blockrostning` | `--rm`, `--beteckning`, `--grupper "S,V;M,KD"` (högst åtta grupper, partier kommaseparerade inom gruppen) |
| `utskott KOD` | `--rm`, `--antal` (1–50, standard 10), `--spara` (bara `.json`) |
| `nytt` | `--sedan ÅÅÅÅ-MM-DD`, `--dagar N` (standard 7) eller `--uppdaterad-sedan ÅÅÅÅ-MM-DD`, `--doktyp`, `--utskott`, `--parti`, `--intressent-id`, `--sok`, `--antal` (standard 50), `--alla`, `--max-traffar`, `--spara` |
| `sok-ledamoter` | `--namn`, `--parti`, `--valkrets`, `--utskott`, `--fodelsear`, `--kon kvinna\|man`, `--sortera`, `--statistik parti\|valkrets\|kon\|fodelsear`, `--inkludera-tidigare`, `--antal` (1–400, standard 50), `--bilder`, `--storlek`, `--ut`, `--spara` |
| `ledamot INTRESSENT_ID` | `--alla-uppdrag`, `--bild`, `--storlek 80\|192\|max`, `--ut` |
| `sok-anforanden` | `--rm`, `--parti`, `--intressent-id`, `--efter ÅÅÅÅ-MM-DD`, `--exkludera-repliker`, `--bara-repliker`, `--sida`, `--antal` (1–200, standard 20), `--alla`, `--max-traffar`, `--spara` |
| `anforande DOK_ID NUMMER` | |
| `sok-voteringar` | `--rm`, `--beteckning`, `--punkt`, `--parti`, `--valkrets`, `--intressent-id`, `--rost Ja\|Nej\|Avstår\|Frånvarande`, `--gruppering votering_id\|parti\|valkrets\|namn\|iid\|bet\|rm`, `--antal` (1–1000; standard 50, eller 500 med gruppering), `--spara` |
| `votering VOTERING_ID` | `--ledamoter`, `--spara` (kräver `--ledamoter`) |
| `kalender` | `--from`, `--tom`, `--organ a,b`, `--aktivitet a,b`, `--full`, `--antal` (1–300, standard 50), `--spara` |
| `partioversikt` | `--sok` (krävs), `--rm`, `--doktyp` (standard `mot`), `--antal-per-parti` (1–20, standard 5), `--spara` |
| `hamta DOK_ID` | `--ut`, `--vad bilagor,text,html,json`, `--max-mb` (standard 100, per fil) |
| `dataset` | `--sok`, `--typ`, `--format json\|csv\|xml\|sql\|text\|html\|csvt`, `--rm`, `--antal` (standard 50), `--spara` |
| `hamta-dataset NAMN` | `--ut`, `--max-mb` (standard 500), `--packa-upp`, `--format` |
| `referens` | `--live` hämtar riksdagens egna kodlistor (dokumenttyper, organ, roller, riksmöten). Utan flaggan görs inget nätverksanrop |

Värden som tar flera koder (`--doktyp`, `--rm`, `--parti`, `--organ`, `--aktivitet`) kan anges kommaseparerade. Datum skrivs ÅÅÅÅ-MM-DD. Riksmöte skrivs ÅÅÅÅ/ÅÅ för riksdagens egna dokument och ÅÅÅÅ (kalenderår) för `sou`, `ds`, `dir`, `sfs`, `rir`, `komm` och `vpnbeslut`.

## Koder

**Dokumenttyper (`--doktyp`):** `mot` motion, `prop` proposition (skrivelser har `--subtyp skr`), `bet` betänkande, `ip` interpellation, `fr` skriftlig fråga, `frs` svar på skriftlig fråga, `prot` protokoll, `rskr` riksdagsskrivelse, `yttr` yttrande, `sou`, `ds`, `dir` kommittédirektiv, `fpm` fakta-pm om EU-förslag, `sfs` författningssamling, `rir` Riksrevisionens granskningsrapport, `rfr` rapport från riksdagen, `frsrdg` framställning eller redogörelse, `urf`, `kf-lista`, `eunprot`.

**Kammaren och utskotten:** `kam-vo` beslut, `kam-ap` debatt om förslag, `kam-ip` interpellationsdebatt, `kam-fs` frågestund, `kam-sf` statsministerns frågestund, `kam-pd` partiledardebatt, `kam-sd` särskild debatt, `kam-ud` utrikespolitisk debatt, `kam-bu` budgetdebatt, `f-lista` föredragningslista, `t-lista` talarlista, `uprotokoll` utskottens protokoll, `utskottsmöte` kallelser, `sam-ou` öppen utfrågning, `sam-se` seminarium, `komm` kommissionsdokument, `vpnbeslut` Valprövningsnämndens beslut. Den fullständiga listan ges av `referens` och `referens --live`.

**Utskott (`--utskott`):** `AU`, `CU`, `FiU`, `FöU`, `JuU`, `KU`, `KrU`, `MJU`, `NU`, `SkU`, `SfU`, `SoU`, `TU`, `UbU`, `UU`, `UFöU`, `EUN`. Äldre dokument har också historiska utskott som `BoU`, `JoU` och `LU` och sammansatta utskott som `KUU` och `CKrU`.

**Partier (`--parti`):** `S`, `M`, `SD`, `C`, `V`, `KD`, `L`, `MP` och `-` för partilösa.

**Kalenderns organ (`--organ`):** `kamm` (kammaren), `eun` och utskottskoderna. Miljö- och jordbruksutskottet heter `MjU` i kalendern och `MJU` i dokumenten. Kommandona `utskott` och `nytt` översätter själva.

**Kalenderns aktiviteter (`--aktivitet`):** `vo` beslut (votering), `ap` debatt om förslag, `fs` frågestund, `sf` statsministerns frågestund, `ip` interpellationsdebatt, `pd` partiledardebatt, `ad` aktuell debatt, `al` allmänpolitisk debatt, `bu` budgetdebatt, `ou` öppen utfrågning, `st` öppet sammanträde med flera.

## Fält i svaren

**`sok-dokument`:** `traffar`, `sida`, `sidor`, `nasta_sida` och `dokument[]` med `dok_id`, `titel`, `undertitel`, `doktyp`, `subtyp`, `rm`, `beteckning`, `datum`, `organ`, `status`, `sammanfattning`, `url`.

**`sok-dokument`** har dessutom `debattdag`, `beslutsdag`, `reservationer` och `beslutad` när de finns, `facetter` med `--facetter` och med `--webbtv` ett kort `debatt` (`debattsekunder`, `antal_anforanden`, `talare`, `ljud`).

**`dokument`:** metadata som ovan samt `publicerad`, `systemdatum`, `mottagare`, `undertecknare[]`, `intressenter[]` (`namn`, `parti`, `roll`, `intressent_id`), `uppgifter`, `forslag[]` (motionsyrkanden med `utskottet`, `kammaren`, `behandlas_i`, `behandlas_i_punkt`), `utskottsforslag[]` (`punkt`, `rubrik`, `forslag`, `beslutstyp`, `votering_id`, `reservation_partier`, `motforslag_nummer`, `vinnare`, `voteringskrav`, `rostning[]`, `rostning_totalt`, `rostning_avser`), `reservationer[]` (`nummer`, `partier[]`, `punkt`), `aktiviteter[]` (`namn`, `datum`, `status`, `kod`), `bilagor[]` (`titel`, `filtyp`, `storlek_byte`, `url`), `relaterade_dokument[]` (högst 100), `debattnamn`, `debatt` (`debattdag`, `debattsekunder`, `beslutsdag`, `anforanden[]` med `nummer`, `talare`, `parti`, `klockslag`, `sekunder`, samt `video_id` och `ljud`), `lankar` och `text` (`text`, `total_chars`, `offset`, `next_offset`).

**`dagordning`:** `datum`, `typ`, `antal_punkter` och `grupper[]` med `tid`, `rubrik`, `uppskattad_talartid_totalt` och `punkter[]` (`dok_id`, `beteckning`, `titel`, `organ`, `antal_reservationer`, `antal_motioner`, `uppskattad_talartid`, `behandlade_dokument[]`).

**`ledamot`** har `kontakt` (tjänste-e-post och i förekommande fall telefon och titlar) utöver `biografi` och `uppdrag`. Med `--bild` tillkommer `bild_fil` (sökvägen, som i `sok-ledamoter --bilder`) och `bild` (`typ`, `byte`, `kalla`). Historiska ledamöter har id i UUID-form.

**`votering`:** `votering_id`, `titel`, `behandlat_dok_id`, `rm`, `beteckning`, `punkt`, `avser`, `datum`, `utfall`, `totalt` och `per_parti[]` med `ja`, `nej`, `avstar`, `franvarande`. Med `--ledamoter` även `ledamoter[]`. Omröstningar utan betänkande, som den om talmannens förslag till statsminister, har beteckningar av typen `1015-1` och läses på samma sätt.

**`utskott`:** `utskott`, `rm`, `ledamoter[]` (med `roll`), `betankanden`, `kommande`, `senaste_dokument`, `notering`. `ledamoter` och `kommande` är alltid dagens, också med ett äldre `--rm` (`rm_notering`). En del som inte gick att hämta får ett eget `fel` i stället för att hela svaret faller.

**`nytt`:** `sedan`, `tom`, `traffar`, `per_doktyp`, `dokument[]`, `kommande[]`, `nasta_sida`.

**`hamta`:** `dok_id`, `titel`, `mapp`, `filer[]` (`fil`, `typ`, `byte`, `kalla`, `fanns_redan`) och `hoppade_over[]` (`byte`, `orsak`, `url`, `atgard`).

**Med `--spara`:** `sparad`, `format`, `bytes`, `rader`, `kolumner`, `forhandsvisning` (tre rader) och svarets övriga toppfält.

## API:ets egenheter

- **Tillfälliga anslutningsfel.** Riksdagens server nekar anslutningar i några sekunder när många anrop kommer samtidigt. Skriptet försöker fem gånger under ungefär åtta sekunder innan det svarar `natverk`. Kör anropen ett i taget.
- **Kalenderår som riksmöte.** `sou`, `ds`, `dir`, `sfs`, `rir`, `komm` och `vpnbeslut` ger noll träffar med ett riksmöte som `2025/26`. Ange året.
- **Debattdata ligger i söklistan.** Talare och talartider hämtas med ett extra anrop i `dokument`. `--utan-debatt` hoppar över det.
- **Ljud och video** ligger på en annan värd än API:et och hämtas inte. Svaren ger `video_id` och ljudlänk när sådana finns.
- **`dagordning --typ interpellationsdebatt`** listar dagens interpellationer med `dok_id`, beteckning och titel, utan talartider.
- **Vissa datamängder finns bara som dataset:** ledamöternas samlade aktivitet (Sagtochgjort), EU-förslag (kom) och riksdagens diarium. Se `dataset`.
- **Okända koder ger noll träffar, inte fel.** Det gäller dokumenttyper, utskott och kalenderns organ. Utskottsfiltret skiljer dessutom på stora och små bokstäver. Skriptet lägger `okand_kod` i svaret när en kod inte finns i dess egen lista. Kontrollera stavningen mot `referens` innan ett tomt svar tolkas som att inget finns.
- **Utskottsfiltret** fungerar för betänkanden, motioner (det utskott motionen hänvisats till) och yttranden. Propositioner, interpellationer och frågor ger noll träffar med `--utskott`.
- **Kalendern** bortser från datumparametrar i API:et, så skriptet filtrerar datumen själv. Den innehåller planerade händelser och ungefär en månad bakåt.
- **`sok-voteringar --gruppering`** summerar enskilda röster över allt som matchar filtret. En förslagspunkt kan ha flera voteringar (förberedande och huvudvotering), och då blandas de. Använd `votering` med ett `votering_id` för en enskild votering.
- **`sok-voteringar` utan filter** ger ett godtyckligt urval. Ange alltid riksmöte eller ett annat filter.
- **Anföranden** saknar fritextsökning och totalantal. `nasta_sida` visas bara när sidan är full.
- **`sok-ledamoter`** ger de 349 tjänstgörande som standard. Statsråd och tidigare ledamöter kräver `--inkludera-tidigare`, som i sin tur kräver ytterligare ett filter. Vid namnsökning utan träff utökas sökningen automatiskt.
- **`partioversikt` utan `--rm`** söker i alla riksmöten efter relevans. Ange riksmöte för aktuella ståndpunkter.
- **Dokument utan text** i API:et (`text_saknas`) finns som PDF under `bilagor`.
- **`--alla`** hämtar 200 träffar per sida upp till `--max-traffar` (standard 2 000, högst 10 000) och kräver `--spara`.

## Dataset

Datasetkatalogen har drygt 1 400 zip-filer. Samma data finns oftast i flera format (csv, json, xml, sql, text, html). De största typerna är anföranden, voteringar, betänkanden, interpellationer, motioner, propositioner, protokoll och utskottsdokument, uppdelade per riksmöte eller period. Storleken varierar från några kilobyte för ett pågående riksmöte till flera hundra megabyte för äldre samlingar av utredningar. `dataset` visar `storlek` för varje fil. Periodangivelserna skrivs på olika sätt i katalogen (`2026/27`, `201213`, `2015-2019`), och `--rm` matchar på siffrorna.

`hamta-dataset` godtar bara adresser på data.riksdagen.se. `--packa-upp` packar upp zip-filen i en undermapp och avvisar arkiv med sökvägar utanför målmappen eller orimligt stort innehåll.

## Nedladdning

- Bara adresser på `https://data.riksdagen.se/` hämtas. En omdirigering till en annan värd avbryts med fel.
- Filnamn byggs av beteckning, `dok_id` och titel, utan mellanslag och specialtecken. Långa titlar kortas vid ett ordslut.
- En fil som redan finns med samma storlek hämtas inte igen (`fanns_redan`).
- `--max-mb` gäller per fil. Stora betänkanden och budgetpropositionens bilagor kan vara tiotals megabyte.
