---
name: regeringen
description: Hämtar och granskar publiceringar från regeringen och Regeringskansliet (regeringen.se via den öppna speglingen g0v.se) med ett medföljande Python-skript. Används när användaren frågar om pressmeddelanden, propositioner, skrivelser, lagrådsremisser, SOU, Ds, kommittédirektiv, remisser, regeringsuppdrag, tal, debattartiklar eller regeringsärenden, vill veta vad regeringen, ett departement eller ett statsråd har publicerat eller beslutat (”vad har regeringen sagt om …”, ”senaste pressmeddelandena från finansministern”, ”vilka ärenden tog regeringen upp förra veckan”) eller vill ha statistik (”hur många propositioner per departement i år”). Gäller även frågor på engelska om the Swedish government and its publications. Riksdagens behandling, voteringar, motioner och ledamöter hör till skillen riksdagen.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" *)
---

# Regeringen

Hämta dokument och nyheter som regeringen och Regeringskansliet har publicerat på regeringen.se, remisser med svarsdatum och remissvar, planerade ärenden vid regeringssammanträdena och statistik över publiceringarna. Svara aldrig ur minnet på frågor om vad regeringen har publicerat eller beslutat. Hämta uppgiften och ange källan.

## Om källan

Regeringskansliet har inget eget API. Skriptet läser därför **g0v.se**, en fristående och ideellt driven spegling av regeringen.se som normalt uppdateras en gång per dygn men ibland släpar flera dygn. Det får tre följder:

- De senaste dygnens publiceringar kan saknas. `senast_uppdaterad` i svaren från `nytt` och `referens` visar när speglingen senast uppdaterades. `spegling_varning` finns med i svaren från `sok`, `nytt`, `statistik`, `arenden`, `remisser` och `referens` när den släpar två dygn eller mer. Finns varningen: säg i svaret vilken tid datat täcker, och tolka inte noll träffar som att inget har publicerats.
- Tjänsten är liten. Var sparsam: begränsa `--typer` till det frågan gäller och upprepa inte samma sökning i onödan.
- Listorna per dokumenttyp är stora. Skriptet sparar en bantad kopia i systemets temporärkatalog. Den används i sex timmar och ligger kvar tills den skrivs över eller töms med `cache --rensa`. Den första sökningen i en typ tar därför några sekunder längre än de följande. Förloppet skrivs på stderr.

## Köra skriptet

Skriptet ligger i `scripts/regeringen.py` i den här skillens mapp. Kör det så här:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" <kommando> [flaggor]
```

Står `${CLAUDE_SKILL_DIR}` kvar oersatt, använd sökvägen till mappen där den här filen ligger. Kör ett skriptanrop per kommando i exakt den formen, utan `cd`, variabler eller rör (`|`). Då körs skriptet utan behörighetsfråga i Claude Code. Skriptet använder bara Pythons standardbibliotek, gör enbart läsande GET-anrop och skriver exakt ett JSON-dokument på stdout. Det anropar `g0v.se`, och `www.regeringen.se` bara när bilagor laddas ner med `hamta`. Länkarna i svaren går till `www.regeringen.se`. `--help` på skriptet och på varje kommando visar alla flaggor med exempel.

## Kommandon

| Behov | Kommando | Ger vidare |
| --- | --- | --- |
| Söka bland regeringens dokument och nyheter | `sok` | `url` |
| Vad som är nytt sedan ett datum | `nytt --sedan …` eller `--dagar N` | `url` |
| Läsa en sida: ingress, text, bilagor och genvägar | `dokument URL` | bilagornas `url` |
| Remisser med sista svarsdag, öppna eller alla | `remisser`, `remisser --oppna` | `url` |
| Lista ett dokuments bilagor och genvägar | `bilagor URL` (`--matcha ord`) | |
| Ladda ner bilagor (PDF) och sidtexten | `hamta URL --ut MAPP` | filer |
| Räkna dokument per departement, statsråd, ämne, typ, månad eller år | `statistik --gruppering …` | |
| Följa ett ärende från direktiv till lag | `kedja URL` | `url` per steg |
| Söka planerade ärenden vid regeringssammanträdena | `arenden` | |
| Dokumenttyper, departement, statsråd och senaste uppdatering | `referens` (`--amnen` för ämnesorden) | |
| Visa eller tömma den lokala cachen | `cache`, `cache --rensa` | |

## Söka

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" sok --sok "elpris" --typer pressmeddelanden --from 2026-06-01
```

- Ange alltid `--typer` när frågan pekar ut en dokumenttyp. Utan `--typer` söks tolv vanliga typer (pressmeddelanden, propositioner, skrivelser, lagrådsremisser, SOU, Ds, kommittédirektiv, remisser, regeringsuppdrag, tal, debattartiklar och artiklar), vilket kräver fler och större hämtningar. Övriga typer, som `rapporter`, `faktapromemorior` och `overenskommelser`, måste anges uttryckligen. `referens` listar alla nycklar.
- Sökningen är **ordagrann**: alla sökord måste finnas i titel, beteckning eller sammanfattning. Pröva flera böjningsformer (`elpris`, `elpriser`, `elpriserna`) vid få träffar. Sökningen görs inte i dokumentens fulltext.
- En exakt beteckning ger träff oavsett hur den skrivs: `--sok "prop. 2025/26:1"`, `--sok "SOU 2025:113"`, `--sok "dir. 2025:62"`. Exakta träffar kommer först, men en kort beteckning matchar också längre nummer som börjar likadant.
- `--departement` matchar hela eller en del av namnet (`finans`, `Utbildningsdepartementet`).
- `--statsrad` matchar på **personnamn** (`Svantesson`, `Gunnar Strömmer`). Titlar som ”finansministern” finns inte i datat, och `referens` listar bara namn: `avsandare_senaste_90_dagarna` visar vilka som publicerar nu, med datum för senaste pressmeddelande, och `statsrad_och_avsandare` alla genom åren. Avgör aldrig ur minnet vem som har en post. Kör `sok --typer pressmeddelanden --departement <departement> --antal 10`, läs `avsandare` och rubrikerna, och bekräfta titeln i ett pressmeddelandes text om det behövs. Säg vilket namn som användes.
- `--amne` matchar regeringen.se:s egna ämnesord (`jordbruk`, `skola`, `energi`). `referens --amnen` listar dem. Ämnesord sätts av webbplatsen och täcker inte allt, så komplettera med `--sok` när fullständighet är viktig.
- `--webbtv` begränsar till sidor med webbsändning, främst pressträffar. Träffarna har då `webbtv: true`. Själva sändningen ses på sidan på regeringen.se.
- Träffar i titeln kommer först, därefter nyast först. Bläddra med `--offset` (se `nasta_offset` i svaret).
- `kunde_inte_hamtas` i svaret listar typer vars lista inte gick att hämta. Säg det till användaren i stället för att tolka resultatet som fullständigt.

## Vad som är nytt

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" nytt --typer pressmeddelanden --dagar 7 --statsrad Svantesson
```

`nytt` ger allt som publicerats eller uppdaterats sedan ett datum, nyast först, med antal per typ. Samma filter som `sok`. Ange `--typer pressmeddelanden` när bara pressmeddelanden efterfrågas, eftersom det bara kräver en lista. För återkommande bevakning över både regering och riksdag, använd skillen `bevakning`.

## Läsa och ladda ner

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" dokument "https://www.regeringen.se/pressmeddelanden/…/"
```

`dokument` tar `url` från en sökträff. Bara adresser på regeringen.se (eller samma sida på g0v.se) godtas. Långa sidor levereras i fönster om 8 000 tecken: finns `next_offset` i svaret, kör igen med `--offset <next_offset>`.

Svaret har två textdelar som hör ihop. `ingress` är sidans inledning och `text` är brödtexten. Speglingens brödtext saknar oftast ingressen, så läs alltid båda. Står samma stycke också först i `text`, återge det en gång. För reseavrådan och en del korta sidor finns hela innehållet i `ingress`. `genvagar` är sidans länkar till relaterade sidor, filer och externa webbplatser, och `bilagor` är de bifogade filerna.

Pressmeddelanden, tal och artiklar finns i sin helhet i `ingress` och `text`. För propositioner, SOU, Ds, direktiv och uppdrag innehåller sidan bara en kort beskrivning, och själva dokumentet ligger som PDF under `bilagor`. Då finns tre vägar:

1. `hamta URL --ut MAPP` laddar ner bilagorna från regeringen.se och sparar sidtexten som Markdown. Läs sedan PDF-filen med de vanliga filverktygen. Högst 25 filer hämtas per anrop (`--max-filer`), och filer över `--max-mb` (standard 100) hoppas över. Det som inte hämtades redovisas under `ej_hamtade` och `hoppade_over`. Välj bland många bilagor med `--matcha ord`, till exempel en remissinstans namn. Budgetpropositionen har ett trettiotal bilagor och en remiss kan ha flera hundra remissvar: hämta bara det som efterfrågas.
2. Propositioner, SOU, Ds och direktiv finns ofta med fulltext hos riksdagen (skillen `riksdagen`, `sok-dokument --doktyp prop|sou|ds|dir`).
3. Ge användaren länken till bilagan.

Ange `--ut` med en mapp som användaren kommer åt: uppgiftens mapp i Cowork, katalogen för filer till användaren i chatten och arbetskatalogen i Claude Code. Utan `--ut` hamnar filerna i `riksdag-regering-underlag/regeringen/` i arbetskatalogen.

## Remisser

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" remisser --oppna --departement finans
```

`remisser` listar remisser med `sista_svarsdag`, `oppen` och antal bilagor, nyast först. `--oppna` ger bara dem som fortfarande går att svara på. Filtrera med `--departement`, `--amne`, `--sok` och `--dagar` eller `--from` och `--tom`. Svarsdatumet läses ur varje remissida, så kommandot gör ett anrop per listad remiss första gången och högst 60 per körning. `genomsokta` visar hur många sidor som lästes. Saknas `sista_svarsdag` står datumet inte på sidan.

Remissvaren ligger som bilagor på remissens sida. Lista dem med `bilagor URL`, sök fram en instans med `bilagor URL --matcha "Sveriges Kommuner"` och hämta med `hamta URL --matcha …`. Remissinstanserna står i bilagan som brukar heta ”Remissinstanser”.

## Statistik och export

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" statistik --typer propositioner --from 2026-01-01 --gruppering departement
```

`--gruppering` är `departement`, `statsrad`, `amne`, `typ`, `manad` eller `ar`, med samma filter som `sok`. Ett dokument med två avsändande departement räknas en gång för varje. Ange tydliga datumgränser och redovisa dem tillsammans med siffrorna.

`--spara FIL.csv` eller `FIL.json` finns på `sok`, `nytt`, `remisser`, `arenden`, `statistik` och `bilagor`. Resultatet skrivs då till fil, och svaret blir en kort sammanfattning. Med `--alla` sparas samtliga träffar i stället för en sida. CSV-filerna öppnas direkt i Excel. För större insamlingar med innehållsförteckning, använd skillen `samla-underlag`.

## Regeringsärenden

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" arenden --departement finans --from 2026-11-23 --tom 2026-11-29
```

Planerade ärenden på föredragningslistan till regeringens veckovisa sammanträden: rubrik, departement, föredragande statsråd, diarienummer, vecka och datum. Filtrera med `--sok`, `--departement`, `--statsrad`, `--diarienummer`, `--ar`, `--vecka`, `--from` och `--tom`. Förteckningen visar vad som var planerat och är inget bevis för att beslutet fattades eller hur det blev. Skriv därför ”stod på föredragningslistan”, inte ”regeringen beslutade”. Den innehåller bara rubriker och täcker sammanträden från hösten 2024. `tacker_sammantraden` i svaret anger den exakta perioden. Äldre förteckningar finns som PDF via `sok --typer arendeforteckningar`.

## Lagstiftningskedjor

Träffar med `har_lagstiftningskedja` kan skickas till `kedja URL`, som visar ärendets steg från kommittédirektiv via utredning, remiss, lagrådsremiss och proposition till riksdagsbeslut och SFS. För ett fullständigt svar som även tar med riksdagens behandling och voteringar, använd skillen `lagstiftningskedja`.

## Tolka svaren

- `publicerad` är publiceringsdatum på regeringen.se, inte dagen för regeringens beslut.
- `departement` och `avsandare` återges som regeringen.se anger dem. `avsandare` är statsråd, ”Regeringen” eller ”Regeringskansliet”.
- `beteckning` finns för propositioner, skrivelser, SOU, Ds och direktiv. Remisser och regeringsuppdrag har i stället `diarienummer`. Pressmeddelanden, tal och debattartiklar har ingetdera.
- Täckningen bakåt i tiden skiljer sig mellan dokumenttyperna. Pressmeddelanden finns i full omfattning först från 2023. Kontrollera med `statistik --typer <typ> --gruppering ar` innan avsaknad av träffar tolkas som att inget publicerades.
- Ett pressmeddelande beskriver vad regeringen säger sig göra. Vad riksdagen sedan beslutade står i riksdagens data.

Fler detaljer om dokumenttyper, täckning och fällor finns i `references/kalla.md`.

## Fel och nätverk

Vid fel skriver skriptet `{"fel": {"typ", "meddelande", "atgard", "url"}}` och avslutar med en felkod. Följ `atgard`.

| `typ` | Betyder | Gör så här |
| --- | --- | --- |
| `indata` | Ett argument är ogiltigt | Rätta enligt meddelandet, slå upp nycklar med `referens` |
| `saknas` | Sidan finns inte hos g0v.se, eller saknar kedja | Kontrollera adressen; mycket nya sidor kan saknas |
| `natverk` | Skriptet når inte `g0v.se` eller `www.regeringen.se` | Se nedan |
| `kalla` | Källan svarade med fel | Försök igen senare, smalna av `--typer` |

I chatten och Cowork körs skriptet i en sandlåda där bara tillåtna webbplatser kan nås. Vid `natverk`: förklara för användaren att domänen i felmeddelandet behöver tillåtas under **Settings > Capabilities** (slå på **Use the internet while making files** och lägg till `g0v.se`, och för bilagor `www.regeringen.se`, under **Allowed websites**; på Team och Enterprise gör en administratör det i organisationens inställningar). Erbjud att hämta enskilda sidor med webbhämtning i stället, antingen adressen i `url` eller sidan på regeringen.se, och gör det först när användaren säger ja. Listorna är för stora för webbhämtning, så sökning och statistik kräver att skriptet når nätet. Hitta aldrig på uppgifter när data inte går att hämta.

## Redovisa källor

Ange alltid `url` till sidan på regeringen.se och beteckningen eller diarienumret när det finns. Säg att uppgifterna kommer från regeringen.se via g0v.se och när speglingen uppdaterades, när aktualiteten spelar roll. Pluginen är inofficiell: vid tveksamhet gäller originalet på regeringen.se.
