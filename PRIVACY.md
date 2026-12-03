# Integritetspolicy för pluginen Riksdag & Regering

Senast uppdaterad: 2026-12-03

Riksdag & Regering är en inofficiell plugin för Claude med öppen källkod. Den här policyn beskriver vilka uppgifter pluginen hanterar. Kort sagt: pluginen samlar inte in några uppgifter om dig, och den som har gjort pluginen tar inte emot någon information från din användning.

## Vad pluginen gör

Pluginen innehåller instruktioner (skills, kommandon och agenter) och två Python-skript som Claude kör när du ber om uppgifter från riksdagen eller regeringen. Skripten hämtar offentliga uppgifter med läsande anrop till tre webbplatser:

| Webbplats | Drivs av | Vad som skickas dit |
| --- | --- | --- |
| `data.riksdagen.se` | Riksdagsförvaltningen | Sökparametrar i adressen, till exempel sökord, dokumenttyp, riksmöte, parti, datum och id för dokument, ledamot eller votering |
| `g0v.se` | Civic Tech Sweden, ett ideellt projekt som speglar regeringen.se | Adressen till den lista eller sida som hämtas. Sökord skickas inte, eftersom sökningen görs lokalt |
| `www.regeringen.se` | Regeringskansliet | Adressen till den bilaga som laddas ner, och bara när du ber om nedladdning |

Som vid alla webbanrop ser de här webbplatserna IP-adressen som anropet kommer från och en teknisk identifierare för programmet (`riksdag-regering-plugin` med versionsnummer). Hur de hanterar sådana uppgifter framgår av deras egna villkor. Pluginen skickar inga kakor, inga inloggningsuppgifter och inget som identifierar dig.

Om skripten inte når nätet kan Claude erbjuda att hämta samma publika adresser med sin egen webbhämtning. Det sker bara om du säger ja, och då gäller Claudes vanliga hantering av webbhämtning.

## Vad pluginen inte gör

- Den samlar inte in, lagrar eller skickar personuppgifter om dig.
- Den skickar inte dina frågor, din konversation eller dina filer till pluginens upphovsperson eller till någon annan.
- Den har ingen egen server, ingen statistik, ingen spårning och ingen analys av användningen.
- Den läser inga lösenord, nycklar eller andra hemligheter.

## Vad som sparas på din enhet

- **Nedladdade dokument och exporterade listor** sparas i den mapp du eller Claude anger. De ligger kvar tills du tar bort dem.
- **En cache med offentliga listor och nyligen lästa sidor från g0v.se** sparas i systemets temporärkatalog (`riksdag-regering-cache`) för att spara tid och avlasta g0v.se. Listorna används i sex timmar och ligger kvar tills de skrivs över eller töms. Enskilda sidor används i 30 minuter och rensas därefter. Den innehåller bara offentliga uppgifter från regeringen.se och kan tömmas när som helst med `regeringen.py cache --rensa`.
- **En bevakning** kan på din begäran sparas som en liten fil i din egen mapp. Den innehåller bara det urval du har valt och datum för senaste körning.

Inget av detta lämnar din enhet genom pluginen.

## Offentliga personuppgifter i svaren

Svaren kan innehålla uppgifter om förtroendevalda, statsråd och tjänstemän så som riksdagen och regeringen själva har publicerat dem: namn, parti, valkrets, uppdrag, biografi, tjänste-e-post, porträtt, anföranden, röster och, för regeringsärenden, namn på föredragande statsråd och handläggare. Pluginen lägger inte till några uppgifter utöver källornas.

## Claude och Anthropic

Pluginen körs i Claude. Hur Anthropic behandlar dina konversationer styrs av Anthropics egna villkor och integritetspolicy, inte av den här pluginen.

## Barn

Pluginen riktar sig inte särskilt till barn och samlar inte in uppgifter om någon, oavsett ålder.

## Ändringar

Ändringar i policyn görs i den här filen, och historiken finns i pluginens källkodsförråd på <https://github.com/isakskogstad/riksdag-regering-plugin>.

## Kontakt

Frågor om pluginen och den här policyn ställs som ärende (issue) i pluginens källkodsförråd: <https://github.com/isakskogstad/riksdag-regering-plugin/issues>.

---

## English summary

Riksdag & Regering is an unofficial, open-source Claude plugin. It does not collect, store or transmit any personal data about its users, and its author receives no data from its use. Its bundled scripts make read-only requests to three public websites: `data.riksdagen.se` (search parameters in the query string), `g0v.se` (only the path of the requested list or page; searching happens locally) and `www.regeringen.se` (only the address of an attachment, and only when the user asks to download it). No conversation content, user files, cookies or credentials are sent. Downloaded documents, exported lists and a temporary cache of public lists are stored only on the user's own device. Responses may include public information about elected officials as published by the Riksdag and the Government.
