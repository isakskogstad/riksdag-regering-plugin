---
description: Ledamotsprofil – uppdrag, bakgrund och senaste motioner, anföranden, frågor och röster för en riksdagsledamot eller ett statsråd
argument-hint: "[namn]"
---

Ta fram en profil för en riksdagsledamot eller ett statsråd med pluginens skill `riksdagen`.

Ladda först skillen `riksdagen`. Kommandona nedan är underkommandon till skillens skript `riksdagen.py`, och skillen anger var skriptet ligger. Leta inte efter det i filsystemet.

1. Namnet är det användaren skrev efter kommandot. Saknas namn: fråga efter det.
2. Slå upp personen med `sok-ledamoter --namn`. Finns flera träffar: visa dem med parti och valkrets och fråga vem som avses.
3. Hämta profilen med `ledamot` och därefter, för innevarande riksmöte, personens senaste motioner, interpellationer och frågor, anföranden och röster.
4. Är personen statsråd: komplettera med skillen `regeringen` och de senaste pressmeddelandena där personen är avsändare.
5. Presentera:
   - **Kort om** – parti, valkrets, nuvarande uppdrag och utskott, samt tjänste-e-post ur `kontakt` om användaren ber om kontaktuppgifter.
   - **Bakgrund** – ur biografin, två eller tre rader.
   - **Senaste aktivitet** – motioner, frågor och anföranden med datum och länk.
   - **Röster** – de senaste voteringarna, och vad varje röst gällde.
6. Återge bara det källorna visar. Tolka inte en röst utan att ha läst vad voteringen avsåg, och dra inga slutsatser av frånvaro.
