---
name: bevakning
description: Bevakar löpande vad som är nytt i riksdagen och från regeringen sedan en viss tidpunkt och sammanställer det som en källbelagd nyhetsöversikt över flera dokumenttyper – pressmeddelanden, propositioner, utredningar och uppdrag, nya betänkanden, interpellationer och frågor samt kommande debatter, voteringar och utskottsmöten. Används när användaren, till exempel en journalist, utredare eller påverkansaktör, frågar ”vad är nytt sedan sist”, ”vad har hänt den här veckan”, ”följ jordbruksfrågorna”, ”bevaka utbildningsutskottet”, ”håll koll på”, ”ge mig en morgonrapport” eller vill sätta upp en återkommande bevakning. Gäller även frågor på engelska om what is new in Swedish politics. Enstaka uppslagningar i en källa hör till skillen riksdagen eller regeringen.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" *)
---

# Bevakning

Ta fram vad som har hänt sedan sist inom det användaren följer, och vad som står på tur. Resultatet är en kort, källbelagd översikt som går att upprepa med samma urval.

## Skript

Skillen har egna kopior av två skript i mappen `scripts/`:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" <kommando> [flaggor]
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" <kommando> [flaggor]
```

Står `${CLAUDE_SKILL_DIR}` kvar oersatt, använd sökvägen till mappen där den här filen ligger. Kör ett skriptanrop per kommando i exakt den formen, utan `cd`, variabler eller rör (`|`). Då körs skriptet utan behörighetsfråga i Claude Code. Skripten använder bara Pythons standardbibliotek och gör enbart läsande GET-anrop: `riksdagen.py` till `data.riksdagen.se` och `regeringen.py` till `g0v.se`. `--help` på varje kommando visar alla flaggor.

## Arbetsgång

### 1. Fastställ bevakningen

Ta reda på vad användaren följer. Fråga bara om det som inte framgår, och föreslå hellre ett rimligt urval än en lång rad frågor.

| Följer | Regeringen (`regeringen.py`) | Riksdagen (`riksdagen.py`) |
| --- | --- | --- |
| Ett statsråd | `--statsrad Efternamn` (personnamn; datat saknar titlar, se nedan) | `--intressent-id ID` (slå upp med `sok-ledamoter --namn`) |
| Ett departement | `--departement namn` | utskottet som har motsvarande område |
| Ett sakområde | `--amne namn`, `--sok ord` | `--utskott KOD`, `--sok ord` |
| Ett utskott | | `--utskott KOD`, `utskott KOD` |
| Ett parti | | `--parti X` |
| En dokumenttyp | `--typer pressmeddelanden,…` | `--doktyp ip,fr,…` |

`regeringen.py referens` listar statsråd, departement och dokumenttyper, och med `--amnen` även ämnesorden. `riksdagen.py referens` listar utskott, partier och dokumenttyper.

Anger användaren en titel (”finansministern”) och inget namn: avgör aldrig ur minnet vem som har posten. Kör `regeringen.py sok --typer pressmeddelanden --departement <departement> --antal 10`, läs `avsandare` och rubrikerna, och säg vilket namn bevakningen bygger på.

I riksdagens data fungerar `--utskott` bara för betänkanden, motioner och yttranden. Interpellationer, frågor och propositioner ger noll träffar tillsammans med `--utskott`. Följ dem med ett eget anrop som använder `--sok` eller `--intressent-id` i stället.

Fönstret är tiden sedan förra körningen. Saknas en sådan gäller sju dagar, eller det användaren säger (”i dag”, ”sedan i måndags”).

### 2. Hämta det nya

Kör `nytt` med samma fönster mot de källor som bevakningen omfattar. Gäller frågan bara regeringen eller bara riksdagen, anropa bara den.

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/regeringen.py" nytt --sedan 2026-11-26 --typer pressmeddelanden --statsrad Svantesson
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" nytt --sedan 2026-11-26 --utskott FiU --doktyp bet,mot
python3 "${CLAUDE_SKILL_DIR}/scripts/riksdagen.py" nytt --sedan 2026-11-26 --doktyp ip,fr,prop --sok skatt
```

- `regeringen.py nytt` ger allt som publicerats eller uppdaterats sedan datumet, nyast först, med antal per typ. Jämför `publicerad` med fönstret och redovisa äldre dokument som uppdaterade, inte som nya. Ange alltid `--typer`: bara `pressmeddelanden` när det är vad som efterfrågas, annars de typer bevakningen gäller. Utan `--typer` hämtas tolv stora listor.
- `riksdagen.py nytt` ger nya dokument sedan datumet och de tio närmaste händelserna i kalendern (`kommande`). Hela agendan för en period ges av `riksdagen.py kalender --from <datum> --tom <datum>`, med `--organ` för ett utskott. `riksdagen.py dagordning ÅÅÅÅ-MM-DD` visar vad kammaren behandlade en dag som redan varit, och `nytt --uppdaterad-sedan <datum>` fångar betänkanden som fått beslut sedan sist.
- För ett utskott ger `riksdagen.py utskott KOD` dessutom ledamöter, senaste betänkanden och kommande möten i ett anrop.
- Hämta fulltext (`dokument`) bara för de poster som ska refereras utförligare. Rubrik och sammanfattning räcker för översikten.

Speglingen av regeringen.se uppdateras normalt en gång per dygn men kan släpa flera dygn. `senast_uppdaterad` i svaret visar när den uppdaterades, och `spegling_varning` finns med när den är två dygn gammal eller mer. Täcker speglingen inte hela perioden: säg överst i översikten vilka dagar som saknas från regeringen, redovisa aldrig noll träffar som att inget har publicerats och länka till `https://www.regeringen.se/pressmeddelanden/`. Gör ett enda försök att hämta den sidan om ett webbhämtningsverktyg finns; lyckas det inte, gå vidare utan fler försök.

### 3. Sammanställ översikten

Skriv för en läsare som har ont om tid. Det viktigaste först, en rad per händelse, alltid med länk. Mallen finns också som fil i `assets/oversikt-mall.md`. För en veckorapport med läst innehåll, beslut och voteringar finns `assets/veckorapport-mall.md`.

```markdown
# Bevakning: <vad som följs>
Period: 2026-11-26 – 2026-12-03. Källor: regeringen.se via g0v.se (uppdaterad <tid>), data.riksdagen.se.

## Viktigast
- Två–fyra punkter om det som sticker ut, med länk.

## Regeringen
**Pressmeddelanden**
- 2026-12-02 · Finansdepartementet · [Rubrik](länk). En mening om innehållet.

**Propositioner, utredningar och uppdrag**
- …

## Riksdagen
**Nya betänkanden och beslut**
- 2026-12-01 · 2026/27:FiU1 · [Rubrik](länk). Status.

**Interpellationer och frågor**
- …

## På gång
- 2026-12-09 09.00 · Votering · Ärende
```

Regler för översikten:

- Varje dokument ska ha länk. Händelser ur kalendern saknar länk i datat och skrivs utan. Hitta aldrig på en adress.
- Återge vad källan säger. Värdera inte och spekulera inte om motiv.
- Skilj på vad regeringen aviserar, vad den föreslår riksdagen och vad riksdagen har beslutat.
- Utelämna tomma rubriker. Skriv ”Inget nytt under perioden” när en hel källa saknar träffar.
- Ange antalet när listan har kortats (”12 pressmeddelanden, de fem senaste visas”).
- Datum från regeringen.se är publiceringsdatum.

### 4. Spara bevakningen

Finns en mapp som består mellan körningarna (en mapp kopplad till uppgiften i Cowork, eller arbetskatalogen i Claude Code), erbjud att spara urvalet i `riksdag-regering-bevakning.json`:

```json
{
  "bevakningar": [
    {
      "namn": "Finanspolitik",
      "regeringen": {"typer": ["pressmeddelanden", "propositioner"], "departement": "Finansdepartementet"},
      "riksdagen": [
        {"utskott": "FiU", "doktyp": ["bet", "mot"]},
        {"doktyp": ["ip", "fr", "prop"], "sok": "skatt"}
      ],
      "senast_kord": "2026-12-03"
    }
  ]
}
```

Filen kan innehålla flera bevakningar. Varje post under `riksdagen` är ett eget anrop till `nytt`.

Ett fullständigt exempel finns i `assets/bevakning-exempel.json`. Finns filen redan när skillen används: läs den, välj den bevakning användaren nämner (fråga om det finns flera och ingen nämns), använd `senast_kord` som `--sedan` och uppdatera datumet efter körningen. Skripten läser eller skriver inte filen. Det gör Claude med sina vanliga filverktyg. I chatten finns ingen mapp som består. Skriv då i stället ut urvalet som en rad användaren kan klistra in nästa gång.

### 5. Återkommande bevakning

Vill användaren ha översikten regelbundet, föreslå en schemalagd uppgift där appen stöder det, med en instruktion av typen ”Kör min bevakning Finanspolitik och visa vad som är nytt sedan senast”. Pluginen schemalägger ingenting själv.

## Fördjupa

- Ett ärendes hela gång: skillen `lagstiftningskedja`.
- Partiernas hållning i frågan: skillen `partiernas-standpunkter`.
- Dokumenten som filer eller listor till Excel: skillen `samla-underlag`.
- Vad ett statsråd har sagt i kammaren: `riksdagen.py sok-anforanden --intressent-id ID` och `anforande`.
- Hur det gick i en votering: `riksdagen.py votering VOTERING_ID`.

## Fel och nätverk

Vid fel skriver skripten `{"fel": {"typ", "meddelande", "atgard", "url"}}`. Följ `atgard`. Vid typen `natverk` når skriptet inte sin värd. I chatten och Cowork behöver då domänen tillåtas: **Settings > Capabilities**, slå på **Use the internet while making files** och lägg till `data.riksdagen.se` och `g0v.se` under **Allowed websites**. På Team och Enterprise gör en administratör det i organisationens inställningar. Fungerar bara den ena källan, redovisa den och säg tydligt vilken som saknas. Fyll aldrig en bevakning med uppgifter ur minnet.

## Källor

Varje dokument ska ha länk till riksdagen.se eller regeringen.se. Pluginen är inofficiell, så vid tveksamhet gäller originalet.
