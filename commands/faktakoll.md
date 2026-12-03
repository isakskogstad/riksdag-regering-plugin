---
description: Faktakoll – kontrollerar påståenden om riksdagen och regeringen i en text mot de öppna källorna och redovisar vad som stämmer, inte stämmer eller inte går att belägga
argument-hint: "[text, fil eller påstående]"
---

Kontrollera påståenden om svensk politik mot riksdagens och regeringens öppna data.

Använd agenten `faktagranskare` från den här pluginen om agenter finns tillgängliga och texten innehåller många påståenden. Gör annars kontrollen direkt med skillsen `riksdagen` och `regeringen`. Ladda skillsen innan du kör något: de anger var skripten `riksdagen.py` och `regeringen.py` ligger.

1. Underlaget är det användaren skrev efter kommandot, en bifogad fil eller den text som senast diskuterades. Saknas underlag: be om det.
2. Plocka ut de påståenden som går att kontrollera: vad riksdagen beslutade, hur ett parti eller en ledamot röstade, vad en motion eller proposition innehåller, vem som har ett uppdrag, datum, beteckningar, antal och citat ur anföranden. Åsikter och värderingar kontrolleras inte.
3. Kontrollera varje påstående mot källan. Hämta dokumentet, voteringen eller anförandet och läs det som påståendet gäller.
4. Redovisa i en tabell med kolumnerna **Påstående**, **Bedömning**, **Vad källan visar** och **Källa**. Bedömningen är en av: Stämmer, Stämmer delvis, Stämmer inte, Går inte att belägga i källorna.
5. Citera källan ordagrant när formuleringen spelar roll, och föreslå en korrekt formulering när ett påstående är fel.
6. Var noga med gränserna: källorna täcker riksdagens och regeringens egna dokument, inte medieuppgifter eller partiernas egna kanaler. ”Går inte att belägga” betyder inte att påståendet är fel.
