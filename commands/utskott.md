---
description: Utskottsläge – ledamöter, aktuella betänkanden, nya motioner och kommande möten för ett av riksdagens utskott
argument-hint: "[utskott, t.ex. MJU eller miljö- och jordbruksutskottet]"
---

Visa läget i ett av riksdagens utskott med pluginens skill `riksdagen`.

Ladda först skillen `riksdagen`. Kommandona nedan är underkommandon till skillens skript `riksdagen.py`, och skillen anger var skriptet ligger. Leta inte efter det i filsystemet.

1. Utskottet är det användaren skrev efter kommandot, som kod (till exempel MJU, FiU, UbU) eller namn. Översätt namn till kod med `referens`. Saknas utskott: lista utskotten och fråga vilket.
2. Kör `utskott KOD`. Det ger ordförande och ledamöter, riksmötets betänkanden, kommande möten och de senaste dokumenten som hänvisats till utskottet.
3. Presentera:
   - **Presidium och ledamöter** – ordförande, vice ordförande och ledamöter per parti.
   - **Aktuella betänkanden** – beteckning, titel, datum och status, med länk.
   - **På gång** – kommande sammanträden, utfrågningar och debatter.
   - **Nytt till utskottet** – de senaste motionerna och yttrandena.
4. Erbjud nästa steg: en lista över alla betänkanden som Excel-fil (skillen `samla-underlag`) eller en löpande bevakning av utskottet (skillen `bevakning`).
