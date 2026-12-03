---
description: Morgonkoll – vad som hänt i riksdagen och från regeringen det senaste dygnet och vad som står på dagens agenda
argument-hint: "[område, statsråd, departement eller utskott – valfritt]"
---

Gör en morgonkoll för svensk politik med pluginens skill `bevakning`.

Ladda först skillen `bevakning`. Kommandona nedan är underkommandon till skillens skript `riksdagen.py` och `regeringen.py`, och skillen anger var skripten ligger. Leta inte efter dem i filsystemet.

1. Använd det användaren skrev efter kommandot som urval (ett sakområde, ett statsråd, ett departement eller ett utskott). Saknas urval: använd en sparad bevakning om en sådan finns i arbetsmappen. Gör annars en bred koll med `regeringen.py nytt --typer pressmeddelanden,propositioner,skrivelser` och `riksdagen.py nytt --doktyp prop,bet,ip,fr`.
2. Fönstret är från i går morse till nu. Är det måndag, ta med helgen.
3. Hämta nytt från regeringen (pressmeddelanden först) och från riksdagen, samt dagens och morgondagens händelser med `riksdagen.py kalender --from <i dag> --tom <i morgon>`.
4. Svara kort, högst en skärmsida:
   - **Viktigast just nu** – två till fyra punkter.
   - **Regeringen** – nya publiceringar, en rad var, med länk.
   - **Riksdagen** – nya betänkanden, interpellationer och frågor, en rad var, med länk.
   - **I dag** – debatter, voteringar, frågestunder och utskottsmöten med klockslag. Kalenderposter saknar länk i datat och skrivs utan.
5. Ange när speglingen av regeringen.se senast uppdaterades. Har svaret `spegling_varning`, eller täcker speglingen inte hela fönstret: skriv det överst, skriv ”Okänt – speglingen täcker inte perioden” i stället för ”Inget nytt” under Regeringen och länka till https://www.regeringen.se/pressmeddelanden/. Skriv annars ”Inget nytt” för en källa utan träffar. Fyll aldrig på ur minnet.
