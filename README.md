# Riksdag & Regering – inofficiell plugin för Claude

Ger Claude systematisk åtkomst till öppna data från Sveriges riksdag och från regeringen och Regeringskansliet. Fråga på vanlig svenska och få källbelagda svar, bevaka det som är nytt, följ ett ärende från direktiv till lag och ladda ner dokument och listor till en ordnad mapp.

**Inofficiell.** Pluginen är ett fristående projekt med öppen källkod. Den kommer inte från, och är inte godkänd av, Sveriges riksdag, Riksdagsförvaltningen, regeringen eller Regeringskansliet.

Pluginen består av skills med Python-skript, kommandon och två agenter. Den har ingen MCP-server och inga hooks, så ingenting körs automatiskt: skripten körs bara när Claude ombeds hämta något. Den installerar ingenting och kräver varken konto eller nycklar.

## Vem den är till för

- **Journalister och nyhetsbevakare** som vill se vad ett statsråd, ett departement eller ett utskott har publicerat och vad som står på tur.
- **Den som följer ett sakområde**, till exempel jordbruk, skola eller energi, och vill ha utskottets betänkanden, regeringens utredningar och uppdrag samlade.
- **Utredare, analytiker och påverkansaktörer** som behöver följa lagstiftningsärenden, jämföra partiernas förslag och ta fram underlag med källor.
- **Forskare och studenter** som vill ha listor som CSV, röster per ledamot eller riksdagens öppna dataset.
- **Intresserade medborgare** som vill veta vad riksdagen beslutade, vem som representerar dem och hur de har röstat.

## Kom igång

1. Lägg till pluginen i Claude (se [Installera](#installera)).
2. Skriv `/riksdag-regering:kom-igang`, eller fråga ”vad kan pluginen Riksdag & Regering?”. Claude kontrollerar då att datakällorna går att nå och visar exempel.
3. Ställ din fråga på vanlig svenska. Rätt skill väljs automatiskt.

I chatten och Cowork behöver tre webbplatser vara tillåtna för att skripten ska nå sina källor. Se [Nätverksåtkomst](#nätverksåtkomst-i-chatten-och-cowork).

## Skills

| Skill | Används för |
| --- | --- |
| `kom-igang` | Introduktion, anslutningskontroll och exempel för olika användare |
| `riksdagen` | Motioner, propositioner, betänkanden med reservationer och röster per parti, interpellationer, frågor och svar, protokoll, ledamöter, utskott, debatter med talare och talartider, anföranden, voteringar, kalender och dagordningar |
| `regeringen` | Pressmeddelanden, propositioner, SOU, Ds, kommittédirektiv, lagrådsremisser, remisser, regeringsuppdrag, tal och debattartiklar från regeringen.se, öppna remisser med svarsdatum och remissvar, planerade regeringsärenden och statistik per departement, statsråd, ämne och period |
| `bevakning` | Vad som är nytt sedan sist för det man följer – ett statsråd, ett departement, ett utskott eller ett sakområde – och vad som står på tur |
| `samla-underlag` | Nedladdning av PDF-bilagor, dokumenttexter, porträtt och dataset samt export av listor till CSV och JSON, i en mapp med innehållsförteckning |
| `lagstiftningskedja` | Ett ärendes väg från kommittédirektiv och utredning via remiss, lagrådsremiss och proposition till riksdagsbeslut och lag |
| `partiernas-standpunkter` | Vad partierna tycker i en sakfråga, belagt med motionsyrkanden, reservationer och röster |

Skillsen kan också anropas direkt, till exempel `/riksdag-regering:bevakning` eller `/riksdag-regering:lagstiftningskedja`.

## Kommandon

Kommandon är genvägar för uppgifter man startar medvetet. De använder skillsen ovan.

| Kommando | Gör |
| --- | --- |
| `/riksdag-regering:morgonkoll` | Vad som hänt det senaste dygnet och vad som står på dagens agenda |
| `/riksdag-regering:veckorapport` | Källbelagd sammanfattning av veckan för ett område, med vad som väntar |
| `/riksdag-regering:ledamot` | Profil för en ledamot eller ett statsråd: uppdrag, motioner, anföranden och röster |
| `/riksdag-regering:utskott` | Ett utskotts ledamöter, aktuella betänkanden, nya motioner och kommande möten |
| `/riksdag-regering:votering` | Hur partierna röstade om ett betänkande eller i en sakfråga, och vad omröstningen gällde |
| `/riksdag-regering:faktakoll` | Kontroll av påståenden i en text mot riksdagens och regeringens egna dokument |

I chatten laddas kommandon som skills och används när frågan passar. I Cowork och Claude Code skrivs de som ovan.

## Agenter

| Agent | Gör |
| --- | --- |
| `utredare` | Större genomgångar som kräver många sökningar och flera dokument, med ett källbelagt underlag som resultat |
| `faktagranskare` | Faktakoll av en hel text: varje påstående prövas mot primärkällan och bedöms |

Agenterna laddas i Cowork och Claude Code. I chatten görs samma arbete direkt med skillsen, och ingen funktion är beroende av en agent.

## Exempel på frågor

- Vad är nytt från Finansdepartementet sedan i måndags?
- Visa utrikesministerns pressmeddelanden den senaste månaden.
- Ge mig alla betänkanden från miljö- och jordbruksutskottet det här riksmötet som en Excel-lista.
- Hur röstade partierna om finansutskottets betänkande FiU1?
- Vilka motioner om kärnkraft har Moderaterna lagt under riksmötet 2025/26?
- Följ propositionen om en ny socialtjänstlag från direktiv till lag.
- Vad tycker riksdagspartierna om vinster i skolan?
- Hur många propositioner har varje departement lämnat i år?
- Ladda ner propositionen med bilagor som pdf.

## Vad pluginen kör, skickar och hämtar

Skillsen ber Claude köra två medföljande Python-skript, `riksdagen.py` och `regeringen.py`, som ligger i mappen `scripts/` i varje skill som använder dem (kopiorna är identiska, eftersom varje skill ska fungera för sig). Skripten använder enbart Pythons standardbibliotek och gör bara läsande HTTPS-anrop (GET) till tre värdar:

| Värd | Vad som hämtas | Vad som skickas |
| --- | --- | --- |
| `data.riksdagen.se` | Riksdagens officiella öppna data: dokument, ledamöter, voteringar, anföranden, kalender, bilagor, porträtt och dataset | Sökparametrar i adressen: sökord, dokumenttyp, riksmöte, parti, utskott, datum samt id för dokument, ledamot och votering |
| `g0v.se` | En fristående, ideellt driven spegling av regeringen.se som uppdateras en gång per dygn (Regeringskansliet har inget eget API): listor per dokumenttyp, sidor som Markdown, lagstiftningskedjor och regeringsärenden | Ingenting utöver adressen till den lista eller sida som hämtas. Sökning och filtrering sker lokalt |
| `www.regeringen.se` | Bilagor (oftast PDF) till regeringens dokument, och bara när användaren ber om att få dem nedladdade | Ingenting utöver bilagans adress |

Länkarna i svaren pekar på `www.riksdagen.se` och `www.regeringen.se` så att uppgifterna kan kontrolleras mot källan. Om skripten inte når nätet kan Claude erbjuda att hämta enskilda publika adresser på samma webbplatser med sin vanliga webbhämtning. Det görs först när användaren har sagt ja.

Därutöver gäller:

- Inga uppgifter om användaren, konversationen eller användarens filer skickas någonstans.
- Inga nycklar, lösenord eller miljövariabler med hemligheter läses.
- Filer skrivs bara på två ställen: nedladdade dokument och exporterade listor i den mapp som användaren eller Claude anger (annars `riksdag-regering-underlag/` i arbetskatalogen), och en cache med publika listor och nyligen lästa sidor från g0v.se i systemets temporärkatalog (`riksdag-regering-cache`). Cachen sparar g0v.se från onödiga anrop. Den används i sex timmar, ligger kvar tills den skrivs över och töms med `regeringen.py cache --rensa`.
- Inget installeras, ingen kod laddas ned eller körs utöver de medföljande skripten, och skripten startar inga andra program.
- En bevakning kan sparas som en liten JSON-fil i användarens egen mapp. Den skrivs av Claude på användarens begäran och innehåller bara urvalet och datum för senaste körning.

## Nätverksåtkomst i chatten och Cowork

I Claude Code körs skripten på den egna datorn med datorns vanliga nätverk. I chatten och i Cowork körs de i Claudes sandlåda, där nätverket styrs av inställningarna under **Settings > Capabilities**:

1. Slå på **Use the internet while making files**.
2. Välj **Manage** vid **Allowed websites** och lägg till `data.riksdagen.se`, `g0v.se` och `www.regeringen.se`.

På Team och Enterprise gör en administratör motsvarande i **Organization settings > Capabilities** (**Allow network egress** och **Additional allowed domains**).

Om en domän är blockerad svarar skriptet med ett tydligt fel som säger vilken domän som saknas och vilken adress det gällde, så att Claude kan förklara vad som behöver ändras. `/riksdag-regering:kom-igang` gör kontrollen åt dig.

## Källor och begränsningar

- **Riksdagen:** officiella data som uppdateras löpande. Kalendern innehåller planerade händelser och ungefär en månad bakåt; äldre dagar i kammaren hämtas som dagordning. Riksdagens API har ingen fritextsökning i anföranden, så debatter om ett ämne hittas via betänkandet, protokollen eller talaren. Ljud och video från debatterna laddas inte ner. Svaren ger talare, tider och länk till riksdagen.se.
- **Regeringen:** g0v.se uppdateras en gång per dygn, så dagens publiceringar kan saknas. Sökningen är ordagrann och görs i titel, beteckning och sammanfattning, inte i dokumentens fulltext. Täckningen bakåt i tiden skiljer sig mellan dokumenttyperna, och regeringsärenden finns från hösten 2024. Listorna är stora, så den första sökningen efter en uppdatering tar några sekunder längre än de följande.
- Uppgifterna återges som källorna lämnar dem. Kontrollera viktiga uppgifter mot originaldokumentet via länken i svaret.

## Personuppgifter

Se även `PRIVACY.md` för hela integritetspolicyn.

Pluginen hanterar offentliga uppgifter om förtroendevalda och statsråd så som riksdagen och regeringen själva publicerar dem: namn, parti, valkrets, uppdrag, biografi, tjänste-e-post, porträtt, anföranden och röster. Regeringsärenden kan innehålla namn på föredragande statsråd och handläggare. Pluginen samlar inte in, lagrar eller skickar några uppgifter om den som använder den.

## Installera

**Claude (webb och dator) och Cowork:** öppna **Customize > Plugins**, välj **Add > Add marketplace** och ange `https://github.com/isakskogstad/riksdag-regering-plugin`. Installera sedan Riksdag & Regering från listan.

**Claude Code:**

```bash
claude plugin marketplace add isakskogstad/riksdag-regering-plugin
```

```bash
claude plugin install riksdag-regering@riksdag-regering-plugin
```

## Utveckla och testa lokalt

Kör Claude Code med pluginmappen:

```bash
claude --plugin-dir /sökväg/till/riksdag-regering-plugin
```

Skripten kan också köras direkt och svarar med JSON:

```bash
python3 skills/riksdagen/scripts/riksdagen.py sok-dokument --sok kärnkraft --doktyp mot --parti M --antal 3
```

```bash
python3 skills/regeringen/scripts/regeringen.py nytt --typer pressmeddelanden --dagar 7
```

Testerna körs utan nätverk:

```bash
python3 -m unittest discover -s tests
```

Skripten finns i en kopia per skill, eftersom varje skill ska fungera för sig. Ändra bara originalen i `skills/riksdagen/scripts/` och `skills/regeringen/scripts/` och synka sedan kopiorna:

```bash
python3 tests/sync_scripts.py
```

Mappen `evals/` innehåller eval-fall som jämför Claudes svar med och utan pluginen. De anropar de riktiga källorna och kör Claude, så de kostar användning:

```bash
claude plugin eval . --allow-tools Bash Write
```

Krav: Python 3.9 eller senare. Inga paket behöver installeras.

## Licens

MIT, se `LICENSE`. Källkod, ärenden och förslag: <https://github.com/isakskogstad/riksdag-regering-plugin>. Riksdagens och regeringens dokument är offentliga handlingar. g0v.se är ett ideellt projekt från Civic Tech Sweden.

## English summary

Unofficial, open-source Claude plugin for Swedish parliament (Riksdag) and government open data. It is not affiliated with or endorsed by the Swedish Riksdag or the Government Offices of Sweden. The plugin consists of skills, commands and two agents, with no hooks and no MCP server, so nothing runs automatically. The skills ask Claude to run two bundled Python scripts (standard library only, no package installs, no credentials). The scripts make read-only HTTPS GET requests to exactly three hosts: `data.riksdagen.se` (the Riksdag's official open data API; search parameters are sent in the query string), `g0v.se` (a volunteer-run daily mirror of regeringen.se; only the path of the requested list or page is sent, filtering happens locally) and `www.regeringen.se` (attachments such as PDFs, only when the user asks to download them). No user data, conversation content or user files are sent anywhere. Files are written only to the output folder the user chooses for downloads and exports, and to a cache of public lists in the system temp directory.
