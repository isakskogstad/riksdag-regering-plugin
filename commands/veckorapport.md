---
description: Veckorapport – en källbelagd sammanfattning av veckan i riksdagen och regeringen för ett område, med vad som väntar nästa vecka
argument-hint: "[område, departement eller utskott]"
---

Skriv en veckorapport om svensk politik med pluginens skill `bevakning`.

Ladda först skillen `bevakning`. Kommandona nedan är underkommandon till skillens skript `riksdagen.py` och `regeringen.py`, och skillen anger var skripten ligger. Leta inte efter dem i filsystemet.

1. Använd det användaren skrev efter kommandot som område. Saknas område: fråga vilket, eller använd en sparad bevakning om en sådan finns i arbetsmappen.
2. Perioden är de senaste sju dagarna. Ange datumen i rapporten.
3. Hämta nytt från regeringen och riksdagen för området, och riksdagens kalender för de kommande sju dagarna.
4. Läs fulltext för de två eller tre viktigaste dokumenten, så att sammanfattningen bygger på innehållet och inte bara på rubrikerna.
5. Utgå från skillens mall `assets/veckorapport-mall.md`. Skriv rapporten med rubrikerna **Veckan i korthet**, **Regeringen**, **Riksdagen**, **Beslut och voteringar** och **Nästa vecka**. Varje dokument ska ha länk till riksdagen.se eller regeringen.se. Kalenderposter saknar länk i datat och skrivs utan: hitta aldrig på en adress. Det som infaller i dag eller i morgon skrivs med datum, inte som ”nästa vecka”.
6. Avsluta med vad rapporten inte täcker och när speglingen av regeringen.se senast uppdaterades.
7. Erbjud att spara rapporten som fil och att spara urvalet som en bevakning.
