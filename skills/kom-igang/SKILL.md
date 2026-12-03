---
name: kom-igang
description: Introducerar pluginen Riksdag & Regering, kontrollerar att den når sina datakällor och visar vad den kan göra för olika användare. Används när användaren skriver ”kom igång med Riksdag & Regering”, ”vad kan den här pluginen”, ”hur använder jag riksdag-regering”, ”hjälp med pluginen Riksdag & Regering”, ”testa anslutningen till riksdagen och regeringen”, undrar vilka frågor om riksdagen och regeringen som går att ställa, eller när ett skript i pluginen har svarat med nätverksfel och användaren behöver hjälp att tillåta rätt webbplatser. Gäller även frågor på engelska om how to get started with the Swedish parliament and government plugin.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" *)
---

# Kom igång med Riksdag & Regering

Hjälp användaren att komma igång: kontrollera att datakällorna går att nå, förklara kort vad pluginen gör och ge exempel som passar det användaren vill göra. Håll svaret kort. Det här är en introduktion, inte en manual.

## 1. Kontrollera anslutningen

Skillen har egna kopior av två skript i mappen `scripts/`. Kör de här två kontrollerna:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" sok-dokument --antal 1
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" referens
```

Står `${CLAUDE_SKILL_DIR}` kvar oersatt, använd sökvägen till mappen där den här filen ligger. Kör ett skriptanrop per kommando i exakt den formen, utan `cd`, variabler eller rör (`|`). Då körs skriptet utan behörighetsfråga i Claude Code. Den första kontrollen anropar `data.riksdagen.se`, den andra `g0v.se`. Båda gör bara läsande anrop och skickar inga uppgifter om användaren.

Tolka resultatet:

- **Båda svarar med data:** allt fungerar. Nämn när speglingen av regeringen.se senast uppdaterades (`senast_uppdaterad`).
- **`fel` med typen `natverk`:** skriptet når inte sin värd. Gå till avsnitt 2.
- **Annat fel:** återge `meddelande` och `atgard` ur svaret och försök en gång till.
- **Python saknas eller kommandot går inte att köra:** säg att pluginen behöver kodkörning (chatten och Cowork) eller Python 3.9 eller senare (Claude Code).

## 2. Om nätverket är blockerat

I Claude Code körs skripten på användarens dator och når nätet som vanligt. I chatten och Cowork körs de i en sandlåda där bara tillåtna webbplatser kan nås. Förklara det kort och ge stegen:

1. Öppna **Settings > Capabilities**.
2. Slå på **Use the internet while making files**.
3. Välj **Manage** vid **Allowed websites** och lägg till de tre domänerna under **Add a website**:
   - `data.riksdagen.se` – riksdagens öppna data
   - `g0v.se` – daglig spegling av regeringen.se
   - `www.regeringen.se` – bara för att ladda ner bilagor (PDF)
4. Starta en ny konversation eller uppgift och pröva igen.

På Team och Enterprise gör en administratör motsvarande i **Organization settings > Capabilities** (**Allow network egress** och **Additional allowed domains**). Namnen på inställningarna kan skilja sig något mellan appversioner och språk.

Tills det är gjort kan enskilda adresser ofta hämtas med webbhämtning, men sökning, statistik och nedladdning kräver att skripten når nätet. Hitta aldrig på uppgifter för att kompensera.

## 3. Berätta vad pluginen gör

Två–tre meningar räcker:

- Pluginen hämtar öppna data från **riksdagen** (officiellt API, uppdateras löpande) och från **regeringen och Regeringskansliet** (regeringen.se via den ideella speglingen g0v.se, uppdateras normalt en gång per dygn).
- Den är **inofficiell** och kommer inte från riksdagen eller Regeringskansliet.
- Den kräver inget konto och inga nycklar, och den skickar inga uppgifter om användaren.

## 4. Ge exempel som passar användaren

Fråga vad användaren vill göra om det inte framgår, och visa sedan tre–fyra exempel ur den grupp som passar bäst. Räkna inte upp alla.

**Journalist eller nyhetsbevakare**
- ”Vad är nytt från Finansdepartementet sedan i måndags?”
- ”Visa utrikesministerns pressmeddelanden den senaste månaden.”
- ”Vilka interpellationer om gängkriminalitet har ställts i år, och är de besvarade?”
- ”Vad röstar riksdagen om nästa vecka?”

**Bevakar ett sakområde, till exempel jordbruk, skola eller energi**
- ”Ge mig alla betänkanden från miljö- och jordbruksutskottet det här riksmötet som en Excel-lista.”
- ”Vilka utredningar och uppdrag om livsmedelsförsörjning har regeringen publicerat sedan 2025?”
- ”Vilka remisser från Finansdepartementet går att svara på just nu, och när är sista dag?”
- ”Bevaka jordbruksfrågorna åt mig och visa vad som är nytt varje vecka.”

**Utredare, analytiker eller påverkansaktör**
- ”Följ propositionen om ny socialtjänstlag från direktiv till lag.”
- ”Vad tycker partierna om kärnkraft? Visa yrkanden och röster.”
- ”Hur många propositioner har varje departement lämnat i år?”
- ”Ladda ner propositionen och remissammanställningen som pdf.”

**Forskare eller student**
- ”Hämta alla motioner om artificiell intelligens sedan 2022 som CSV.”
- ”Hur röstade varje ledamot i voteringen om …? Spara som tabell.”
- ”Vilka öppna dataset har riksdagen med voteringar?”

**Intresserad medborgare**
- ”Vilka riksdagsledamöter kommer från min valkrets?”
- ”Vad har min ledamot sagt i kammaren och hur har hen röstat?”
- ”Förklara vad riksdagen beslutade om …”

## 5. Visa genvägarna

Skillsen väljs automatiskt utifrån frågan. De och pluginens kommandon går också att anropa direkt:

| Skill eller kommando | Gör |
| --- | --- |
| `/riksdag-regering:riksdagen` | Dokument, ledamöter, voteringar, anföranden, utskott och kalender |
| `/riksdag-regering:regeringen` | Pressmeddelanden, propositioner, utredningar, uppdrag, regeringsärenden och statistik |
| `/riksdag-regering:bevakning` | Vad som är nytt sedan sist, för det man följer |
| `/riksdag-regering:samla-underlag` | Ladda ner dokument och exportera listor till en ordnad mapp |
| `/riksdag-regering:lagstiftningskedja` | Ett ärende från direktiv till lag |
| `/riksdag-regering:partiernas-standpunkter` | Partiernas förslag och röster i en sakfråga |
| `/riksdag-regering:remisser` | Öppna remisser, sista svarsdag och vad remissinstanserna svarade |
| `/riksdag-regering:anforanden` | Vad som sagts i kammaren, med ordagranna citat och källa |
| `/riksdag-regering:morgonkoll` | Senaste dygnet och dagens agenda |
| `/riksdag-regering:veckorapport` | Veckan för ett område, med vad som väntar |
| `/riksdag-regering:ledamot` | Profil för en ledamot eller ett statsråd |
| `/riksdag-regering:utskott` | Ett utskotts ledamöter, betänkanden och möten |
| `/riksdag-regering:votering` | Hur partierna röstade och vad det gällde |
| `/riksdag-regering:faktakoll` | Kontroll av påståenden i en text mot källorna |

## 6. Var ärlig om gränserna

Nämn de begränsningar som rör det användaren vill göra:

- De senaste publiceringarna på regeringen.se kan saknas: speglingen uppdateras normalt en gång per dygn men kan släpa flera dygn, och pluginen säger till när den gör det.
- Sökningen i regeringens dokument är ordagrann och görs i titel, beteckning och sammanfattning, inte i fulltext.
- Riksdagens API har ingen fritextsökning i anföranden. Debatter hittas via protokollen.
- Regeringsärenden finns från hösten 2024 och visar vad som var planerat på föredragningslistan, inte vad som beslutades.
- Pluginen återger offentliga uppgifter. Viktiga uppgifter bör kontrolleras mot originaldokumentet via länken i svaret.
