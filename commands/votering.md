---
description: Votering – hur partierna och ledamöterna röstade om ett betänkande eller i en sakfråga, med vad omröstningen gällde
argument-hint: "[betänkande, t.ex. 2025/26:FiU1, eller en sakfråga]"
---

Redovisa hur riksdagen röstade, med pluginens skill `riksdagen`.

Ladda först skillen `riksdagen`. Kommandona nedan är underkommandon till skillens skript `riksdagen.py`, och skillen anger var skriptet ligger. Leta inte efter det i filsystemet.

1. Utgå från det användaren skrev efter kommandot.
   - En beteckning (till exempel 2025/26:FiU1): sök betänkandet med `sok-dokument --doktyp bet --rm … --beteckning …`.
   - En sakfråga: sök betänkanden med `sok-dokument --sok … --doktyp bet`, visa de mest relevanta och låt användaren välja om det inte är uppenbart.
2. Hämta betänkandet med `dokument DOK_ID --utan-text --utan-debatt`. Utan debattdelen blir svaret kort nog att läsa direkt. `utskottsforslag` har för varje punkt utskottets förslag, `reservation_partier`, `rostning` (röster per parti), `rostning_totalt` och `rostning_avser`. `reservationer` visar vilket parti som står bakom vilken reservation.
3. Redovisa de punkter där kammaren röstade. Är punkterna många: redovisa de som rör frågan och ange hur många som finns. Använd `votering VOTERING_ID --ledamoter` bara när enskilda ledamöters röster efterfrågas.
4. Presentera för varje votering:
   - **Vad den gällde** – förslagspunktens rubrik och vad utskottet föreslog.
   - **Utfall** – ja, nej, avstår och frånvarande.
   - **Per parti** – en tabell med rösterna.
   - **Reservationer** – vilka partier som reserverade sig.
5. Förklara alltid att ”ja” är ja till utskottets förslag i den punkten, och säg i klartext vad ett ja och ett nej innebar i sak. Punkter utan votering avgjordes utan rösträkning.
6. Erbjud alla ledamöters röster som tabell eller CSV-fil (`votering … --ledamoter --spara`).
