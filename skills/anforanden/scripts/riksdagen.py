#!/usr/bin/env python3
"""riksdagen.py - read-only command line client for Sveriges riksdags öppna data.

Only host contacted: https://data.riksdagen.se (HTTP GET). Python standard library only.
Every command prints exactly one JSON document on stdout. Errors are JSON too:
{"fel": {"typ", "meddelande", "atgard", "url"}} with exit code 2 (indata), 3 (saknas),
4 (natverk) or 5 (kalla). Code and comments are English, user-facing text is Swedish.
"""
from __future__ import annotations

import argparse
import csv
import html.entities
import http.client
import io
import json
import os
import re
import ssl
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

VERSION = "0.2.2"
BASE = "https://data.riksdagen.se"  # the one and only host this script talks to
USER_AGENT = "riksdag-regering-plugin/" + VERSION
TIMEOUT = 25.0
MAX_BODY = 64 * 1024 * 1024  # cap for JSON/text/catalogue responses
RETRIES = 4
EXIT_CODES = {"indata": 2, "saknas": 3, "natverk": 4, "kalla": 5}

NETWORK_HINT = (
    "Skriptet når inte data.riksdagen.se. I Claudes chatt och Cowork måste domänen tillåtas: "
    "Settings > Capabilities, slå på \"Use the internet while making files\" och lägg till "
    "data.riksdagen.se under \"Allowed websites\" (på Team och Enterprise gör en administratör det i "
    "Organization settings > Capabilities). Som reserv kan samma adress hämtas med webbhämtning."
)
SOURCE_HINT = (
    "Felet kommer från datakällan – ändra parametrarna eller försök igen om en stund. "
    "Adressen i fältet url kan även hämtas med webbhämtning."
)

# ---------------------------------------------------------------------------
# Reference data (codes accepted by the API, verified against data.riksdagen.se)
# ---------------------------------------------------------------------------

DOKUMENTTYPER = {
    "mot": "Motion",
    "prop": 'Proposition (skrivelser har subtyp "skr")',
    "bet": "Betänkande",
    "ip": "Interpellation",
    "fr": "Skriftlig fråga",
    "frs": "Svar på skriftlig fråga",
    "prot": "Protokoll från kammaren",
    "rskr": "Riksdagsskrivelse",
    "yttr": "Yttrande",
    "sou": "Statens offentliga utredningar",
    "ds": "Departementsserien",
    "dir": "Kommittédirektiv",
    "fpm": "Fakta-pm om EU-förslag",
    "sfs": "Svensk författningssamling",
    "rir": "Riksrevisionens granskningsrapport",
    "rfr": "Rapport från riksdagen",
    "urf": "Utredning från Riksdagsförvaltningen",
    "kf-lista": "EU-nämndens kallelse och föredragningslista",
    "eunprot": "EU-nämndens uppteckningar",
    "kam-vo": "Beslut", "kam-ap": "Debatt om förslag", "kam-ip": "Interpellationsdebatt", "kam-fs": "Frågestund",
    "kam-sf": "Statsministerns frågestund", "kam-pd": "Partiledardebatt", "kam-sd": "Särskild debatt",
    "kam-ud": "Utrikespolitisk debatt", "kam-bu": "Budgetdebatt", "kam-dv": "Debatt om vårpropositionen",
    "kam-ar": "Information från regeringen", "kam-va": "Val", "votering": "Votering", "f-lista": "Föredragningslista",
    "t-lista": "Talarlista", "uprotokoll": "Utskottens protokoll", "utskottsmöte": "Utskottsmöte",
    "skflista": "Särskild kallelse- och föredragningslista", "kusprot": "KU:s särskilda protokoll", "ku-anm": "KU-anmälning",
    "uverkber": "Utskottens verksamhetsberättelse", "eprotokoll": "EU-nämndens protokoll", "eunbil": "Bilaga till EU-nämndens sammanträde",
    "everkber": "EU-nämndens verksamhetsberättelse", "frsrdg": "Framställning / redogörelse", "sam-ou": "Öppen utfrågning",
    "sam-st": "Öppet sammanträde", "sam-se": "Öppet seminarium", "sam-ss": "Session", "sam-pk": "Presskonferens",
    "kal-vi": "Visning", "kal-re": "Resa", "komm": "Kommittéberättelse (kalenderår som rm)",
    "vpnbeslut": "Valprövningsnämndens beslut (kalenderår som rm)",
}
# Organ codes that appear in older documents (names are not in the API's own code list).
HISTORISKA_ORGAN = {
    "BoU": "Bostadsutskottet (historiskt)", "JoU": "Jordbruksutskottet (historiskt)", "LU": "Lagutskottet (historiskt)",
    "KUU": "Historisk kod", "CKrU": "Sammansatta civil- och kulturutskottet", "JuSoU": "Historisk kod (sammansatt utskott)",
    "USoU": "Historisk kod (sammansatt utskott)", "UMJU": "Historisk kod (sammansatt utskott)",
}
UTSKOTT = {
    "AU": "Arbetsmarknadsutskottet", "CU": "Civilutskottet", "FiU": "Finansutskottet",
    "FöU": "Försvarsutskottet", "JuU": "Justitieutskottet", "KU": "Konstitutionsutskottet",
    "KrU": "Kulturutskottet", "MJU": "Miljö- och jordbruksutskottet", "NU": "Näringsutskottet",
    "SkU": "Skatteutskottet", "SfU": "Socialförsäkringsutskottet", "SoU": "Socialutskottet",
    "TU": "Trafikutskottet", "UbU": "Utbildningsutskottet", "UU": "Utrikesutskottet",
    "UFöU": "Sammansatta utrikes- och försvarsutskottet", "EUN": "EU-nämnden",
}
PARTIER = {
    "S": "Socialdemokraterna", "M": "Moderaterna", "SD": "Sverigedemokraterna", "C": "Centerpartiet",
    "V": "Vänsterpartiet", "KD": "Kristdemokraterna", "L": "Liberalerna", "MP": "Miljöpartiet",
    "-": "Partilös (utan partibeteckning)",
}
RIKSDAGSPARTIER = ["S", "M", "SD", "C", "V", "KD", "L", "MP"]
# Organ codes accepted by the calendar API (differs slightly from document organ codes, e.g. MjU vs MJU).
KALENDER_ORGAN = {
    "kamm": "Kammaren (alla händelser)", "AU": "Arbetsmarknadsutskottet", "CU": "Civilutskottet",
    "eun": "EU-nämnden", "FiU": "Finansutskottet", "FöU": "Försvarsutskottet", "JuU": "Justitieutskottet",
    "KU": "Konstitutionsutskottet", "KrU": "Kulturutskottet", "MjU": "Miljö- och jordbruksutskottet",
    "NU": "Näringsutskottet", "SkU": "Skatteutskottet", "SfU": "Socialförsäkringsutskottet",
    "SoU": "Socialutskottet", "TU": "Trafikutskottet", "UbU": "Utbildningsutskottet",
    "UU": "Utrikesutskottet", "UFöU": "Sammansatta utrikes- och försvarsutskottet",
    "CKrU": "Sammansatta civil- och kulturutskottet",
}
KALENDER_AKTIVITETER = {
    "ad": "Aktuell debatt", "al": "Allmänpolitisk debatt", "vo": "Beslut (votering)",
    "bl": "Bordläggning av ärenden", "bu": "Budgetdebatt", "ap": "Debatt om förslag",
    "dv": "Debatt om vårpropositionen", "fs": "Frågestund",
    "ar": "Information från regeringen / återrapportering", "ip": "Interpellationsdebatt",
    "pd": "Partiledardebatt", "rf": "Regeringsförklaring", "ro": "Riksmötets öppnande",
    "sf": "Statsministerns frågestund", "sd": "Särskild debatt", "ud": "Utrikespolitisk debatt",
    "va": "Val", "ou": "Öppen utfrågning", "st": "Öppet sammanträde", "os": "Öppet samråd",
    "se": "Seminarium", "pk": "Presskonferens", "at": "Avtackning", "av": "Avslutning", "bp": "Bordläggningsplenum",
    "up": "Upprop", "zz": "Övrigt", "vi": "Visning", "ss": "Session",
}

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class RiksdagError(Exception):
    """Error that is reported to the caller as {"fel": {...}} with a typed exit code."""

    def __init__(self, typ: str, meddelande: str, atgard: str = "", url: Optional[str] = None):
        super().__init__(meddelande)
        self.typ = typ
        self.meddelande = meddelande
        self.atgard = atgard
        self.url = url

    def to_dict(self) -> Dict[str, Any]:
        return compact({"fel": {"typ": self.typ, "meddelande": self.meddelande, "atgard": self.atgard, "url": self.url}})


def input_error(message: str, action: str = "Rätta argumenten och kör igen. Se --help för kommandot.") -> RiksdagError:
    return RiksdagError("indata", message, action)


def not_found(message: str, url: Optional[str] = None) -> RiksdagError:
    return RiksdagError("saknas", message, "Kontrollera id:t – slå upp rätt id med ett sökkommando.", url)


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

_ENTITY_OVERRIDES = {"nbsp": " ", "shy": "", "apos": "'"}


def decode_entities(text: str) -> str:
    def repl(match: "re.Match[str]") -> str:
        body = match.group(1)
        if body[0] == "#":
            try:
                code = int(body[2:], 16) if body[1] in "xX" else int(body[1:])
            except ValueError:
                return match.group(0)
            return chr(code) if 0 < code <= 0x10FFFF and not 0xD800 <= code <= 0xDFFF else match.group(0)
        if body in _ENTITY_OVERRIDES:
            return _ENTITY_OVERRIDES[body]
        return html.entities.html5.get(body + ";", match.group(0))

    return re.sub(r"&(#[xX][0-9a-fA-F]+|#\d+|[A-Za-z][A-Za-z0-9]*);", repl, text)


def html_to_text(markup: Optional[str]) -> str:
    """Convert an HTML fragment to readable plain text with paragraph breaks preserved."""
    if not markup:
        return ""
    text = re.sub(r"<!--[\s\S]*?-->", "", markup)
    text = re.sub(r"<(style|script|head)\b[\s\S]*?</\1>", "", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(p|div|h[1-6]|li|tr|table|blockquote|section|article)>", "\n", text, flags=re.I)
    text = re.sub(r"</(td|th)>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = decode_entities(text).replace("\r", "")
    text = re.sub("[\u200b\u200c\u200d\ufeff\u00ad]", "", text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def excerpt(markup: Optional[str], max_chars: int = 280) -> Optional[str]:
    """Single-line excerpt, cut at a word boundary."""
    flat = re.sub(r"\s+", " ", html_to_text(markup)).strip()
    if not flat:
        return None
    if len(flat) <= max_chars:
        return flat
    cut = flat[:max_chars]
    last_space = cut.rfind(" ")
    return cut[: last_space if last_space > max_chars * 0.6 else max_chars] + "…"


def slice_text(text: str, offset: int, max_chars: int) -> Dict[str, Any]:
    """Return a window of a long text so large documents can be read in several calls."""
    start = min(max(0, offset), len(text))
    end = min(len(text), start + max_chars)
    if end < len(text):
        window = text[start:end]
        boundary = max(window.rfind("\n"), window.rfind(". "))
        if boundary > max_chars * 0.7:
            end = start + boundary + 1
    out: Dict[str, Any] = {"text": text[start:end], "total_chars": len(text), "offset": start}
    if end < len(text):
        out["next_offset"] = end
    return out


def _is_empty(value: Any) -> bool:
    if value is None or (isinstance(value, str) and value == ""):
        return True
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def compact(value: Any, top_level: bool = True) -> Any:
    """Drop None, empty strings, empty lists and empty dicts recursively.

    Empty lists directly on the top-level object are kept so an empty search still shows its list.
    """
    if isinstance(value, list):
        cleaned = [compact(item, False) for item in value]
        return [item for item in cleaned if not _is_empty(item)]
    if isinstance(value, dict):
        out = {}
        for key, raw in value.items():
            cleaned = compact(raw, False)
            if not _is_empty(cleaned) or (top_level and isinstance(cleaned, list)):
                out[key] = cleaned
        return out
    return value


def as_array(value: Any) -> List[Any]:
    """Riksdagen returns a bare object instead of a list when there is exactly one item."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def to_int(value: Any, fallback: int = 0) -> int:
    match = re.match(r"\s*[+-]?\d+", str(value if value is not None else ""))
    return int(match.group(0)) if match else fallback


def dig(obj: Any, *path: str) -> Any:
    """Safe nested dict lookup: returns None as soon as something is not a dict."""
    for key in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def sv_key(text: Any) -> List[int]:
    """Sort key approximating Swedish collation (å, ä, ö after z)."""
    order = {"å": 1000, "ä": 1001, "ö": 1002}
    return [order.get(ch, ord(ch)) for ch in str(text if text is not None else "").lower()]


# ---------------------------------------------------------------------------
# Dates and riksmöte
# ---------------------------------------------------------------------------


def _last_sunday(year: int, month: int) -> date:
    day = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    return day - timedelta(days=(day.weekday() + 1) % 7)


def stockholm_now(now: Optional[datetime] = None) -> datetime:
    """Current time in Europe/Stockholm (EU daylight saving rules), without needing tz data."""
    utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(tzinfo=None)
    summer_start = datetime.combine(_last_sunday(utc.year, 3), datetime.min.time()) + timedelta(hours=1)
    summer_end = datetime.combine(_last_sunday(utc.year, 10), datetime.min.time()) + timedelta(hours=1)
    return utc + timedelta(hours=2 if summer_start <= utc < summer_end else 1)


def today(now: Optional[datetime] = None) -> str:
    return stockholm_now(now).strftime("%Y-%m-%d")


def riksmote_for(now: Optional[datetime] = None) -> str:
    """The riksmöte a date belongs to, e.g. "2026/27". A riksmöte opens in September."""
    year, month = [int(part) for part in today(now).split("-")[:2]]
    start = year if month >= 9 else year - 1
    return "%d/%02d" % (start, (start + 1) % 100)


RM_PATTERN = re.compile(r"^(\d{4})\s*[/\-–]?\s*(\d{2}|\d{4})$")


def normalize_riksmote(text: str) -> str:
    """Accept "2025/26", "2025/2026", "202526" or "2025-26" and return "2025/26"."""
    match = RM_PATTERN.match(text.strip())
    return "%s/%s" % (match.group(1), match.group(2)[-2:]) if match else text.strip()


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def build_url(path: str, params: Dict[str, Any]) -> str:
    pairs: List[Any] = []
    for key, value in params.items():
        if value is None or value == "":
            continue
        for item in value if isinstance(value, (list, tuple)) else [value]:
            pairs.append((key, str(item)))
    pairs.append(("utformat", "json"))
    return "%s/%s?%s" % (BASE, path, urllib.parse.urlencode(pairs))


def _network_error(error: BaseException, url: str) -> RiksdagError:
    reason = getattr(error, "reason", error)
    kind = type(reason).__name__
    if kind == "gaierror":
        why = "DNS-uppslagningen av data.riksdagen.se misslyckades"
    elif isinstance(reason, ssl.SSLError) or kind == "SSLCertVerificationError":
        why = "TLS-/certifikatfel (möjligen en proxy som avlyssnar trafiken)"
    elif isinstance(reason, TimeoutError) or kind == "timeout":
        why = "anslutningen tog för lång tid"
    elif isinstance(reason, ConnectionRefusedError):
        why = "anslutningen nekades"
    else:
        why = "anslutningen misslyckades (%s)" % (str(reason) or type(reason).__name__)
    return RiksdagError("natverk", "Kunde inte nå data.riksdagen.se: %s." % why, NETWORK_HINT, url)


class _Truncated(Exception):
    """The server closed the connection before the announced Content-Length was delivered."""


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only inside BASE; any other target is refused with a clear error."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        if not newurl.startswith(BASE + "/"):
            raise RiksdagError(
                "kalla",
                "Källan försökte skicka vidare till en annan adress (%s). Skriptet följer bara omdirigeringar inom data.riksdagen.se." % newurl[:200],
                "Hämta adressen i fältet url med webbhämtning om du ändå behöver filen.",
                req.full_url,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


urllib.request.install_opener(urllib.request.build_opener(_GuardedRedirect))


def _request(url: str, consume: Any, accept: str = "application/json") -> Any:
    """GET a URL on BASE (retrying 429/5xx/network errors) and return consume(response). None on 404."""
    if not url.startswith(BASE + "/"):
        raise input_error("Intern spärr: skriptet hämtar bara från %s." % BASE)
    last: Optional[RiksdagError] = None
    for attempt in range(RETRIES + 1):
        if attempt:
            time.sleep(0.5 * 2 ** (attempt - 1))  # 0.5, 1, 2, 4 s
        request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return consume(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            try:
                snippet = error.read(2000).decode("utf-8", errors="replace")
            except Exception:
                snippet = ""
            blocked = error.code in (403, 407) or re.search(r"blocked|allowlist|not allowed|proxy", snippet, re.I)
            if blocked:
                short = re.sub(r"\s+", " ", html_to_text(snippet))[:120]
                raise RiksdagError(
                    "natverk",
                    "Nätverket blockerade anropet (HTTP %d%s) – troligen en proxy eller brandvägg." % (error.code, ": " + short if short else ""),
                    NETWORK_HINT,
                    url,
                )
            last = RiksdagError("kalla", "Källan svarade %d" % error.code, SOURCE_HINT, url)
            if error.code == 429 or error.code >= 500:
                continue
            raise last
        except _Truncated as error:
            last = RiksdagError("kalla", "Nedladdningen avbröts i förtid (%s)." % error, SOURCE_HINT, url)
        except (OSError, http.client.HTTPException) as error:
            last = _network_error(error, url)
    assert last is not None
    raise last




def http_get(url: str) -> Optional[str]:
    """GET a URL on BASE and return the body text. Returns None on 404."""
    def consume(response: Any) -> str:
        body = response.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise RiksdagError("kalla", "Svaret från källan är större än %d MB och avbröts." % (MAX_BODY // (1024 * 1024)), SOURCE_HINT, url)
        return body.decode("utf-8-sig", errors="replace")  # utf-8-sig: a BOM must never break json.loads

    return _request(url, consume)


def fetch_json(url: str) -> Optional[Any]:
    """Fetch JSON. None on 404 or when the body is not JSON (Riksdagen answers some bad queries with HTML)."""
    body = http_get(url)
    if body is None:
        return None
    try:
        return json.loads(body)
    except ValueError:
        return None


def get_list(path: str, params: Dict[str, Any], root: str) -> Dict[str, Any]:
    url = build_url(path, params)
    data = fetch_json(url)
    lst = data.get(root) if isinstance(data, dict) else None
    if not isinstance(lst, dict):
        # The API answers unknown codes and malformed values with an HTML page instead of JSON.
        raise RiksdagError(
            "kalla",
            "Riksdagens API gav inget tolkbart svar. Det beror oftast på ett ogiltigt värde (t.ex. en okänd kod).",
            "Kontrollera parametrarna mot koderna från kommandot `referens`. " + SOURCE_HINT,
            url,
        )
    return lst


def page_url(dok_id: Optional[str]) -> Optional[str]:
    """Human-readable page on riksdagen.se; the site redirects this short form to the canonical address."""
    return "https://www.riksdagen.se/sv/dokument-och-lagar/dokument/_%s/" % dok_id if dok_id else None


def rm_param(value: Optional[str]) -> Optional[str]:
    """One or several (comma-separated) riksmöten or calendar years, normalised."""
    return ",".join(normalize_riksmote(part) for part in value.split(",") if part.strip()) if value else None


def date_only(value: Any) -> Optional[str]:
    return str(value)[:10] if value else None


# ---------------------------------------------------------------------------
# Dokument
# ---------------------------------------------------------------------------


def search_dokument(q: Dict[str, Any]) -> Dict[str, Any]:
    sort_codes = {"relevans": "rel", "datum": "datum", "systemdatum": "systemdatum", "beslutsdag": "beslutsdag",
                  "debattdag": "debattdag", "publiceringsdatum": "publiceringsdatum", "beteckning": "bet"}
    sorting = q.get("sortering") or ("relevans" if q.get("sok") else "datum")
    lst = get_list(
        "dokumentlista/",
        {
            "sok": q.get("sok"),
            "doktyp": ",".join(q["doktyp"]) if q.get("doktyp") else None,
            "subtyp": q.get("subtyp"),
            "rm": rm_param(q.get("rm")),
            "org": q.get("utskott"),
            "bet": q.get("beteckning"),
            "nr": q.get("nummer"),
            "parti": q.get("parti"),
            "iid": q.get("intressent_id"),
            "from": q.get("from"),
            "tom": q.get("tom"),
            "sort": sort_codes[sorting],
            "talare": q.get("talare"),
            "exakt": "1" if q.get("exakt") else None,
            "avd": "webbtv" if q.get("webbtv") else None,
            "ts": q.get("uppdaterad_sedan"),
            "facets": "1" if q.get("facetter") else None,
            "sortorder": "asc" if q.get("ordning") == "stigande" else "desc",
            "p": q.get("sida") or 1,
            "sz": q.get("antal") or 20,
        },
        "dokumentlista",
    )
    sida = to_int(lst.get("@sida"), 1)
    sidor = to_int(lst.get("@sidor"))
    docs = []
    for doc in as_array(lst.get("dokument")):
        docs.append({
            "dok_id": doc.get("dok_id"),
            "titel": doc.get("titel"),
            "undertitel": doc.get("undertitel"),
            "doktyp": doc.get("doktyp"),
            "subtyp": doc.get("subtyp") if doc.get("subtyp") != doc.get("doktyp") else None,
            "rm": doc.get("rm"),
            "beteckning": doc.get("beteckning"),
            "datum": date_only(doc.get("datum")),
            "organ": doc.get("organ"),
            "status": doc.get("status"),
            "sammanfattning": excerpt(doc.get("notis") or doc.get("summary")),
            "debattdag": date_only(doc.get("debattdag")),
            "beslutsdag": date_only(doc.get("beslutsdag")),
            "reservationer": to_int(doc.get("reservationer")) or None,
            "beslutad": True if str(doc.get("beslutad")) == "1" else None,
            "debatt": debate_from_row(doc, brief=True) if q.get("webbtv") else None,
            "url": page_url(doc.get("dok_id")),
        })
    facets: Dict[str, Any] = {}
    for facet in as_array(dig(lst, "facettlista", "facett")):
        group = facets.setdefault(str(facet.get("namn")), [])
        if len(group) < 30:
            group.append({"kod": facet.get("uppgift_kod"), "namn": facet.get("uppgift"), "antal": to_int(facet.get("antal"))})
    traffar = to_int(lst.get("@traffar"))
    return compact({
        "traffar": traffar,
        "sida": sida,
        "sidor": sidor,
        "nasta_sida": sida + 1 if sida < sidor else None,
        "notering": year_hint(q) if traffar == 0 else None,
        "facetter": facets or None,
        "dokument": docs,
    })


def year_hint(q: Dict[str, Any]) -> Optional[str]:
    """Explain a zero-hit search that mixes riksmöte and calendar-year document types."""
    parts = [x.strip() for x in (q.get("rm") or "").split(",") if x.strip()]
    types = [t.lower() for t in (q.get("doktyp") or [])]
    year_types = [t for t in types if t in YEAR_DOKTYP]
    if year_types and any("/" in x for x in parts):
        return "%s använder kalenderår som rm (t.ex. --rm 2026), inte riksmöte som 2025/26." % ", ".join(year_types)
    if any(re.fullmatch(r"\d{4}", x) for x in parts) and any(t not in YEAR_DOKTYP for t in types):
        return "Bara %s använder kalenderår som rm; övriga dokumenttyper använder riksmöte (t.ex. 2025/26)." % ", ".join(YEAR_DOKTYP)
    return None


def get_dokument(dok_id: str, inkludera_text: bool = True, offset: int = 0, max_tecken: int = 8000, med_debatt: bool = True) -> Dict[str, Any]:
    _, _, status, doc = fetch_status(dok_id)
    uppgifter: Dict[str, str] = {}
    for item in as_array(dig(status, "dokuppgift", "uppgift")):
        if item.get("text"):
            key = item.get("namn") or item.get("kod")
            if key in uppgifter:  # two items can share a name (e.g. "Utskottets förslag till beslut"): keep both
                key = "%s (%s)" % (key, item.get("kod"))
            while key in uppgifter:
                key += "*"
            uppgifter[key] = excerpt(item["text"], 2000) or ""

    text = None
    text_note = None
    if inkludera_text:
        full = html_to_text(doc.get("html"))
        if full:
            text = slice_text(full, offset, max_tecken)
        else:
            text_note = "Dokumentet saknar text i API:et – se bilagor (ofta PDF)."

    people = [p for p in as_array(dig(status, "dokintressent", "intressent")) if isinstance(p, dict)]

    def person(p: Dict[str, Any]) -> Dict[str, Any]:
        return {"namn": p.get("namn"), "parti": p.get("partibet"), "roll": p.get("roll"), "intressent_id": p.get("intressent_id")}

    # Reservations (motforslag): the parties behind each reservation, collected per committee proposal point.
    reservations = []
    by_point: Dict[str, List[str]] = {}
    for m in as_array(dig(status, "dokmotforslag", "motforslag")):
        parties = parse_parties(m.get("partier"))
        point = str(m.get("utskottsforslag_punkt") or "")
        plain = m.get("typ") in (None, "", "reservation")
        reservations.append({"nummer": m.get("nummer"), "partier": parties, "punkt": point or None,
                             "typ": None if plain else m.get("typ")})
        if plain:
            union = by_point.setdefault(point, [])
            union.extend(c for c in parties if c not in union)

    proposals = []
    for i in as_array(dig(status, "dokutskottsforslag", "utskottsforslag")):
        union = parse_parties(by_point.get(str(i.get("punkt") or ""), []) or i.get("motforslag_partier"))
        proposals.append(dict({
            "punkt": i.get("punkt"), "rubrik": i.get("rubrik"), "forslag": excerpt(i.get("forslag"), 500),
            "beslutstyp": i.get("beslutstyp"), "votering_id": i.get("votering_id") or None,
            "reservation_partier": ", ".join(union) or None,
            "motforslag_nummer": i.get("motforslag_nummer"), "vinnare": i.get("vinnare"),
            "voteringskrav": i.get("voteringskrav"), "punkttyp": i.get("punkttyp")},
            **parse_rostning(i.get("votering_sammanfattning_html"))))

    debatt = fetch_debatt(doc["dok_id"]) if med_debatt and doc.get("dok_id") else None
    subtyp = doc.get("subtyp")
    return compact({
        "dok_id": doc.get("dok_id"),
        "titel": doc.get("titel"),
        "undertitel": doc.get("subtitel"),
        "typrubrik": doc.get("typrubrik"),
        "dokumentnamn": doc.get("dokumentnamn"),
        "doktyp": doc.get("doktyp"),
        "subtyp": subtyp if subtyp != doc.get("doktyp") else None,
        "rm": doc.get("rm"),
        "beteckning": doc.get("beteckning"),
        "datum": date_only(doc.get("datum")),
        "publicerad": doc.get("publicerad"),
        "systemdatum": doc.get("systemdatum"),
        "mottagare": doc.get("mottagare"),
        "organ": doc.get("organ"),
        "status": doc.get("status"),
        "url": page_url(doc.get("dok_id")),
        "debattnamn": doc.get("debattnamn"),
        "debatt": debatt,
        "lankar": {"text": doc.get("dokument_url_text"), "html": doc.get("dokument_url_html")},
        # undertecknare = signatories only; intressenter = everyone with the real role (fragestallare, stalldtill, besvaradav, ...).
        "undertecknare": [person(p) for p in people if str(p.get("roll") or "undertecknare").lower() == "undertecknare"],
        "intressenter": [person(p) for p in people],
        "uppgifter": uppgifter,
        # Motions: the individual proposals (yrkanden) and how the committee and chamber decided.
        "forslag": [
            {"nummer": i.get("nummer"), "lydelse": excerpt(i.get("lydelse"), 500), "utskottet": i.get("utskottet"),
             "kammaren": i.get("kammaren"), "behandlas_i": i.get("behandlas_i"), "behandlas_i_punkt": i.get("behandlas_i_punkt"),
             "kammarbeslutstyp": i.get("kammarbeslutstyp")}
            for i in as_array(dig(status, "dokforslag", "forslag"))
        ],
        # Committee reports: one entry per decision point, with the votering_id when the chamber voted.
        "utskottsforslag": proposals,
        "reservationer": reservations,
        "aktiviteter": [
            {"kod": i.get("kod"), "namn": i.get("namn"), "datum": date_only(i.get("datum")), "status": i.get("status"),
             "process": i.get("process")}
            for i in as_array(dig(status, "dokaktivitet", "aktivitet"))
        ],
        "bilagor": [
            {"titel": i.get("titel") or i.get("filnamn"), "filtyp": i.get("filtyp"),
             "storlek_byte": to_int(i.get("filstorlek")) or None, "url": i.get("fil_url")}
            for i in as_array(dig(status, "dokbilaga", "bilaga"))
        ],
        "relaterade_dokument": [
            {"typ": i.get("referenstyp"), "dok_id": i.get("ref_dok_id"), "doktyp": i.get("ref_dok_typ"), "rm": i.get("ref_dok_rm"),
             "beteckning": i.get("ref_dok_bet"), "titel": i.get("ref_dok_titel"), "undertitel": i.get("ref_dok_subtitel")}
            for i in as_array(dig(status, "dokreferens", "referens"))[:100]
        ],
        "text": text,
        "text_saknas": text_note,
    })


# ---------------------------------------------------------------------------
# Ledamöter
# ---------------------------------------------------------------------------


def full_name(person: Dict[str, Any]) -> str:
    return ("%s %s" % (person.get("tilltalsnamn") or "", person.get("efternamn") or "")).strip()


def summarise_person(person: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "intressent_id": person.get("intressent_id"),
        "namn": full_name(person),
        "parti": person.get("parti"),
        "valkrets": (str(person.get("valkrets") or "").splitlines() or [""])[0].strip() or None,
        "status": person.get("status"),
        "fodd_ar": person.get("fodd_ar"),
        "kon": person.get("kon"),
        "bild_url": person.get("bild_url_192"),
    }


def personlista(params: Dict[str, Any]) -> List[Dict[str, Any]]:
    return as_array(get_list("personlista/", params, "personlista").get("person"))


def search_ledamoter(q: Dict[str, Any]) -> Dict[str, Any]:
    if q.get("inkludera_tidigare") and not (q.get("namn") or q.get("parti") or q.get("valkrets") or q.get("utskott")):
        raise input_error(
            "--inkludera-tidigare utan andra filter skulle hämta flera tusen personer. Ange även --namn, --parti, --valkrets eller --utskott."
        )
    tokens = (q.get("namn") or "").lower().split()

    def matches_all(person: Dict[str, Any]) -> bool:
        name = full_name(person).lower()
        return all(token in name for token in tokens)

    def find(everyone: bool) -> List[Dict[str, Any]]:
        base = {
            "parti": q.get("parti"),
            "valkrets": q.get("valkrets"),
            "org": q.get("utskott"),
            "f_ar": q.get("fodelsear"),
            "kn": q.get("kon"),
            # Without rdlstatus the API returns the 349 members currently serving in the chamber.
            # "samtliga" adds ministers on leave from their seat and everyone who has left.
            "rdlstatus": "samtliga" if everyone else None,
        }
        if not tokens:
            return personlista(base)
        # The API only matches first name and last name separately, so query on one and filter on the rest.
        by_surname = [p for p in personlista(dict(base, enamn=tokens[-1])) if matches_all(p)]
        if by_surname:
            return by_surname
        return [p for p in personlista(dict(base, fnamn=tokens[0])) if matches_all(p)]

    everyone = bool(q.get("inkludera_tidigare"))
    people = find(everyone)
    widened = False
    if not people and tokens and not everyone:
        # A named person who is not serving right now is most often a minister or a former member.
        everyone = True
        widened = True
        people = find(True)

    order = q.get("sortera") or "namn"
    people.sort(key=lambda p: ((sv_key(p.get(order)) if order in ("parti", "valkrets") else [to_int(p.get("fodd_ar"))] if order == "fodelsear" else []),
                               sv_key(p.get("sorteringsnamn"))))
    limit = q.get("antal") or 50
    statistic = None
    if q.get("statistik"):
        field = {"parti": "parti", "valkrets": "valkrets", "kon": "kon", "fodelsear": "fodd_ar"}[q["statistik"]]
        counts: Dict[str, int] = {}
        for person in people:
            counts[str(person.get(field) or "okänd")] = counts.get(str(person.get(field) or "okänd"), 0) + 1
        statistic = {"gruppering": q["statistik"],
                     "grupper": [{"namn": k, "antal": counts[k]} for k in sorted(counts, key=lambda k: [to_int(k)] if field == "fodd_ar" else sv_key(k))]}
        limit = 0
    shown = [summarise_person(p) for p in people[:limit]]
    dest = None
    if q.get("bilder"):
        dest = resolve_dir(q.get("ut"))

        def fetch_portrait(pair: Any) -> None:
            summary, person = pair
            try:
                summary["bild_fil"] = str(dest / portrait(person, q.get("storlek") or "max", dest)["fil"])
            except RiksdagError as error:
                if error.typ == "natverk":
                    raise
                summary["bild_fel"] = error.meddelande

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(fetch_portrait, zip(shown, people[:limit])))
    return compact({
        "traffar": len(people),
        "visar": min(limit, len(people)),
        "urval": "tjänstgörande ledamöter, statsråd och tidigare ledamöter" if everyone
        else "ledamöter som tjänstgör i kammaren nu (statsråd och tidigare ledamöter ingår inte)",
        "notering": "Ingen tjänstgörande ledamot matchade namnet, så sökningen utökades." if widened and people else None,
        "statistik": statistic,
        "ledamoter": shown if not statistic else None,
        "bilder_mapp": str(dest) if dest else None,
    })


def get_ledamot(intressent_id: str, alla_uppdrag: bool = False, bild: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ident = intressent_id.strip()
    people = personlista({"iid": ident, "rdlstatus": "samtliga"})
    if not people:
        raise not_found(
            'Hittade ingen ledamot med intressent_id "%s". Använd `sok-ledamoter` för att slå upp rätt id.' % ident,
            build_url("personlista/", {"iid": ident, "rdlstatus": "samtliga"}),
        )
    person = people[0]
    now = today()
    uppdrag = [
        {
            "organ": i.get("organ_kod"), "roll": i.get("roll_kod"), "typ": i.get("typ"), "status": i.get("status"),
            "ordningsnummer": i.get("ordningsnummer"),
            "from": date_only(i.get("from")), "tom": date_only(i.get("tom")),
            "beskrivning": " ".join(str(s) for s in as_array(i.get("uppgift")) if s),
        }
        for i in as_array(dig(person, "personuppdrag", "uppdrag"))
    ]
    uppdrag.sort(key=lambda i: i["from"] or "", reverse=True)
    current = [i for i in uppdrag if not i["tom"] or i["tom"] >= now]

    details = person_details(person)

    out = summarise_person(person)
    out["bild_url"] = person.get("bild_url_max")
    out.update({
        "biografi": details["biografi"],
        "kontakt": details["kontakt"],
        "kandiderar_i_nasta_val": details["kandiderar_i_nasta_val"],
        "uppdrag": uppdrag if alla_uppdrag else current,
        "antal_uppdrag_totalt": len(uppdrag),
        "tips": "Använd --alla-uppdrag för historiska uppdrag." if not alla_uppdrag and len(uppdrag) > len(current) else None,
    })
    if bild:
        dest = resolve_dir(bild.get("ut"))
        entry = portrait(person, bild.get("storlek") or "max", dest)
        entry["fil"] = str(dest / entry["fil"])
        out["bild_fil"] = entry["fil"]  # same shape as in sok-ledamoter --bilder: the path as a string
        out["bild"] = entry
    return compact(out)


# ---------------------------------------------------------------------------
# Anföranden
# ---------------------------------------------------------------------------


def search_anforanden(q: Dict[str, Any]) -> Dict[str, Any]:
    antal = q.get("antal") or 20
    sida = q.get("sida") or 1
    lst = get_list(
        "anforandelista/",
        {"rm": rm_param(q.get("rm")), "parti": q.get("parti"), "iid": q.get("intressent_id"),
         "anftyp": "Nej" if q.get("exkludera_repliker") else None, "replik": "Y" if q.get("bara_repliker") else None,
         "d": q.get("efter"), "p": sida, "sz": antal},
        "anforandelista",
    )
    items = as_array(lst.get("anforande"))
    return compact({
        "visar": len(items),
        "sida": sida,
        # The API reports no total, so a full page means there may be more.
        "nasta_sida": sida + 1 if len(items) == antal else None,
        "anforanden": [
            {
                "dok_id": i.get("dok_id"), "anforande_nummer": i.get("anforande_nummer"),
                "datum": date_only(i.get("dok_datum")), "talare": i.get("talare"), "parti": i.get("parti"),
                "intressent_id": i.get("intressent_id"), "debatt": i.get("avsnittsrubrik"),
                "aktivitet": i.get("kammaraktivitet"), "replik": i.get("replik") == "Y",
                "behandlat_dok_id": i.get("rel_dok_id"), "url": i.get("protokoll_url_www"),
            }
            for i in items
        ],
    })


def get_anforande(dok_id: str, nummer: Any) -> Dict[str, Any]:
    key = "%s-%s" % (dok_id.strip(), str(nummer).strip())
    url = "%s/anforande/%s/json" % (BASE, urllib.parse.quote(key, safe=""))
    item = dig(fetch_json(url), "anforande")
    if not dig(item, "anforande_id"):
        raise not_found(
            'Hittade inget anförande "%s". dok_id ska vara protokollets id (t.ex. "HD09157") och nummer talarens nummer i protokollet – '
            "båda finns i svaret från `sok-anforanden`." % key,
            url,
        )
    return compact({
        "dok_id": item.get("dok_id"), "anforande_nummer": item.get("anforande_nummer"),
        "datum": date_only(item.get("dok_datum")), "protokoll": item.get("dok_titel"), "talare": item.get("talare"),
        "parti": item.get("parti"), "intressent_id": item.get("intressent_id"), "debatt": item.get("avsnittsrubrik"),
        "aktivitet": item.get("kammaraktivitet"), "replik": item.get("replik") == "Y",
        "behandlat_dok_id": item.get("rel_dok_id"), "url": item.get("protokoll_url_www"),
        # The protocol page on riksdagen.se does not always honour the #anf anchor; this address shows the speech itself.
        "text_url": "%s/anforande/%s/html" % (BASE, urllib.parse.quote(key, safe="")),
        "text": html_to_text(item.get("anforandetext")),
    })


# ---------------------------------------------------------------------------
# Voteringar
# ---------------------------------------------------------------------------

VOTE_KEYS = {"Ja": "ja", "Nej": "nej", "Avstår": "avstar", "Frånvarande": "franvarande"}


def tally_from_group(row: Dict[str, Any]) -> Dict[str, int]:
    return {"ja": to_int(row.get("Ja")), "nej": to_int(row.get("Nej")),
            "avstar": to_int(row.get("Avstår")), "franvarande": to_int(row.get("Frånvarande"))}


def search_voteringar(q: Dict[str, Any]) -> Dict[str, Any]:
    gruppering = q.get("gruppering")
    antal = q.get("antal") or (500 if gruppering else 50)
    lst = get_list(
        "voteringlista/",
        {"rm": rm_param(q.get("rm")), "bet": q.get("beteckning"), "punkt": q.get("punkt"), "parti": q.get("parti"),
         "valkrets": q.get("valkrets"), "iid": q.get("intressent_id"), "rost": q.get("rost"),
         "gruppering": gruppering, "sz": antal},
        "voteringlista",
    )
    rows = as_array(lst.get("votering"))
    no_filter = not (q.get("rm") or q.get("beteckning") or q.get("parti") or q.get("valkrets") or q.get("intressent_id"))
    note = "Inget filter angavs, så urvalet är godtyckligt. Ange --rm och/eller --beteckning, --intressent-id eller --parti." if no_filter else None

    if gruppering:
        # Counts are the number of individual votes cast, summed over every vote matching the filter.
        field = "intressent_id" if gruppering == "iid" else gruppering
        return compact({
            "gruppering": gruppering,
            "antal_grupper": len(rows),
            "notering": note,
            "grupper": [dict([(field, row.get(field))] + list(tally_from_group(row).items())) for row in rows],
        })
    return compact({
        "visar": len(rows),
        "notering": note,
        "roster": [
            {
                "votering_id": r.get("votering_id"), "rm": r.get("rm"), "beteckning": r.get("beteckning"),
                "punkt": r.get("punkt"), "datum": date_only(r.get("datum") or r.get("systemdatum")),
                "namn": r.get("namn"), "parti": r.get("parti"), "valkrets": r.get("valkrets"),
                "intressent_id": r.get("intressent_id"), "rost": r.get("rost"), "avser": r.get("avser"),
            }
            for r in rows
        ],
    })


def get_votering(votering_id: str, inkludera_ledamoter: bool = False) -> Dict[str, Any]:
    ident = votering_id.strip().upper()
    url = "%s/votering/%s/json" % (BASE, urllib.parse.quote(ident, safe=""))
    data = fetch_json(url)
    votes = as_array(dig(data, "votering", "dokvotering", "votering"))
    doc = dig(data, "votering", "dokument") or {}
    if not votes and doc.get("rm") and doc.get("beteckning"):
        # Votes outside a committee report (e.g. the vote on a proposed prime minister) come back as a bare
        # document without ballots. The ballots are still in the vote list under the same rm and beteckning.
        lst = get_list("voteringlista/", {"rm": rm_param(doc.get("rm")), "bet": doc.get("beteckning"), "sz": 2000}, "voteringlista")
        votes = [row for row in as_array(lst.get("votering")) if str(row.get("votering_id") or "").upper() == ident]
    if not votes:
        raise not_found(
            'Hittade ingen votering med id "%s". votering_id fås från `sok-voteringar --gruppering votering_id` eller från '
            "utskottsforslag i `dokument`." % votering_id,
            url,
        )
    first = votes[0]
    totalt = {"ja": 0, "nej": 0, "avstar": 0, "franvarande": 0}
    per_parti: Dict[str, Dict[str, int]] = {}
    for vote in votes:
        key = VOTE_KEYS.get(vote.get("rost"))
        if not key:
            continue
        totalt[key] += 1
        party = per_parti.setdefault(vote.get("parti"), {"ja": 0, "nej": 0, "avstar": 0, "franvarande": 0})
        party[key] += 1

    out: Dict[str, Any] = {
        "votering_id": first.get("votering_id"),
        "titel": doc.get("titel"),
        "behandlat_dok_id": first.get("dok_id") or doc.get("dok_id"),
        "rm": first.get("rm"),
        "beteckning": first.get("beteckning"),
        "punkt": first.get("punkt"),
        "punkttyp": first.get("punkttyp") or None,
        "typ": first.get("votering") or None,
        "avser": first.get("avser"),
        "datum": date_only(first.get("datum") or first.get("systemdatum") or doc.get("datum")),
        "utfall": "Ja" if totalt["ja"] > totalt["nej"] else "Nej" if totalt["nej"] > totalt["ja"] else "Lika",
        "totalt": totalt,
        "per_parti": [dict(parti=p, **per_parti[p]) for p in sorted(per_parti, key=sv_key)],
    }
    if inkludera_ledamoter:
        out["ledamoter"] = [
            {"namn": v.get("namn"), "parti": v.get("parti"), "valkrets": v.get("valkrets"),
             "rost": v.get("rost"), "intressent_id": v.get("intressent_id")}
            for v in votes
        ]
    return out


# ---------------------------------------------------------------------------
# Kalender
# ---------------------------------------------------------------------------


def calendar_time(value: Optional[str]) -> Optional[str]:
    """"20261203T143000" -> "2026-12-03 14:30"."""
    match = re.match(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})", value or "")
    return "%s-%s-%s %s:%s" % match.groups() if match else None


def get_kalender(q: Dict[str, Any]) -> Dict[str, Any]:
    start = q.get("from") or today()
    tom = q.get("tom")
    # The endpoint answers with an HTML form unless at least one organ or activity is given. d= is the server-side start
    # date (dates are also filtered here). The API ignores akt when org is given, so that case is filtered on category here.
    organ = q.get("organ") if (q.get("organ") or q.get("aktivitet")) else list(KALENDER_ORGAN)
    lst = get_list("kalender/", {"org": organ, "akt": q.get("aktivitet"), "d": start}, "kalenderlista")
    category_filter = None
    note = None
    if q.get("organ") and q.get("aktivitet"):
        wanted = [AKT_CATEGORY.get(a) for a in q["aktivitet"]]
        if all(wanted):
            category_filter = set(wanted)
        else:
            note = "--aktivitet ignoreras av API:et när --organ anges och kunde inte filtreras här (okänd kod)."

    events = []
    for event in as_array(lst.get("kalender")):
        if category_filter and not category_filter & set(str(event.get("CATEGORIES") or "").split(",")):
            continue
        description = "\n".join(str(s) for s in as_array(event.get("DESCRIPTION"))).replace("\\n", "\n")
        description = re.sub(r"\\([,;])", r"\1", description)
        ids = re.search(r"dok_id\{([^}]*)\}", str(event.get("XRDDATA") or ""))
        events.append({
            "start": calendar_time(event.get("DTSTART")),
            "slut": calendar_time(event.get("DTEND")),
            "titel": event.get("SUMMARY"),
            "plats": event.get("LOCATION"),
            "kategorier": event.get("CATEGORIES"),
            "tidsangivelse": event.get("XRDDTSTARTSTATUS"),
            "beskrivning": html_to_text(description) if q.get("full") else excerpt(description, 400),
            "dok_id": [x.strip() for x in ids.group(1).split(",") if x.strip()] if ids else None,
            "uid": event.get("UID"),
            "rm": event.get("XRDRM"),
        })
    events = [e for e in events if e["start"] and e["start"][:10] >= start and (not tom or e["start"][:10] <= tom)]
    events.sort(key=lambda e: e["start"])
    limit = q.get("antal") or 50
    return compact({
        "period": {"from": start, "tom": tom},
        "traffar": len(events),
        "visar": min(limit, len(events)),
        "notering": note,
        "handelser": events[:limit],
    })


# ---------------------------------------------------------------------------
# Files on disk: names, downloads, atomic writes
# ---------------------------------------------------------------------------

DEFAULT_DIR = os.path.join("riksdag-regering-underlag", "riksdagen")
PAUSE = 0.3  # seconds between pages when fetching everything with --alla


def slug(text: Any, max_len: int = 60) -> str:
    """ASCII slug: 'Statens budget 2025 – Rambeslutet' -> 'statens-budget-2025-rambeslutet'."""
    ascii_text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    full = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    if len(full) <= max_len:
        return full
    cut = full[:max_len]
    if full[max_len] != "-" and cut.rfind("-") >= max_len * 0.6:
        cut = cut[: cut.rfind("-")]  # end on a whole word rather than in the middle of one
    return cut.strip("-")


def safe_filename(parts: List[str], ext: str, max_len: int = 120) -> str:
    """Join parts with '_' into a safe file name (no separators, ASCII, at most max_len characters).

    The last part is the free-text title and is shortened first.
    """
    clean = [re.sub(r"[^A-Za-z0-9._-]+", "-", str(p or "")).strip("-.") for p in parts[:-1]] + [str(parts[-1] or "")]
    suffix = "." + re.sub(r"[^a-z0-9]", "", ext.lower())[:8] if ext else ""
    prefix = "_".join(p for p in clean[:-1] if p)
    room = max_len - len(suffix) - (len(prefix) + 1 if prefix else 0)
    title = slug(clean[-1], max(room, 0)) if clean else ""
    base = "_".join(p for p in (prefix, title) if p) or "fil"
    return base[: max_len - len(suffix)].rstrip("-._") + suffix


def unique_name(name: str, used: set) -> str:
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    candidate, number = name, 2
    while candidate in used:
        candidate = "%s_%d%s" % (stem, number, "." + ext if ext else "")
        number += 1
    used.add(candidate)
    return candidate


def resolve_dir(ut: Optional[str]) -> Path:
    """Absolute target folder (created if needed). Default: ./riksdag-regering-underlag/riksdagen/."""
    path = Path(ut or DEFAULT_DIR).expanduser().resolve()
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise input_error("Kunde inte skapa mappen %s: %s" % (path, error), "Välj en annan mapp med --ut.")
    return path


def atomic_write(path: Path, data: bytes) -> None:
    """Write via a temp file in the same folder and os.replace, so a file is never half written."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".part")
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
            os.chmod(tmp, 0o644)
            os.replace(tmp, str(path))
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
    except OSError as error:
        raise input_error("Kunde inte skriva %s: %s" % (path, error), "Välj en annan sökväg.")


def check_download_url(url: str) -> str:
    """Return the https URL if it is on the declared host (scheme-relative //host/... is upgraded to https)."""
    if url.startswith("//"):
        url = "https:" + url
    if not url.startswith(BASE + "/"):
        raise input_error("Bara https-adresser på data.riksdagen.se kan hämtas (fick %r)." % url[:200])
    if "/../" in url or url.endswith("/..") or "\\" in url:
        raise input_error("Adressen får inte innehålla .. eller omvända snedstreck (fick %r)." % url[:200])
    return url


class _TooBig(Exception):
    pass


def local_error(path: Any, error: BaseException) -> RiksdagError:
    """A local filesystem problem: reported as indata, never retried and without the network hint."""
    return input_error("Kunde inte skriva eller läsa %s: %s" % (path, error), "Välj en annan mapp eller sökväg (--ut/--spara).")


def download_file(url: str, dest_dir: Path, filename: str, max_bytes: int, expected: Optional[int] = None) -> Dict[str, Any]:
    """Stream url to dest_dir/filename. Returns {"status": "sparad"|"fanns_redan"|"hoppad", "byte", "kalla", ...}.

    Files above max_bytes are never written (checked against the announced size and while streaming).
    An existing file of identical size is kept. A file shorter than the announced Content-Length is never saved.
    """
    url = check_download_url(url)
    target = dest_dir / filename
    result = {"fil": filename, "kalla": url}

    def existing(size: Optional[int]) -> bool:
        try:
            return size is not None and target.is_file() and target.stat().st_size == size
        except OSError as error:
            raise local_error(target, error)

    if expected is not None and expected > max_bytes:
        return dict(result, status="hoppad", byte=expected, orsak="större än --max-mb")
    if existing(expected):
        return dict(result, status="fanns_redan", byte=expected)

    def consume(response: Any) -> Dict[str, Any]:
        length = to_int(response.headers.get("Content-Length"), -1)
        size = length if length >= 0 else expected
        if size is not None and size > max_bytes:
            return dict(result, status="hoppad", byte=size, orsak="större än --max-mb")
        if existing(size):
            return dict(result, status="fanns_redan", byte=size)
        try:
            fd, tmp = tempfile.mkstemp(dir=str(dest_dir), suffix=".part")
        except OSError as error:
            raise local_error(dest_dir, error)
        written = 0
        try:
            with os.fdopen(fd, "wb") as out:
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:
                        raise _TooBig()
                    try:
                        out.write(chunk)
                    except OSError as error:
                        raise local_error(target, error)
            if length >= 0 and written != length:
                raise _Truncated("%d av %d byte" % (written, length))
            try:
                os.chmod(tmp, 0o644)
                os.replace(tmp, str(target))
            except OSError as error:
                raise local_error(target, error)
        except _TooBig:
            os.remove(tmp)
            return dict(result, status="hoppad", byte=size, orsak="större än --max-mb (upptäcktes under nedladdningen)")
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        return dict(result, status="sparad", byte=written)

    outcome = _request(url, consume, "*/*")
    if outcome is None:
        raise not_found("Filen finns inte (404): %s" % url, url)
    return outcome


def file_entry(outcome: Dict[str, Any], typ: str) -> Dict[str, Any]:
    entry = {"fil": outcome["fil"], "typ": typ, "byte": outcome.get("byte"), "kalla": outcome["kalla"]}
    if outcome["status"] == "fanns_redan":
        entry["fanns_redan"] = True
    return entry


def skipped_entry(outcome: Dict[str, Any], typ: str) -> Dict[str, Any]:
    return {"fil": outcome["fil"], "typ": typ, "byte": outcome.get("byte"), "orsak": outcome.get("orsak"),
            "url": outcome["kalla"], "atgard": "Höj gränsen med --max-mb om du vill ha filen."}


# ---------------------------------------------------------------------------
# hamta: download a document's material
# ---------------------------------------------------------------------------

HAMTA_VAD = ["bilagor", "text", "html", "json"]


def fetch_status(dok_id: str) -> Any:
    """Return (url, raw dokumentstatus data, status dict, dokument dict) or raise saknas."""
    ident = dok_id.strip()
    url = "%s/dokumentstatus/%s.json" % (BASE, urllib.parse.quote(ident, safe=""))
    data = fetch_json(url)
    status = dig(data, "dokumentstatus")
    if not dig(status, "dokument"):
        raise not_found(
            'Hittade inget riksdagsdokument med dok_id "%s". Använd `sok-dokument` för att hitta rätt dok_id (t.ex. "HD024126").' % ident,
            url,
        )
    return url, data, status, status["dokument"]


def hamta(dok_id: str, ut: Optional[str], vad: Optional[List[str]], max_mb: int) -> Dict[str, Any]:
    wanted = vad or ["bilagor"]
    for item in wanted:
        if item not in HAMTA_VAD:
            raise input_error("--vad: okänt värde %r. Välj bland %s." % (item, ", ".join(HAMTA_VAD)))
    _, data, status, doc = fetch_status(dok_id)
    attachments = [b for b in as_array(dig(status, "dokbilaga", "bilaga")) if b.get("fil_url")]
    if not vad and not attachments:
        wanted = ["text"]  # fall back to the plain text when there is nothing else to download
    dest = resolve_dir(ut)
    max_bytes = max_mb * 1024 * 1024
    rm_part = str(doc.get("rm") or "").replace("/", "-")
    head = [rm_part, doc.get("beteckning"), doc.get("dok_id")]
    title = doc.get("titel") or ""
    used: set = set()
    files: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []

    def save_text(kind: str, ext: str, text: str) -> None:
        name = unique_name(safe_filename(head + [title], ext), used)
        payload = text.encode("utf-8", errors="replace")
        target = dest / name
        try:
            same = target.is_file() and target.read_bytes() == payload  # compare content, not just size
        except OSError as error:
            raise local_error(target, error)
        if same:
            files.append({"fil": name, "typ": kind, "byte": len(payload), "kalla": "dokumentstatus", "fanns_redan": True})
            return
        atomic_write(target, payload)
        files.append({"fil": name, "typ": kind, "byte": len(payload), "kalla": "dokumentstatus"})

    if "bilagor" in wanted:
        for number, item in enumerate(attachments, 1):
            ext = str(item.get("filtyp") or Path(str(item.get("filnamn") or "")).suffix.lstrip(".") or "bin")
            extra = [slug(item.get("titel"), 40)] if len(attachments) > 1 and number > 1 else []
            name = unique_name(safe_filename(head + [" ".join([title] + extra)], ext), used)
            outcome = download_file(item["fil_url"], dest, name, max_bytes, to_int(item.get("filstorlek")) or None)
            (skipped if outcome["status"] == "hoppad" else files).append(
                skipped_entry(outcome, ext) if outcome["status"] == "hoppad" else file_entry(outcome, ext))
    if "text" in wanted:
        text = html_to_text(doc.get("html"))
        text_url = str(doc.get("dokument_url_text") or "")
        text_url = "https:" + text_url if text_url.startswith("//") else text_url
        if not text and text_url.startswith(BASE + "/"):
            text = html_to_text(http_get(text_url) or "")
        if text:
            save_text("text", "txt", text)
        else:
            skipped.append({"typ": "text", "orsak": "Dokumentet saknar text i API:et – se bilagor (ofta PDF)."})
    if "html" in wanted:
        if doc.get("html"):
            save_text("html", "html", str(doc["html"]))
        else:
            skipped.append({"typ": "html", "orsak": "Dokumentet saknar HTML i API:et."})
    if "json" in wanted:
        save_text("json", "json", json.dumps(data, ensure_ascii=False, indent=2))
    return compact({"dok_id": doc.get("dok_id"), "titel": doc.get("titel"), "mapp": str(dest),
                    "filer": files, "hoppade_over": skipped}, top_level=True)


# ---------------------------------------------------------------------------
# Portraits
# ---------------------------------------------------------------------------


def portrait(person: Dict[str, Any], storlek: str, dest: Path) -> Dict[str, Any]:
    url = person.get("bild_url_" + storlek)
    if not url:
        raise not_found("Ledamoten saknar porträtt i storlek %s." % storlek)
    name = safe_filename([person.get("intressent_id"), storlek, full_name(person)], "jpg")
    outcome = download_file(url, dest, name, 20 * 1024 * 1024)
    if outcome["status"] == "hoppad":
        raise input_error("Porträttet var större än 20 MB.")
    return file_entry(outcome, "jpg")


# ---------------------------------------------------------------------------
# Bulk datasets
# ---------------------------------------------------------------------------

DATASET_FORMAT = ["json", "csv", "xml", "sql", "text", "html", "csvt"]


def parse_catalogue(xml_text: str) -> List[Dict[str, Any]]:
    """Parse dataset/katalog/dataset.xml into a list of dataset dicts."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as error:
        raise RiksdagError("kalla", "Datasetkatalogen gick inte att tolka som XML: %s" % error, SOURCE_HINT, BASE + "/dataset/katalog/dataset.xml")
    out = []
    for el in root.iter("dataset"):
        def field(tag: str) -> str:
            return (el.findtext(tag) or "").strip()
        url = field("url")
        out.append({
            "namn": field("namn"), "typ": field("typ"), "samling": field("samling"),
            "beskrivning": field("description") or field("beskrivning"),
            "period": field("rm"), "format": field("format"), "filformat": field("filformat"),
            "storlek": to_int(field("storlek")), "uppdaterad": field("uppdaterad"), "filnamn": field("filnamn"),
            "url": BASE + url if url.startswith("/") else url,
        })
    return out


def load_catalogue() -> List[Dict[str, Any]]:
    url = BASE + "/dataset/katalog/dataset.xml"
    body = http_get(url)
    if body is None:
        raise RiksdagError("kalla", "Datasetkatalogen hittades inte.", SOURCE_HINT, url)
    return parse_catalogue(body)


def digits(text: Any) -> str:
    return re.sub(r"\D", "", str(text or ""))


def filter_datasets(entries: List[Dict[str, Any]], sok: Optional[str] = None, typ: Optional[List[str]] = None,
                    fmt: Optional[str] = None, rm: Optional[str] = None) -> List[Dict[str, Any]]:
    tokens = (sok or "").casefold().split()
    types = [t.casefold() for t in typ or []]
    out = []
    for e in entries:
        hay = " ".join([e["namn"], e["typ"], e["samling"], e["beskrivning"], e["filnamn"]]).casefold()
        if not all(t in hay for t in tokens):
            continue
        if types and e["typ"].casefold() not in types and e["namn"].casefold() not in types:
            continue
        if fmt and e["format"] != fmt:
            continue
        if rm and digits(e["period"]) != digits(rm):
            continue
        out.append(e)
    return out


def dataset_list(q: Dict[str, Any]) -> Dict[str, Any]:
    entries = load_catalogue()
    found = filter_datasets(entries, q.get("sok"), q.get("typ"), q.get("format"), q.get("rm"))
    limit = q.get("antal") or 50
    return compact({
        "katalog_totalt": len(entries), "traffar": len(found), "visar": min(limit, len(found)),
        "dataset": [{k: e[k] for k in ("namn", "typ", "beskrivning", "period", "format", "storlek", "uppdaterad", "filnamn", "url")}
                    for e in found[:limit]],
    })


def safe_extract(zip_path: Path, dest: Path, max_total: int, max_files: int = 100000) -> Dict[str, Any]:
    """Extract a zip without trusting it: no path traversal, capped size and file count."""
    try:
        zf = zipfile.ZipFile(str(zip_path))
    except (zipfile.BadZipFile, OSError) as error:
        raise RiksdagError("kalla", "Filen är ingen giltig zip-fil: %s" % error, "Hämta filen igen.")
    with zf:
        infos = zf.infolist()
        if len(infos) > max_files:
            raise RiksdagError("kalla", "Zip-filen avvisades: %d filer (gräns %d)." % (len(infos), max_files), "Packa inte upp den här filen.")
        if sum(i.file_size for i in infos) > max_total:
            raise RiksdagError("kalla", "Zip-filen avvisades: uppackad storlek över %d byte (4 × --max-mb)." % max_total,
                               "Höj --max-mb om du litar på filen.")
        root = dest.resolve()
        plan = []
        for info in infos:
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                raise RiksdagError("kalla", "Zip-filen avvisades: absolut sökväg %r." % name[:100], "Packa inte upp den här filen.")
            target = (root / name).resolve()
            if target != root and root not in target.parents:
                raise RiksdagError("kalla", "Zip-filen avvisades: %r lämnar målmappen." % name[:100], "Packa inte upp den här filen.")
            plan.append((info, target))
        written, count = 0, 0
        for info, target in plan:
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(str(target), "wb") as out:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_total:
                        raise RiksdagError("kalla", "Zip-filen avvisades: uppackningen översteg storleksgränsen.", "Packa inte upp den här filen.")
                    out.write(chunk)
            count += 1
    return {"mapp": str(dest), "antal_filer": count, "byte": written}


def hamta_dataset(target: str, ut: Optional[str], max_mb: int, packa_upp: bool, fmt: Optional[str]) -> Dict[str, Any]:
    entry: Optional[Dict[str, Any]] = None
    if target.startswith("http") or target.startswith("/dataset/"):
        url = check_download_url(BASE + target if target.startswith("/") and not target.startswith("//") else target)
    else:
        entries = load_catalogue()
        wanted = target.strip().casefold()
        matches = [e for e in entries if e["filnamn"].casefold() == wanted]
        if not matches:
            matches = [e for e in entries if e["samling"].casefold() == wanted or e["filnamn"].casefold().startswith(wanted + ".")]
        if fmt:
            matches = [e for e in matches if e["format"] == fmt]
        if not matches:
            raise not_found("Hittade inget dataset som heter %r. Slå upp namnet med `dataset --sok …`." % target)
        if len(matches) > 1:
            raise input_error("%r matchar flera filer: %s." % (target, ", ".join(e["filnamn"] for e in matches)),
                              "Ange ett exakt filnamn eller välj format med --format.")
        entry = matches[0]
        url = entry["url"]
    filename = re.sub(r"[^A-Za-z0-9._-]+", "_", urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1])
    if filename.strip("._") == "":
        raise input_error("Kunde inte härleda ett giltigt filnamn från adressen %r." % url[:200], "Ange adressen till en zip-fil under /dataset/.")
    if len(filename) > 100:
        filename = filename[:80] + filename[-20:]
    dest = resolve_dir(ut)
    outcome = download_file(url, dest, filename, max_mb * 1024 * 1024, entry["storlek"] if entry else None)
    out: Dict[str, Any] = {"mapp": str(dest)}
    if outcome["status"] == "hoppad":
        out["hoppade_over"] = [skipped_entry(outcome, "zip")]
        return compact(out)
    out["fil"] = file_entry(outcome, "zip")
    if packa_upp:
        folder = dest / re.sub(r"\.zip$", "", filename, flags=re.I)
        out["uppackat"] = safe_extract(dest / filename, folder, 4 * max_mb * 1024 * 1024)
    return compact(out)


# ---------------------------------------------------------------------------
# Export (--spara) and fetching every page (--alla)
# ---------------------------------------------------------------------------

LIST_KEYS = {"sok-dokument": "dokument", "nytt": "dokument", "sok-ledamoter": "ledamoter", "sok-anforanden": "anforanden",
             "kalender": "handelser", "dataset": "dataset", "votering": "ledamoter"}


def cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list) and all(not isinstance(v, (dict, list)) for v in value):
        return " | ".join(cell(v) for v in value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def export_rows(kommando: str, result: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """The main list of a result as flat rows, or None when the command has no list to flatten."""
    if kommando == "partioversikt":
        rows = []
        for parti, part in result.get("partier", {}).items():
            for doc in part.get("dokument", []):
                rows.append(dict(parti=parti, **doc))
            if "fel" in part:
                rows.append({"parti": parti, "fel": part["fel"]})
        return rows
    if kommando == "dagordning":
        return [dict({k: v for k, v in grupp.items() if k not in ("punkter", "ovrigt")}, **punkt)
                for grupp in result.get("grupper", []) for punkt in (grupp.get("punkter") or [{}])]
    if kommando == "blockrostning":
        rows = []
        for vote in result.get("voteringar", []):
            row = {"votering_id": vote.get("votering_id"), "forslagspunkt": vote.get("forslagspunkt"), "avser": vote.get("avser")}
            row.update({"totalt_" + k: v for k, v in vote.get("totalt", {}).items()})
            for group in vote.get("grupper", []):
                row.update({"%s_%s" % (group["grupp"].replace(", ", "+"), k): v for k, v in group.items() if k != "grupp"})
            rows.append(row)
        return rows
    if kommando == "sok-voteringar":
        return result.get("roster") if "roster" in result else result.get("grupper")
    key = LIST_KEYS.get(kommando)
    value = result.get(key) if key else None
    return value if isinstance(value, list) else None


def csv_safe(value: Any) -> str:
    """Cell text for CSV; text starting with = + - @ tab or CR gets a leading quote (spreadsheet formula injection)."""
    text = cell(value)
    if not isinstance(value, (int, float)) and text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def to_csv(rows: List[Dict[str, Any]]) -> Any:
    columns: List[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([csv_safe(row.get(c)) for c in columns])
    return columns, ("\ufeff" + buffer.getvalue()).encode("utf-8", errors="replace")  # BOM so Excel reads UTF-8


def check_spara(kommando: str, spara: str, ledamoter: bool = True) -> Path:
    path = Path(spara).expanduser().resolve()
    ext = path.suffix.lower()
    if ext not in (".json", ".csv"):
        raise input_error("--spara: filnamnet ska sluta på .json eller .csv (fick %r)." % spara)
    if ext == ".csv" and kommando in ("utskott", "referens", "dokument", "ledamot", "anforande", "hamta", "hamta-dataset"):
        raise input_error("--spara .csv stöds inte för %s – använd .json." % kommando)
    if kommando == "votering" and not ledamoter:
        raise input_error("--spara på `votering` kräver --ledamoter (annars finns ingen lista att spara).")
    return path


def export_result(kommando: str, result: Dict[str, Any], spara: str) -> Dict[str, Any]:
    path = check_spara(kommando, spara)
    rows = export_rows(kommando, result)
    columns = None
    if path.suffix.lower() == ".csv":
        if rows is None:
            raise input_error("Resultatet från %s har ingen lista att göra CSV av – använd .json." % kommando)
        columns, payload = to_csv(rows)
    else:
        payload = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8", errors="replace")
        if rows is not None:
            columns = []
            for row in rows:
                columns += [k for k in row if k not in columns]
    atomic_write(path, payload)
    summary: Dict[str, Any] = {"sparad": str(path), "format": path.suffix.lower()[1:], "bytes": len(payload)}
    if rows is not None:
        summary.update({"rader": len(rows), "kolumner": columns, "forhandsvisning": rows[:3]})
        if not rows:
            summary["notering"] = "Inga rader matchade, så filen innehåller ingen data."
    for key, value in result.items():
        if not isinstance(value, list) and key not in summary:
            summary[key] = value
    if kommando == "partioversikt":
        summary["partier"] = {
            party: {"traffar": part.get("traffar"), "sparade_rader": len(part.get("dokument", []))} if "fel" not in part
            else {"fel": part["fel"].get("typ")}
            for party, part in result.get("partier", {}).items()}
    return summary


def fetch_all(fn: Any, query: Dict[str, Any], key: str, max_traffar: int, page_size: int = 200) -> Dict[str, Any]:
    """Call a paged search until every page is fetched or max_traffar items are collected."""
    items: List[Any] = []
    total = None
    page = 1
    more = False
    while True:
        result = fn(dict(query, sida=page, antal=page_size))
        batch = result.get(key) or []
        total = result.get("traffar", total)
        items.extend(batch)
        following = result.get("nasta_sida")
        if len(items) >= max_traffar:
            more = following is not None or len(items) > max_traffar
            break
        if following is None or not batch:
            break
        page = following
        time.sleep(PAUSE)
    items = items[:max_traffar]
    return compact({"traffar": total, "hamtade": len(items), "avkortad": more, key: items})


# ---------------------------------------------------------------------------
# Utskott och nytt
# ---------------------------------------------------------------------------

NYTT_DOKTYP = ["prop", "bet", "mot", "ip", "fr", "frs", "rskr", "prot"]
ROLE_RANK = {"ordförande": 0, "förste vice ordförande": 1, "vice ordförande": 1, "andre vice ordförande": 2, "ledamot": 3, "suppleant": 4}


def committee(kod: str) -> Dict[str, str]:
    """Map a committee code (any case, MjU or MJU) to the document code and the calendar code."""
    wanted = kod.strip().casefold()
    code = next((k for k in UTSKOTT if k.casefold() == wanted), None)
    if code is None:
        raise input_error("Okänt utskott %r. Giltiga koder: %s." % (kod, ", ".join(UTSKOTT)), "Se `referens` för koderna.")
    cal = next((k for k in KALENDER_ORGAN if k.casefold() == code.casefold()), code)
    return {"kod": code, "namn": UTSKOTT[code], "kalender": cal}


def guarded(fn: Any) -> Any:
    """Run one part of an overview; a failure becomes a `fel` entry unless the network is down."""
    try:
        return fn()
    except RiksdagError as error:
        if error.typ == "natverk":
            raise
        return error.to_dict()["fel"]


def committee_members(code: str) -> List[Dict[str, Any]]:
    now = today()
    out = []
    for person in personlista({"org": code}):
        best = None
        for item in as_array(dig(person, "personuppdrag", "uppdrag")):
            if str(item.get("organ_kod") or "").casefold() != code.casefold():
                continue
            start, end = date_only(item.get("from")) or "", date_only(item.get("tom"))
            if start <= now and (not end or end >= now):
                role = item.get("roll_kod") or ""
                if best is None or ROLE_RANK.get(role.casefold(), 5) < ROLE_RANK.get(best.casefold(), 5):
                    best = role
        if best is not None:
            out.append({"namn": full_name(person), "parti": person.get("parti"), "roll": best,
                        "intressent_id": person.get("intressent_id")})
    out.sort(key=lambda m: (ROLE_RANK.get(m["roll"].casefold(), 5), sv_key(m["namn"])))
    return compact(out)


def doc_brief(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {k: doc.get(k) for k in ("dok_id", "doktyp", "beteckning", "titel", "datum", "status", "url")}


def utskott(kod: str, rm: Optional[str], antal: int) -> Dict[str, Any]:
    info = committee(kod)
    period = normalize_riksmote(rm) if rm else riksmote_for()

    def reports() -> Any:
        res = search_dokument({"doktyp": ["bet"], "utskott": info["kod"], "rm": period, "sortering": "datum", "antal": antal})
        return {"traffar": res.get("traffar", 0), "dokument": [doc_brief(d) for d in res.get("dokument", [])]}

    def upcoming() -> Any:
        return get_kalender({"organ": [info["kalender"]], "antal": antal}).get("handelser", [])

    def others() -> Any:
        res = search_dokument({"doktyp": ["mot", "yttr"], "utskott": info["kod"], "rm": period, "sortering": "datum", "antal": antal})
        return {"traffar": res.get("traffar", 0), "dokument": [doc_brief(d) for d in res.get("dokument", [])]}

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(guarded, fn) for fn in (lambda: committee_members(info["kod"]), reports, upcoming, others)]
        members, bet, kommande, senaste = [f.result() for f in futures]
    out = {
        "utskott": {"kod": info["kod"], "namn": info["namn"]},
        "rm": period,
        "rm_notering": "rm gäller betankanden och senaste_dokument. ledamoter och kommande är alltid dagens, inte riksmötets.",
        "ledamoter": members,
        "betankanden": bet,
        "kommande": kommande,
        "senaste_dokument": senaste,
        "notering": "Motioner och yttranden kan filtreras på utskottet de hänvisats till. Propositioner, interpellationer och frågor "
                    "saknar utskott i API:et och ingår därför inte i senaste_dokument.",
    }
    if period == riksmote_for():
        del out["rm_notering"]
    return out


def nytt(q: Dict[str, Any]) -> Dict[str, Any]:
    now = today()
    updated = q.get("uppdaterad_sedan")
    sedan = updated or q.get("sedan") or (date.fromisoformat(now) - timedelta(days=q.get("dagar") or 7)).isoformat()
    types = q.get("doktyp") or NYTT_DOKTYP
    info = committee(q["utskott"]) if q.get("utskott") else None
    base = {"sok": q.get("sok"), "parti": q.get("parti"), "intressent_id": q.get("intressent_id"),
            "utskott": info["kod"] if info else None, "ordning": "fallande",
            "from": None if updated else sedan, "uppdaterad_sedan": updated, "sortering": "systemdatum" if updated else "datum"}

    def main_list() -> Any:
        if q.get("alla"):
            return fetch_all(search_dokument, dict(base, doktyp=types), "dokument", q.get("max_traffar") or 2000)
        return search_dokument(dict(base, doktyp=types, antal=q.get("antal") or 50))

    def count(kind: str) -> Any:
        return search_dokument(dict(base, doktyp=[kind], antal=1)).get("traffar", 0)

    def upcoming() -> Any:
        return get_kalender({"organ": [info["kalender"] if info else "kamm"], "antal": 10}).get("handelser", [])

    with ThreadPoolExecutor(max_workers=4) as pool:
        main_f = pool.submit(main_list)
        kommande_f = pool.submit(guarded, upcoming)
        count_f = {t: pool.submit(guarded, lambda t=t: count(t)) for t in types}
        res = main_f.result()
        kommande = kommande_f.result()
        counts = {t: f.result() for t, f in count_f.items()}
    out = {"sedan": sedan, "avser": "systemdatum (senast ändrad)" if updated else "datum", "tom": now, "traffar": res.get("traffar", 0),
           "per_doktyp": {t: v for t, v in counts.items() if isinstance(v, int)},
           "dokument": res.get("dokument", [])}
    for key in ("hamtade", "avkortad", "nasta_sida"):
        if key in res:
            out[key] = res[key]
    out["kommande"] = kommande
    return out


# ---------------------------------------------------------------------------
# Document details: reservations, vote tables, debates (dokument / sok-dokument)
# ---------------------------------------------------------------------------

PARTY_ORDER = ["S", "M", "SD", "C", "V", "KD", "L", "MP", "-"]
# Document types that use the calendar year (ÅÅÅÅ) as rm instead of a riksmöte (ÅÅÅÅ/ÅÅ).
YEAR_DOKTYP = ["sou", "ds", "dir", "sfs", "rir", "komm", "vpnbeslut"]


def parse_parties(value: Any) -> List[str]:
    """Parties from a string like '"S"', '"S","V"' or a list of such strings, in the usual party order."""
    found: List[str] = []
    for item in as_array(value):
        for code in re.findall(r'[^",\s]+', str(item)):
            if code not in found:
                found.append(code)
    return sorted(found, key=lambda c: PARTY_ORDER.index(c) if c in PARTY_ORDER else len(PARTY_ORDER))


def link_ok(url: Any) -> Optional[str]:
    """Pass a media link through only if it is https on a riksdagen.se host. It is never fetched by this script."""
    text = str(url or "")
    if text.startswith("//"):
        text = "https:" + text
    parts = urllib.parse.urlsplit(text)
    host = parts.hostname or ""
    if parts.scheme == "https" and (host == "riksdagen.se" or host.endswith(".riksdagen.se")):
        return text
    return None


def _vote_row(party: Any, cells: List[Any]) -> Dict[str, Any]:
    numbers = [to_int(c) for c in (cells + [0, 0, 0, 0])[:4]]
    return {"parti": html_to_text(str(party)) if party is not None else None,
            "ja": numbers[0], "nej": numbers[1], "avstar": numbers[2], "franvarande": numbers[3]}


def parse_rostning(value: Any) -> Dict[str, Any]:
    """Parse the vote summary table of a committee proposal (JSON table or HTML string) into rows per party."""
    rows: List[Dict[str, Any]] = []
    total = None
    title = None
    if isinstance(value, dict):
        table = value.get("table") or {}
        caption = table.get("caption")
        if isinstance(caption, dict):
            title = " – ".join(x.strip() for x in (caption.get("b"), caption.get("#text")) if isinstance(x, str) and x.strip())
        elif isinstance(caption, str):
            title = caption.strip()
        for tr in as_array(dig(table, "tbody", "tr")):
            if isinstance(tr, dict) and tr.get("th") is not None:
                rows.append(_vote_row(tr.get("th"), as_array(tr.get("td"))))
        foot = as_array(dig(table, "tfooter", "tr"))
        if foot and isinstance(foot[0], dict):
            total = _vote_row("Totalt", as_array(foot[0].get("td")))
    elif isinstance(value, str) and "<tr" in value.lower():
        cap = re.search(r"<caption[^>]*>(.*?)</caption>", value, re.S | re.I)
        title = re.sub(r"\s+", " ", html_to_text(cap.group(1))) if cap else None
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", value, re.S | re.I):
            head = re.search(r"<th[^>]*>(.*?)</th>", tr, re.S | re.I)
            cells = [html_to_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
            if head and len(cells) >= 4:
                row = _vote_row(html_to_text(head.group(1)), cells)
                if row["parti"].lower().startswith("totalt"):
                    total = row
                else:
                    rows.append(row)
    if total:
        total = {k: v for k, v in total.items() if k != "parti"}
    return {"rostning": rows, "rostning_totalt": total, "rostning_avser": title or None}


def debate_from_row(row: Dict[str, Any], brief: bool = False) -> Optional[Dict[str, Any]]:
    """Debate data (from a dokumentlista row): who spoke when, length, audio link and video id. Never downloaded."""
    speeches = [a for a in as_array(dig(row, "debatt", "anforande")) if isinstance(a, dict)]
    if not (row.get("debattdag") or row.get("debattsekunder") or speeches):
        return None
    audio = link_ok(row.get("audio"))
    if brief:
        return compact({"debattsekunder": to_int(row.get("debattsekunder")) or None, "antal_anforanden": len(speeches),
                        "talare": [a.get("talare") for a in speeches[:10]], "ljud": audio})
    video = next((str(a.get("video_url")).split("#")[0] for a in speeches if a.get("video_url")), None) \
        or next((a.get("parent_ardome_id") for a in speeches if a.get("parent_ardome_id")), None)
    return compact({
        "debattdag": date_only(row.get("debattdag")),
        "debattsekunder": to_int(row.get("debattsekunder")) or None,
        "beslutsdag": date_only(row.get("beslutsdag")),
        "anforanden": [{"nummer": a.get("anf_nummer"), "talare": a.get("talare"), "parti": a.get("parti"),
                        "klockslag": a.get("anf_klockslag"), "sekunder": to_int(a.get("anf_sekunder"))} for a in speeches[:300]],
        "ljud": audio, "video_id": video})


def fetch_debatt(dok_id: str) -> Optional[Dict[str, Any]]:
    """Debate block for one document: a single dokumentlista request (sok=<dok_id>); None when nothing comes back."""
    try:
        lst = get_list("dokumentlista/", {"sok": dok_id, "sz": 5}, "dokumentlista")
    except RiksdagError as error:
        if error.typ == "natverk":
            raise
        return None
    row = next((d for d in as_array(lst.get("dokument")) if str(d.get("dok_id")).casefold() == dok_id.casefold()), None)
    return debate_from_row(row) if row else None


# ---------------------------------------------------------------------------
# dagordning (historical chamber agendas, XML only)
# ---------------------------------------------------------------------------


def parse_dagordning(xml_text: str) -> List[Dict[str, Any]]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as error:
        raise RiksdagError("kalla", "Dagordningen gick inte att tolka som XML: %s" % error, SOURCE_HINT)
    handled = {"tidpunkt", "rubrik", "dokumentlista", "uppskattadtalartidtotalt"}
    groups = []
    for act in root.iter("aktivitet"):
        for grp in act.findall("aktivitetgrupp"):
            items = []
            for d in grp.findall("dokumentlista/dokument"):
                def t(tag: str, node: Any = d) -> str:
                    return (node.findtext(tag) or "").strip()
                items.append(compact({
                    "dok_id": t("dok_id"), "vot_dok_id": t("vot_dok_id"), "typ": t("typ"), "rm": t("rm"),
                    "beteckning": t("beteckning"), "titel": t("titel"), "organ": t("organ"), "organnamn": t("organnamn"),
                    "rubrik": t("sammantradesrubrik"),
                    "antal_reservationer": to_int(t("antalreservationer"), -1) if t("antalreservationer") else None,
                    "antal_motioner": to_int(t("antalmotioner"), -1) if t("antalmotioner") else None,
                    "uppskattad_talartid": t("uppskattadtalartid"),
                    "behandlade_dokument": [{"dok_id": t("dok_id", b), "typ": t("typ", b), "rm": t("rm", b),
                                             "beteckning": t("beteckning", b), "titel": t("titel", b)}
                                            for b in d.findall("behandladedokument/dokument")],
                }))
            other = {child.tag: (child.text or "").strip() for child in grp if child.tag not in handled and (child.text or "").strip()}
            groups.append(compact({
                "datum": (act.findtext("datum") or "").strip(), "tid": (grp.findtext("tidpunkt") or "").strip(),
                "rubrik": (grp.findtext("rubrik") or "").strip(),
                "uppskattad_talartid_totalt": (grp.findtext("uppskattadtalartidtotalt") or "").strip(),
                "ovrigt": other, "punkter": items}))
    return groups


def dagordning(datum: str, typ: str) -> Dict[str, Any]:
    url = "%s/aktivitetlista/%s/%s" % (BASE, urllib.parse.quote(typ, safe=""), datum)  # XML only: utformat=json gives a server error
    body = http_get(url)
    groups = parse_dagordning(body) if body else []
    out: Dict[str, Any] = {"datum": datum, "typ": typ, "antal_punkter": sum(len(g.get("punkter", [])) for g in groups), "grupper": groups}
    if not groups:
        out["notering"] = "Ingen aktivitet av typen %s hittades för %s (kontrollera att kammaren sammanträdde den dagen)." % (typ, datum)
    return out


# ---------------------------------------------------------------------------
# blockrostning (votes tallied per group of parties)
# ---------------------------------------------------------------------------


def parse_grupper(text: str) -> List[List[str]]:
    groups = []
    for chunk in text.split(";"):
        parties = [p.strip().upper() for p in chunk.split(",") if p.strip()]
        if not parties:
            continue
        for p in parties:
            if p not in PARTIER:
                raise input_error("--grupper: okänt parti %r. Använd S, M, SD, C, V, KD, L, MP." % p)
        groups.append(parties)
    flat = [p for group in groups for p in group]
    doubles = sorted({p for p in flat if flat.count(p) > 1})
    if doubles:
        raise input_error("--grupper: %s står i mer än en grupp. Varje parti får bara stå i en grupp." % ", ".join(doubles))
    if not 1 <= len(groups) <= 8:
        raise input_error('--grupper ska ha 1–8 grupper åtskilda av ; med partier åtskilda av komma, t.ex. "S,V,MP;M,KD,L,SD".')
    return groups


def blockrostning(rm: str, beteckning: str, grupper: List[List[str]], punkt: Optional[str] = None) -> Dict[str, Any]:
    params: Dict[str, Any] = {"rm": rm_param(rm), "bet": beteckning, "punkt": punkt}
    for number, parties in enumerate(grupper, 1):
        params["grupp%d" % number] = ",".join(parties)
    lst = get_list("voteringlistagrupp/", params, "voteringlista")
    votes = []
    for row in as_array(lst.get("votering")):
        votes.append({
            "votering_id": row.get("votering_id"), "forslagspunkt": row.get("forslagspunkt"), "avser": row.get("avser"),
            "totalt": tally_from_group(row),
            "grupper": [dict([("grupp", ", ".join(parties))] + list(tally_from_group(
                {k.split("-", 1)[1]: v for k, v in row.items() if k.startswith("Grupp%d-" % number)}).items()))
                for number, parties in enumerate(grupper, 1)],
        })
    return {"rm": normalize_riksmote(rm), "beteckning": beteckning, "grupper": [", ".join(g) for g in grupper], "voteringar": votes}


# ---------------------------------------------------------------------------
# Kalender helpers, referens --live, ledamot contact details
# ---------------------------------------------------------------------------

# Calendar activity code -> category name used in CATEGORIES (the API ignores akt when org is also given).
AKT_CATEGORY = {
    "vo": "votering", "ap": "arbetsplenum", "ip": "interpellationsdebatt", "fs": "frågestund", "pd": "partiledardebatt",
    "bu": "budgetdebatt", "dv": "debatt med anledning av vårpropositionen", "ud": "utrikespolitisk debatt",
    "ar": "återrapportering", "at": "avtackning", "av": "avslutning", "bp": "bordläggningsplenum", "rf": "regeringsförklaring",
    "ro": "riksmötets öppnande", "up": "upprop", "va": "val", "zz": "övrigt", "ou": "ou", "pk": "pk", "se": "se",
    "ss": "ss", "st": "st", "vi": "vi",
}


def referens_live() -> Dict[str, Any]:
    """Authoritative code lists straight from the API (sv/koder)."""
    def codes(kind: str) -> Any:
        data = fetch_json(build_url("sv/koder/", {"typ": kind}))
        if not isinstance(data, dict):
            raise RiksdagError("kalla", "Kodlistan %s gick inte att hämta." % kind, SOURCE_HINT, build_url("sv/koder/", {"typ": kind}))
        return data
    doktyp = as_array(dig(codes("doktyp"), "typer", "typ"))
    organ = as_array(dig(codes("organ"), "organ", "organ"))
    roll = as_array(dig(codes("roll"), "roller", "roll"))
    riksmote = as_array(dig(codes("riksmote"), "riksmoten", "riksmote"))
    return {
        "doktyper": [compact({"typ": d.get("typ"), "doktyp": d.get("doktyp"), "subtyp": d.get("subtyp"), "namn": d.get("namn"),
                              "pluralnamn": d.get("pluralnamn"), "grupp": d.get("grupp")}) for d in doktyp],
        "organ": [compact({"kod": o.get("kod"), "namn": o.get("namn"), "typ": o.get("typ")}) for o in organ],
        "roller": [{"kod": r_.get("kod"), "namn": r_.get("namn")} for r_ in roll],
        "riksmoten": [x.get("riksmote") for x in riksmote],
    }


def person_details(person: Dict[str, Any]) -> Dict[str, Any]:
    """Split personuppgift into biografi, kontakt (e-post, telefon, titlar) and kandiderar_i_nasta_val."""
    biografi: Dict[str, str] = {}
    kontakt: Dict[str, Any] = {}
    candidate = None
    for item in as_array(dig(person, "personuppgift", "uppgift")):
        kind, kod = str(item.get("typ") or ""), str(item.get("kod") or "")
        values = [str(v) for v in as_array(item.get("uppgift")) if v]
        if kind == "bilder" or not values:
            continue
        if kind == "biografi":
            biografi[kod] = " ".join(values)
        elif kind == "val":
            if kod == "KandiderarINastaVal":
                candidate = values[0].strip().lower() == "true"
        else:
            low = (kind + " " + kod).lower()
            if "eadress" in low or "e-post" in low or "epost" in low:
                kontakt["e_post"] = values[0].replace("[på]", "@")
            elif "telefon" in low or "tfn" in low:
                kontakt["telefon"] = values[0] if len(values) == 1 else values
            elif "titel" in low:
                kontakt["titlar"] = values
            else:
                kontakt[slug(kod or kind, 40).replace("-", "_") or "ovrigt"] = values[0].replace("[på]", "@") if len(values) == 1 else values
    return {"biografi": biografi, "kontakt": kontakt, "kandiderar_i_nasta_val": candidate}


# ---------------------------------------------------------------------------
# Referens och partiöversikt
# ---------------------------------------------------------------------------


def referens(live: bool = False) -> Dict[str, Any]:
    if live:
        return {"idag": today(), "aktuellt_riksmote": riksmote_for(), "kalla": "sv/koder (data.riksdagen.se)", **referens_live()}
    return {
        "idag": today(),
        "aktuellt_riksmote": riksmote_for(),
        "riksdagen": {
            "dokumenttyper": DOKUMENTTYPER,
            "utskott": UTSKOTT,
            "partier": PARTIER,
            "kalender_organ": KALENDER_ORGAN,
            "kalender_aktiviteter": KALENDER_AKTIVITETER,
            "historiska_organ": HISTORISKA_ORGAN,
            "notering_rm": "sou, ds, dir, sfs, rir, komm och vpnbeslut använder kalenderår som rm (t.ex. 2026), övriga riksmöte (2025/26).",
            "notering_dataset": "Datasettyperna Sagtochgjort, kom (EU-förslag), Riksdagens diarium och Skriftliga frågor finns bara som bulkdataset (`dataset`).",
        },
        "kommandon": {
            "hamta": "Ladda ner ett dokuments bilagor (PDF), text, html eller json till en mapp: hamta DOK_ID [--ut MAPP] [--vad bilagor,text,html,json] [--max-mb 100]",
            "ledamot --bild": "Ladda ner en ledamots porträtt: ledamot ID --bild [--storlek 80|192|max] [--ut MAPP]",
            "sok-ledamoter --bilder": "Ladda ner porträtt för alla listade ledamöter: --bilder --ut MAPP",
            "dataset": "Lista riksdagens bulkdataset (zip med csv/json/xml/sql): dataset [--sok TEXT] [--typ …] [--format …] [--rm …]",
            "hamta-dataset": "Ladda ner (och packa upp) ett dataset: hamta-dataset URL_ELLER_FILNAMN [--ut MAPP] [--max-mb 500] [--packa-upp]",
            "--spara FIL": "Spara resultatet som .json eller .csv (listkommandon) – stdout visar bara en sammanfattning",
            "--alla": "Hämta alla sidor (sok-dokument, sok-anforanden, nytt); kräver --spara; --max-traffar N (standard 2000)",
            "dagordning": "Kammarens dagordning ett visst datum, även äldre än kalendern: dagordning ÅÅÅÅ-MM-DD [--typ arbetsplenum|votering|interpellationsdebatt]",
            "blockrostning": "Röster per grupp av partier: blockrostning --rm 2024/25 --beteckning FiU1 --grupper \"S,V,MP;M,KD,L,SD\"",
            "referens --live": "Hämta auktoritativa kodlistor (dokumenttyper, organ, roller, riksmöten) direkt från API:et",
            "utskott": "Överblick över ett utskott (ledamöter, betänkanden, kommande möten, senaste dokument): utskott MJU [--rm] [--antal]",
            "nytt": "Allt som publicerats sedan ett datum (bevakning): nytt [--sedan ÅÅÅÅ-MM-DD | --dagar 7] [--utskott KOD] [--doktyp …]",
        },
    }


def partioversikt(sok: str, rm: Optional[str], doktyp: List[str], antal_per_parti: int) -> Dict[str, Any]:
    """One document search per riksdag party, run in a small thread pool."""

    def one(party: str) -> Dict[str, Any]:
        try:
            result = search_dokument({"sok": sok, "doktyp": doktyp, "rm": rm, "parti": party,
                                      "sortering": "relevans", "antal": antal_per_parti})
        except RiksdagError as error:
            if error.typ == "natverk":
                raise
            return error.to_dict()
        return {"traffar": result.get("traffar", 0), "dokument": result.get("dokument", [])}

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, RIKSDAGSPARTIER))
    out: Dict[str, Any] = {"sok": sok}
    if rm:
        out["rm"] = normalize_riksmote(rm)
    out["doktyp"] = doktyp
    out["partier"] = dict(zip(RIKSDAGSPARTIER, results))
    return out


# ---------------------------------------------------------------------------
# Input validation (mirrors the Zod schemas of the MCP tools)
# ---------------------------------------------------------------------------

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def v_datum(text: str) -> str:
    value = text.strip()
    try:
        if not _DATE.match(value):
            raise ValueError
        date(int(value[:4]), int(value[5:7]), int(value[8:]))
    except ValueError:
        raise argparse.ArgumentTypeError("Datum ska anges som ÅÅÅÅ-MM-DD (fick %r)" % text)
    return value


def v_riksmote(text: str) -> str:
    if not RM_PATTERN.match(text.strip()):
        raise argparse.ArgumentTypeError('Riksmöte anges som t.ex. 2025/26 (fick %r)' % text)
    return normalize_riksmote(text)


def v_rm_multi(text: str) -> str:
    """One or several (comma-separated) riksmöten (ÅÅÅÅ/ÅÅ) or calendar years (ÅÅÅÅ)."""
    parts = [x.strip() for x in text.split(",") if x.strip()]
    if not parts or len(parts) > 10:
        raise argparse.ArgumentTypeError("Ange 1–10 riksmöten, t.ex. 2025/26 eller 2024/25,2025/26")
    for part in parts:
        if not (RM_PATTERN.match(part) or re.fullmatch(r"\d{4}", part)):
            raise argparse.ArgumentTypeError("Riksmöte anges som 2025/26 (eller kalenderår 2026 för sou, ds, dir, sfs, rir, komm, vpnbeslut); fick %r" % part)
    return ",".join(normalize_riksmote(x) for x in parts)


def v_partier(text: str) -> str:
    """One or several (comma-separated) party codes."""
    return ",".join(v_parti(x) for x in text.split(",") if x.strip())


def v_parti(text: str) -> str:
    value = text.strip().upper()
    if value not in PARTIER:
        raise argparse.ArgumentTypeError("Okänd partibeteckning %r. Använd S, M, SD, C, V, KD, L eller MP (eller - för partilös)." % text)
    return value


def v_int(low: int, high: Optional[int] = None):
    def check(text: str) -> int:
        try:
            number = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError("Ska vara ett heltal (fick %r)" % text)
        if number < low or (high is not None and number > high):
            raise argparse.ArgumentTypeError(
                "Ska vara minst %d%s (fick %d)" % (low, " och högst %d" % high if high is not None else "", number))
        return number
    return check


def v_str(max_len: int, min_len: int = 1):
    def check(text: str) -> str:
        value = text.strip()
        if len(value) < min_len or len(value) > max_len:
            raise argparse.ArgumentTypeError("Ska vara %d–%d tecken (fick %d)" % (min_len, max_len, len(value)))
        return value
    return check


def split_codes(values: Optional[List[str]], flag: str, max_items: int, max_len: int) -> Optional[List[str]]:
    """Flatten repeated and comma-separated option values into one list of codes."""
    if not values:
        return None
    codes = [code.strip() for value in values for code in value.split(",") if code.strip()]
    if len(codes) > max_items:
        raise input_error("%s accepterar högst %d värden (fick %d)." % (flag, max_items, len(codes)))
    for code in codes:
        if len(code) > max_len:
            raise input_error("%s: värdet %r är längre än %d tecken." % (flag, code, max_len))
    return codes or None


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def emit(obj: Any) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.flush()


class Parser(argparse.ArgumentParser):
    """ArgumentParser that reports usage errors as JSON (typ "indata", exit code 2)."""

    def error(self, message: str):  # type: ignore[override]
        emit(RiksdagError("indata", message, "Kör `python3 %s --help` för att se giltiga argument." % self.prog).to_dict())
        sys.exit(EXIT_CODES["indata"])


SHORT_HELP = {
    "sok-dokument": "Sök motioner, propositioner, betänkanden, protokoll m.m. (ger dok_id)",
    "dokument": "Hämta ett dokument: text, yrkanden, beslut, votering_id, bilagor",
    "sok-ledamoter": "Sök ledamöter på namn, parti, valkrets eller utskott (ger intressent_id)",
    "ledamot": "Hämta en ledamots profil och uppdrag",
    "sok-anforanden": "Lista anföranden i kammaren (rubriker, inte text)",
    "anforande": "Hämta texten till ett anförande",
    "sok-voteringar": "Sök röster i voteringar, enskilt eller summerat (ger votering_id)",
    "votering": "Hämta resultat och partiernas röster i en votering",
    "kalender": "Kommande händelser: debatter, voteringar, utskottsmöten",
    "referens": "Koder (dokumenttyper, utskott, partier), dagens datum och aktuellt riksmöte",
    "partioversikt": "Vad föreslår de åtta partierna om ett ämne? Ett sök per parti i ett anrop",
    "dagordning": "Kammarens dagordning ett visst datum (även äldre än kalendern)",
    "blockrostning": "Röster per grupp av partier (block) i varje votering i ett betänkande",
    "hamta": "Ladda ner ett dokuments bilagor (PDF), text, html eller json till en mapp",
    "dataset": "Lista bulkdataset (zip med csv/json/xml/sql) ur datasetkatalogen",
    "hamta-dataset": "Ladda ner (och packa upp) ett bulkdataset",
    "utskott": "Överblick över ett utskott: ledamöter, betänkanden, kommande möten, dokument",
    "nytt": "Allt som publicerats sedan ett datum (daglig bevakning)",
}


def _sub(subparsers: Any, name: str, summary: str, epilog: str = "") -> argparse.ArgumentParser:
    sub = subparsers.add_parser(
        name, help=SHORT_HELP[name], description=summary, epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False, add_help=False)
    sub.add_argument("-h", "--help", action="help", help="Visa den här hjälpen.")
    return sub


def add_ut(p: argparse.ArgumentParser) -> None:
    p.add_argument("--ut", metavar="MAPP", help="Mapp att spara filer i (skapas vid behov). Standard: ./riksdag-regering-underlag/riksdagen/ "
                   "relativt aktuell katalog. I Claudes chatt-sandbox: ange den mapp som användaren kan se.")


def add_spara(p: argparse.ArgumentParser) -> None:
    p.add_argument("--spara", metavar="FIL", help="Spara resultatet i en fil i stället för att skriva ut det: .json (hela resultatet) eller "
                   ".csv (huvudlistan som rader, UTF-8 med BOM för Excel). Stdout visar en sammanfattning: sparad, format, rader, kolumner, forhandsvisning.")


def add_alla(p: argparse.ArgumentParser) -> None:
    p.add_argument("--alla", action="store_true", help="Hämta alla sidor (200 per sida) upp till --max-traffar. Kräver --spara så att listan inte fyller kontexten.")
    p.add_argument("--max-traffar", type=v_int(1, 10000), default=2000, help="Tak för antal rader med --alla, 1–10000, standard 2000.")


def run_list(a: argparse.Namespace, fn: Any, key: str, query: Dict[str, Any]) -> Dict[str, Any]:
    """Run a list command once, or over every page when --alla is given (which requires --spara)."""
    if not a.alla:
        return fn(query)
    if not a.spara:
        raise input_error("--alla hämtar många rader och kräver --spara FIL (.json eller .csv).")
    if fn is nytt:
        return fn(dict(query, alla=True, max_traffar=a.max_traffar))
    return fetch_all(fn, query, key, a.max_traffar)


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(
        prog="riksdagen.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
        add_help=False,
        description=(
            "Hämtar öppna data från Sveriges riksdag (data.riksdagen.se): dokument (motioner, propositioner, betänkanden m.m.), "
            "ledamöter, anföranden, voteringar och kalender.\n\n"
            "Varje kommando skriver exakt ett JSON-dokument till stdout. Vid fel skrivs {\"fel\": {typ, meddelande, atgard, url}} "
            "och skriptet avslutas med kod 2 (indata), 3 (saknas), 4 (natverk) eller 5 (kalla).\n\n"
            "Typiskt arbetsflöde:\n"
            "  sok-dokument --sok kärnkraft --doktyp mot --parti M   -> dok_id\n"
            "  dokument HD0239                                       -> text, yrkanden, beslut, votering_id\n"
            "  sok-voteringar --rm 2024/25 --beteckning FiU1 --gruppering votering_id -> votering_id\n"
            "  votering F465E9EE-4AF1-4AFD-A5B4-4ED263B53F89         -> hur varje parti röstade\n"
            "  partioversikt --sok kärnkraft                         -> vad varje parti föreslår, i ett anrop\n"
            "Koder (dokumenttyper, utskott, partier, kalenderkoder) och dagens datum: `referens`."
        ),
        epilog="Kör `riksdagen.py <kommando> --help` för alla flaggor till ett kommando.",
    )
    parser.add_argument("-h", "--help", action="help", help="Visa den här hjälpen.")
    parser.add_argument("--version", action="version", version="riksdagen.py " + VERSION, help="Visa version.")
    sub = parser.add_subparsers(dest="kommando", required=True, metavar="KOMMANDO", parser_class=Parser, title="kommandon")

    # -- sok-dokument
    p = _sub(sub, "sok-dokument",
             "Sök bland riksdagens dokument: motioner, propositioner, betänkanden, interpellationer, skriftliga frågor och svar, "
             "protokoll, SOU, lagar (SFS) m.m. Kombinera fritext (--sok) med filter. Utan --sok listas de senaste dokumenten som "
             "matchar filtren. Svaret innehåller dok_id som används i `dokument` för fulltext, beslut och voteringar.",
             "Exempel:\n"
             "  Motioner om kärnkraft från M:   sok-dokument --sok kärnkraft --doktyp mot --parti M --antal 5\n"
             "  Vad som sagts i kammaren:       sok-dokument --sok \"ISK skatt\" --doktyp prot\n"
             "  Motion 2025/26:39:              sok-dokument --doktyp mot --rm 2025/26 --nummer 39\n"
             "  Betänkande FiU1:                sok-dokument --doktyp bet --rm 2025/26 --beteckning FiU1\n"
             "  Vad en person sagt:             sok-dokument --talare Kristersson --rm 2024/25 --antal 3\n"
             "  Exakt fras + facetter:          sok-dokument --sok \"ISK skatt\" --exakt --facetter --antal 1\n"
             "  Kalenderårsdokument:            sok-dokument --doktyp sou --rm 2026 --antal 2")
    p.add_argument("--sok", type=v_str(200), help="Fritext som söks i titel och innehåll, t.ex. kärnkraft eller \"ISK skatt\".")
    p.add_argument("--doktyp", action="append", metavar="TYP",
                   help="En eller flera dokumenttyper, kommaseparerade eller upprepade (--doktyp mot,prop): mot (motion), prop (proposition), "
                        "bet (betänkande), ip (interpellation), fr (skriftlig fråga), frs (svar på skriftlig fråga), prot (protokoll), "
                        "rskr, sou, ds, dir, fpm, sfs, rir. Fler koder: `referens`. Max 10.")
    p.add_argument("--subtyp", type=v_str(60), help='Undertyp, t.ex. "skr" (skrivelse, tillsammans med --doktyp prop) eller "Kommittémotion".')
    p.add_argument("--rm", type=v_rm_multi, help="Riksmöte, t.ex. 2025/26; flera med komma (2024/25,2025/26). Ett riksmöte löper från september till september. "
                   "Obs: sou, ds, dir, sfs, rir, komm och vpnbeslut använder kalenderår (--rm 2026), inte 2025/26 – annars blir det 0 träffar.")
    p.add_argument("--utskott", type=v_str(10), help="Utskott som behandlar dokumentet, t.ex. FiU, SoU, UbU, JuU.")
    p.add_argument("--beteckning", type=v_str(20), help='Betänkandebeteckning, t.ex. "FiU1" (kombinera med --rm).')
    p.add_argument("--nummer", type=v_str(10), help='Dokumentnummer inom riksmötet, t.ex. "39" för motion 2025/26:39.')
    p.add_argument("--parti", type=v_partier, help="Partibeteckning: S, M, SD, C, V, KD, L eller MP; flera med komma (S,M).")
    p.add_argument("--talare", type=v_str(80), help="Talarens namn (t.ex. Kristersson): dokument där personen talar, t.ex. protokoll och debatter.")
    p.add_argument("--exakt", action="store_true", help="Exakt frassökning: orden i --sok ska förekomma i just den ordningen (t.ex. \"ISK skatt\" ger färre, mer precisa träffar).")
    p.add_argument("--webbtv", action="store_true", help="Bara dokument med webb-tv/debatt. Raderna får debatt{debattsekunder, antal_anforanden, talare, ljud}. Ljud är bara en länk, inget hämtas.")
    p.add_argument("--uppdaterad-sedan", type=v_datum, metavar="ÅÅÅÅ-MM-DD", help="Dokument som skapats eller ändrats (systemdatum) från och med datumet. Skiljer sig från --from som gäller dokumentets eget datum.")
    p.add_argument("--facetter", action="store_true", help="Lägg till facetter: antal träffar per dokumenttyp och avdelning (utöver listan).")
    p.add_argument("--intressent-id", type=v_str(40), help="Ledamotens id (från `sok-ledamoter`) för dokument som ledamoten står bakom.")
    p.add_argument("--from", dest="from_", type=v_datum, metavar="ÅÅÅÅ-MM-DD", help="Tidigaste datum.")
    p.add_argument("--tom", type=v_datum, metavar="ÅÅÅÅ-MM-DD", help="Senaste datum.")
    p.add_argument("--sortering", choices=["relevans", "datum", "systemdatum", "beslutsdag", "debattdag", "publiceringsdatum", "beteckning"],
                   help="Standard: relevans när --sok anges, annars datum.")
    p.add_argument("--ordning", choices=["fallande", "stigande"], help="Standard: fallande (nyast/mest relevant först).")
    p.add_argument("--sida", type=v_int(1, 500), help="Sidnummer, börjar på 1. Svaret anger nasta_sida.")
    p.add_argument("--antal", type=v_int(1, 200), help="Träffar per sida, 1–200, standard 20.")
    add_alla(p)
    add_spara(p)
    p.set_defaults(run=lambda a: run_list(a, search_dokument, "dokument", {
        "sok": a.sok, "doktyp": split_codes(a.doktyp, "--doktyp", 10, 20), "subtyp": a.subtyp, "rm": a.rm,
        "utskott": a.utskott, "beteckning": a.beteckning, "nummer": a.nummer, "parti": a.parti,
        "intressent_id": a.intressent_id, "from": a.from_, "tom": a.tom, "sortering": a.sortering,
        "ordning": a.ordning, "sida": a.sida, "antal": a.antal, "talare": a.talare, "exakt": a.exakt,
        "webbtv": a.webbtv, "uppdaterad_sedan": a.uppdaterad_sedan, "facetter": a.facetter}))

    # -- dokument
    p = _sub(sub, "dokument",
             "Hämta ett riksdagsdokument med metadata, text och ärendeinformation: undertecknare, motionsyrkanden med utskottets och "
             "kammarens beslut, utskottets förslagspunkter med votering_id (använd i `votering`), reservationer, aktiviteter, bilagor (PDF) "
             "och relaterade dokument. Långa texter levereras i delar: finns text.next_offset i svaret, skicka det som --offset för att läsa vidare.",
             "Exempel:\n  dokument HD0239\n  dokument HC01FiU1 --utan-text\n  dokument HC01FiU1 --offset 8000 --max-tecken 20000")
    p.add_argument("dok_id", type=v_str(40, 3), metavar="DOK_ID", help='Dokumentets id från `sok-dokument`, t.ex. "HD024126" eller "HC01FiU1".')
    p.add_argument("--utan-text", action="store_true", help="Enbart metadata och beslut, ingen text.")
    p.add_argument("--offset", type=v_int(0), default=0, help="Teckenposition att börja läsa texten från. Standard 0.")
    p.add_argument("--max-tecken", type=v_int(500, 50000), default=8000, help="Max antal tecken text per anrop, 500–50000. Standard 8000.")
    p.add_argument("--utan-debatt", action="store_true", help="Hoppa över det extra anropet som hämtar debattdata (debatt: dag, längd, talare, ljudlänk, video_id).")
    p.set_defaults(run=lambda a: get_dokument(a.dok_id, not a.utan_text, a.offset, a.max_tecken, not a.utan_debatt))

    # -- sok-ledamoter
    p = _sub(sub, "sok-ledamoter",
             "Sök riksdagsledamöter på namn, parti, valkrets eller utskott. Visar som standard de 349 ledamöter som tjänstgör i kammaren just nu. "
             "Statsråd (som är lediga från sin plats) och tidigare ledamöter kommer med när --inkludera-tidigare anges; vid namnsökning utan träff "
             "utökas sökningen automatiskt. Svaret ger intressent_id som används i `ledamot`, `sok-anforanden`, `sok-voteringar` och `sok-dokument`.",
             "Exempel:\n  sok-ledamoter --namn \"Magdalena Andersson\"\n  sok-ledamoter --parti KD --utskott FiU\n  sok-ledamoter --valkrets \"Skåne läns södra\" --antal 20")
    p.add_argument("--namn", type=v_str(80), help='Hela eller delar av namnet, t.ex. "Magdalena Andersson" eller "Kristersson".')
    p.add_argument("--parti", type=v_parti, help="Partibeteckning: S, M, SD, C, V, KD, L eller MP.")
    p.add_argument("--valkrets", type=v_str(60), help='Valkrets, t.ex. "Stockholms kommun" eller "Skåne läns södra".')
    p.add_argument("--utskott", type=v_str(10), help="Utskott som ledamoten sitter i, t.ex. FiU eller UbU.")
    p.add_argument("--inkludera-tidigare", action="store_true",
                   help="Ta med statsråd och tidigare ledamöter. Kräver ytterligare ett filter (--namn, --parti, --valkrets eller --utskott).")
    p.add_argument("--fodelsear", type=v_int(1850, 2100), help="Födelseår (ÅÅÅÅ).")
    p.add_argument("--kon", choices=["kvinna", "man"], help="Kön.")
    p.add_argument("--sortera", choices=["namn", "fodelsear", "parti", "valkrets"], help="Sortering av listan. Standard namn.")
    p.add_argument("--statistik", choices=["parti", "valkrets", "kon", "fodelsear"],
                   help="Returnera antal ledamöter per grupp (statistik) i stället för listan; respekterar övriga filter.")
    p.add_argument("--antal", type=v_int(1, 400), help="Max antal ledamöter i svaret, 1–400, standard 50.")
    add_ut(p)
    p.add_argument("--bilder", action="store_true", help="Ladda ner porträtt för de listade ledamöterna (högst --antal) till --ut. Svaret får bild_fil per ledamot.")
    p.add_argument("--storlek", choices=["80", "192", "max"], default="max", help="Porträttstorlek med --bilder. Standard max.")
    add_spara(p)
    p.set_defaults(run=lambda a: search_ledamoter(dict({
        "namn": a.namn, "parti": a.parti, "valkrets": a.valkrets, "utskott": a.utskott,
        "inkludera_tidigare": a.inkludera_tidigare, "antal": a.antal}, bilder=a.bilder, storlek=a.storlek, ut=a.ut, fodelsear=a.fodelsear, kon=a.kon,
                                                      sortera=a.sortera, statistik=a.statistik)))

    # -- ledamot
    p = _sub(sub, "ledamot",
             "Hämta en ledamots profil: parti, valkrets, status, biografi (utbildning, anställningar, tidigare uppdrag) och uppdrag i riksdag, "
             "utskott och regering. Visar pågående uppdrag som standard.",
             "Exempel:\n  ledamot 0218878014918\n  ledamot 0218878014918 --alla-uppdrag")
    p.add_argument("intressent_id", type=v_str(40, 5), metavar="INTRESSENT_ID", help='Ledamotens id från `sok-ledamoter`, t.ex. "0218878014918".')
    p.add_argument("--alla-uppdrag", action="store_true", help="Ta med avslutade uppdrag. Standard: bara pågående.")
    p.add_argument("--bild", action="store_true", help="Ladda ner ledamotens porträtt. Svaret får bild_fil (sökvägen) och bild (typ, storlek, källa).")
    p.add_argument("--storlek", choices=["80", "192", "max"], default="max", help="Porträttstorlek med --bild. Standard max.")
    add_ut(p)
    p.set_defaults(run=lambda a: get_ledamot(a.intressent_id, a.alla_uppdrag, {"storlek": a.storlek, "ut": a.ut} if a.bild else None))

    # -- sok-anforanden
    p = _sub(sub, "sok-anforanden",
             "Lista anföranden (tal) i riksdagens kammare, nyast först, filtrerat på riksmöte, parti eller talare. Svaret ger rubriken för "
             "debatten men inte själva texten – hämta den med `anforande`. Riksdagens API stöder inte fritextsökning i anföranden: för att hitta "
             "debatter om ett ämne, sök protokoll med `sok-dokument --sok \"…\" --doktyp prot` eller filtrera här på talare och läs rubrikerna.",
             "Exempel:\n  sok-anforanden --rm 2025/26 --parti MP --exkludera-repliker --antal 10\n  sok-anforanden --intressent-id 0218878014918")
    p.add_argument("--rm", type=v_riksmote, help="Riksmöte, t.ex. 2025/26.")
    p.add_argument("--parti", type=v_parti, help="Partibeteckning: S, M, SD, C, V, KD, L eller MP.")
    p.add_argument("--intressent-id", type=v_str(40), help="Talarens id från `sok-ledamoter`.")
    p.add_argument("--exkludera-repliker", action="store_true", help="Visa bara huvudanföranden, inte repliker. Standard: båda.")
    p.add_argument("--bara-repliker", action="store_true", help="Visa bara repliker.")
    p.add_argument("--efter", type=v_datum, metavar="ÅÅÅÅ-MM-DD", help="Bara anföranden hållna efter (inte på) det här datumet.")
    p.add_argument("--sida", type=v_int(1, 500), help="Sidnummer, börjar på 1.")
    p.add_argument("--antal", type=v_int(1, 200), help="Anföranden per sida, 1–200, standard 20.")
    add_alla(p)
    add_spara(p)
    p.set_defaults(run=lambda a: run_list(a, search_anforanden, "anforanden", {
        "rm": a.rm, "parti": a.parti, "intressent_id": a.intressent_id, "exkludera_repliker": a.exkludera_repliker,
        "sida": a.sida, "antal": a.antal,
        "bara_repliker": a.bara_repliker, "efter": a.efter}))

    # -- anforande
    p = _sub(sub, "anforande",
             "Hämta hela texten till ett anförande i kammaren. Använd dok_id och anforande_nummer från `sok-anforanden`.",
             "Exempel:\n  anforande HD09157 121")
    p.add_argument("dok_id", type=v_str(40, 3), metavar="DOK_ID", help='Protokollets id, t.ex. "HD09157".')
    p.add_argument("nummer", type=v_int(1, 999999), metavar="NUMMER", help="Anförandets nummer i protokollet, t.ex. 121.")
    p.set_defaults(run=lambda a: get_anforande(a.dok_id, a.nummer))

    # -- sok-voteringar
    p = _sub(sub, "sok-voteringar",
             "Sök i riksdagens voteringsdata. Varje rad är en ledamots röst i en votering. Använd --gruppering för summerade röster "
             "(ja/nej/avstår/frånvarande) i stället för enskilda röster. Ange alltid --rm eller ett annat filter – utan filter blir svaret godtyckligt.",
             "Exempel:\n"
             "  Alla voteringar för ett betänkande:  sok-voteringar --rm 2024/25 --beteckning FiU1 --gruppering votering_id\n"
             "  Partiernas röster i ett ärende:      sok-voteringar --rm 2024/25 --beteckning FiU1 --punkt 1 --gruppering parti\n"
             "  Hur en ledamot röstat:               sok-voteringar --intressent-id 0218878014918 --rm 2024/25 --antal 20\n"
             "  Gå vidare med votering_id:           votering <votering_id>")
    p.add_argument("--rm", type=v_rm_multi, help="Riksmöte, t.ex. 2025/26; flera med komma (2024/25,2025/26).")
    p.add_argument("--beteckning", type=v_str(20), help='Betänkandets beteckning, t.ex. "FiU1" eller "SoU12".')
    p.add_argument("--punkt", type=v_str(5), help='Förslagspunkt i betänkandet, t.ex. "1".')
    p.add_argument("--parti", type=v_parti, help="Partibeteckning: S, M, SD, C, V, KD, L eller MP.")
    p.add_argument("--valkrets", type=v_str(60), help='Valkrets, t.ex. "Stockholms kommun".')
    p.add_argument("--intressent-id", type=v_str(40), help="Ledamotens id från `sok-ledamoter`.")
    p.add_argument("--rost", choices=["Ja", "Nej", "Avstår", "Frånvarande"], help="Visa bara röster av den här typen.")
    p.add_argument("--gruppering", choices=["votering_id", "parti", "valkrets", "namn", "iid", "bet", "rm"],
                   help="Summera rösterna per votering, parti, valkrets, ledamot (namn eller iid = intressent_id), betänkande (bet) eller riksmöte.")
    p.add_argument("--antal", type=v_int(1, 1000), help="Max antal rader, 1–1000. Standard 50 för enskilda röster, 500 vid gruppering.")
    add_spara(p)
    p.set_defaults(run=lambda a: search_voteringar({
        "rm": a.rm, "beteckning": a.beteckning, "punkt": a.punkt, "parti": a.parti, "valkrets": a.valkrets,
        "intressent_id": a.intressent_id, "rost": a.rost, "gruppering": a.gruppering, "antal": a.antal}))

    # -- votering
    p = _sub(sub, "votering",
             "Hämta resultatet av en votering i kammaren: vad den gällde, utfall, totalsiffror och hur varje parti röstade. Använd --ledamoter för "
             "alla 349 ledamöters röster. votering_id fås från `sok-voteringar --gruppering votering_id` eller från utskottsforslag i `dokument`.",
             "Exempel:\n  votering F465E9EE-4AF1-4AFD-A5B4-4ED263B53F89\n  votering F465E9EE-4AF1-4AFD-A5B4-4ED263B53F89 --ledamoter")
    p.add_argument("votering_id", type=v_str(40, 30), metavar="VOTERING_ID", help='Voteringens id (UUID), t.ex. "F465E9EE-4AF1-4AFD-A5B4-4ED263B53F89".')
    p.add_argument("--ledamoter", action="store_true", help="Ta med varje ledamots röst. Standard: bara summering per parti.")
    add_spara(p)
    p.set_defaults(run=lambda a: get_votering(a.votering_id, a.ledamoter))

    # -- kalender
    p = _sub(sub, "kalender",
             "Kommande händelser i riksdagen: debatter, voteringar (beslut), frågestunder, interpellationsdebatter och utskottens sammanträden och "
             "utfrågningar. Visar händelser från och med i dag om inget annat anges. Kalendern innehåller planerade händelser och ungefär en månad "
             "bakåt – äldre händelser finns inte.",
             "Exempel:\n  kalender --antal 10\n  kalender --organ kamm --aktivitet vo --tom 2026-12-31\n  kalender --organ FiU,UbU --from 2026-12-01")
    p.add_argument("--from", dest="from_", type=v_datum, metavar="ÅÅÅÅ-MM-DD", help="Första dag. Standard: i dag.")
    p.add_argument("--tom", type=v_datum, metavar="ÅÅÅÅ-MM-DD", help="Sista dag.")
    p.add_argument("--organ", action="append", metavar="ORGAN",
                   help='Begränsa till kammaren (kamm), EU-nämnden (eun) eller utskott, kommaseparerade eller upprepade, t.ex. FiU,UbU. Standard: alla. '
                        "Obs: kalenderns kod för miljö- och jordbruksutskottet är MjU (MJU accepteras också). CKrU finns.")
    p.add_argument("--aktivitet", action="append", metavar="KOD",
                   help="Typ av händelse, kommaseparerade eller upprepade: vo (beslut/votering), ap (debatt om förslag), fs (frågestund), "
                        "sf (statsministerns frågestund), ip (interpellationsdebatt), pd (partiledardebatt), ou (öppen utfrågning), at, av, bp, up, zz, vi, ss. "
                        "Fler koder: `referens`. Obs: API:et ignorerar --aktivitet när --organ också anges; skriptet filtrerar då själv på kategori (om koderna är kända).")
    p.add_argument("--full", action="store_true", help="Returnera hela beskrivningen i stället för de första 400 tecknen.")
    p.add_argument("--antal", type=v_int(1, 300), help="Max antal händelser, 1–300, standard 50.")
    add_spara(p)
    p.set_defaults(run=lambda a: get_kalender({
        "from": a.from_, "tom": a.tom, "organ": split_codes(a.organ, "--organ", 20, 10),
        "aktivitet": split_codes(a.aktivitet, "--aktivitet", 20, 5), "antal": a.antal, "full": a.full}))

    # -- referens
    p = _sub(sub, "referens",
             "Slå upp koder som de andra kommandona använder: dokumenttyper, utskott, partier, kalenderkoder, samt dagens datum (Europe/Stockholm) "
             "och aktuellt riksmöte. Anropa när du är osäker på en kod eller behöver veta vilket riksmöte som pågår. Gör inga nätverksanrop.",
             "Exempel:\n  referens")
    p.add_argument("--live", action="store_true", help="Hämta auktoritativa kodlistor (dokumenttyper, organ, roller, riksmöten) live från API:et i stället för de inbyggda tabellerna.")
    p.set_defaults(run=lambda a: referens(a.live))

    # -- partioversikt
    p = _sub(sub, "partioversikt",
             "Vad föreslår partierna om ett ämne? Kör `sok-dokument` en gång per riksdagsparti (S, M, SD, C, V, KD, L, MP) och returnerar "
             "{sok, rm, partier: {S: {traffar, dokument: [...]}, ...}}. Standard är motioner (--doktyp mot). Hämta yrkandena i en motion med `dokument DOK_ID`.",
             "Exempel:\n  partioversikt --sok kärnkraft\n  partioversikt --sok \"ISK skatt\" --rm 2025/26 --antal-per-parti 3\n  partioversikt --sok migration --doktyp mot,fr")
    p.add_argument("--sok", type=v_str(200), required=True, help='Ämne att söka efter, t.ex. "kärnkraft".')
    p.add_argument("--rm", type=v_riksmote, help="Riksmöte, t.ex. 2025/26. Utan --rm söks alla riksmöten (mest relevanta först).")
    p.add_argument("--doktyp", action="append", metavar="TYP", help="Dokumenttyp(er), kommaseparerade eller upprepade. Standard: mot (motion).")
    p.add_argument("--antal-per-parti", type=v_int(1, 20), default=5, help="Max antal dokument per parti, 1–20, standard 5.")
    add_spara(p)
    p.set_defaults(run=lambda a: partioversikt(
        a.sok, a.rm, split_codes(a.doktyp, "--doktyp", 10, 20) or ["mot"], a.antal_per_parti))
    # -- hamta
    p = _sub(sub, "hamta",
             "Ladda ner ett dokuments material till en mapp: bilagor (oftast PDF), plain text, HTML eller hela dokumentstatus-JSON. "
             "Standard är --vad bilagor, och om dokumentet saknar bilagor sparas texten i stället. Filer över --max-mb hoppas över "
             "och listas under hoppade_over. Befintliga filer med samma storlek skrivs inte om (fanns_redan). "
             "Svar: {dok_id, titel, mapp, filer:[{fil,typ,byte,kalla}], hoppade_over}.",
             "Exempel:\n  hamta HD022269 --ut ./underlag\n  hamta HC01FiU1 --max-mb 5   (hoppar över den stora PDF:en)\n  hamta HD022269 --vad text,json --ut ./underlag")
    p.add_argument("dok_id", type=v_str(40, 3), metavar="DOK_ID", help="Dokumentets id från `sok-dokument`.")
    add_ut(p)
    p.add_argument("--vad", action="append", metavar="VAD", help="Vad som ska sparas, kommaseparerat: bilagor, text, html, json. Standard: bilagor (text om bilagor saknas).")
    p.add_argument("--max-mb", type=v_int(1, 5000), default=100, help="Största tillåtna filstorlek i MB per fil. Standard 100.")
    p.set_defaults(run=lambda a: hamta(a.dok_id, a.ut, split_codes(a.vad, "--vad", 4, 10), a.max_mb))

    # -- dataset
    p = _sub(sub, "dataset",
             "Lista riksdagens bulkdataset (zip-filer med csv, json, xml, sql, text eller html för t.ex. anföranden, voteringar, motioner "
             "och ledamöter) ur datasetkatalogen. Svaret har namn, typ, beskrivning, period, format, storlek (byte), uppdaterad och url. "
             "Ladda ner med `hamta-dataset`. Dataseten Sagtochgjort, kom (EU-förslag), Riksdagens diarium och Skriftliga frågor finns bara som bulkdataset.",
             "Exempel:\n  dataset --sok votering --format csv\n  dataset --typ anforande --rm 2025/26\n  dataset --sok ledamot")
    p.add_argument("--sok", type=v_str(100), help="Sökord (alla ord måste förekomma i namn, typ, beskrivning eller filnamn).")
    p.add_argument("--typ", action="append", metavar="TYP", help="Datasettyp(er), kommaseparerade, t.ex. anforande, votering, mot, bet, prop.")
    p.add_argument("--format", choices=DATASET_FORMAT, help="Filformat inuti zip-filen.")
    p.add_argument("--rm", type=v_riksmote, help="Riksmöte, t.ex. 2025/26 (matchar datasets med exakt den perioden).")
    p.add_argument("--antal", type=v_int(1, 500), help="Max antal dataset i svaret, 1–500, standard 50.")
    add_spara(p)
    p.set_defaults(run=lambda a: dataset_list({"sok": a.sok, "typ": split_codes(a.typ, "--typ", 20, 40), "format": a.format, "rm": a.rm, "antal": a.antal}))

    # -- hamta-dataset
    p = _sub(sub, "hamta-dataset",
             "Ladda ner ett dataset (zip) från datasetkatalogen. Ange hela adressen (bara data.riksdagen.se) eller filnamnet från `dataset`. "
             "Med --packa-upp packas zip-filen upp i en undermapp (med skydd mot sökvägsattacker; uppackad storlek högst 4 × --max-mb, högst 100000 filer).",
             "Exempel:\n  hamta-dataset anforande-202627.csv.zip --ut ./underlag --packa-upp\n  hamta-dataset /dataset/anforande/anforande-202627.csv.zip --ut ./underlag")
    p.add_argument("mal", metavar="URL_ELLER_NAMN", type=v_str(300), help="Adress på data.riksdagen.se, sökväg som /dataset/… eller filnamn/samling från `dataset`.")
    add_ut(p)
    p.add_argument("--max-mb", type=v_int(1, 5000), default=500, help="Största tillåtna filstorlek i MB. Standard 500.")
    p.add_argument("--packa-upp", action="store_true", help="Packa upp zip-filen i en undermapp.")
    p.add_argument("--format", choices=DATASET_FORMAT, help="Välj format när ett samlingsnamn matchar flera filer.")
    p.set_defaults(run=lambda a: hamta_dataset(a.mal, a.ut, a.max_mb, a.packa_upp, a.format))

    # -- utskott
    p = _sub(sub, "utskott",
             "Överblick över ett utskott i ett anrop: ledamöter med roll (ordförande, vice ordförande, ledamot, suppleant), senaste betänkanden, "
             "kommande kalenderhändelser och senaste motioner och yttranden som hänvisats till utskottet. KOD är t.ex. AU, CU, FiU, FöU, JuU, KU, "
             "KrU, MJU (även MjU), NU, SkU, SfU, SoU, TU, UbU, UU, EUN; versaler/gemener spelar ingen roll. Propositioner, interpellationer och frågor "
             "saknar utskott i API:et. En del som misslyckas blir ett fel-objekt i den delen. --spara stöder bara .json.",
             "Exempel:\n  utskott MJU\n  utskott FiU --rm 2025/26 --antal 20 --spara fiu.json")
    p.add_argument("kod", metavar="KOD", type=v_str(10), help="Utskottskod, t.ex. MJU.")
    p.add_argument("--rm", type=v_riksmote, help="Riksmöte för betänkanden och dokument. Standard: aktuellt riksmöte.")
    p.add_argument("--antal", type=v_int(1, 50), default=10, help="Antal betänkanden, kalenderhändelser och dokument vardera, 1–50, standard 10.")
    add_spara(p)
    p.set_defaults(run=lambda a: utskott(a.kod, a.rm, a.antal))

    # -- nytt
    p = _sub(sub, "nytt",
             "Allt som publicerats i riksdagen sedan ett datum, nyast först – byggsten för daglig bevakning. Svar: {sedan, tom (i dag), traffar, "
             "per_doktyp, dokument, kommande}. Standard är de senaste 7 dagarna och dokumenttyperna prop, bet, mot, ip, fr, frs, rskr, prot; "
             "kommande är de 10 närmaste kalenderhändelserna (för utskottet om --utskott anges, annars kammaren). "
             "Med --alla hämtas alla sidor till --spara.",
             "Exempel:\n  nytt --dagar 3 --doktyp ip,fr\n  nytt --utskott MJU --dagar 30\n  nytt --sedan 2026-12-01 --doktyp mot --parti S --alla --spara nytt.csv")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--sedan", type=v_datum, metavar="ÅÅÅÅ-MM-DD", help="Visa dokument från och med det här datumet.")
    group.add_argument("--dagar", type=v_int(1, 3650), help="Visa dokument från de senaste N dagarna. Standard 7.")
    group.add_argument("--uppdaterad-sedan", type=v_datum, metavar="ÅÅÅÅ-MM-DD",
                       help="Alternativ till --sedan: dokument som skapats eller ändrats (systemdatum) sedan datumet, även äldre dokument som uppdaterats. "
                            "--sedan/--dagar utgår från dokumentets eget datum.")
    p.add_argument("--doktyp", action="append", metavar="TYP", help="Dokumenttyper, kommaseparerade eller upprepade. Standard: prop,bet,mot,ip,fr,frs,rskr,prot.")
    p.add_argument("--utskott", type=v_str(10), help="Utskott, t.ex. MJU (gäller bara dokument som har utskott: bet, mot, yttr).")
    p.add_argument("--parti", type=v_parti, help="Partibeteckning: S, M, SD, C, V, KD, L eller MP.")
    p.add_argument("--intressent-id", type=v_str(40), help="Ledamotens id från `sok-ledamoter`.")
    p.add_argument("--sok", type=v_str(200), help="Fritext att filtrera på.")
    p.add_argument("--antal", type=v_int(1, 100), default=50, help="Max antal dokument, 1–100, standard 50.")
    add_alla(p)
    add_spara(p)
    p.set_defaults(run=lambda a: run_list(a, nytt, "dokument", {
        "sedan": a.sedan, "dagar": a.dagar, "doktyp": split_codes(a.doktyp, "--doktyp", 10, 20), "utskott": a.utskott, "parti": a.parti,
        "intressent_id": a.intressent_id, "sok": a.sok, "antal": a.antal, "uppdaterad_sedan": a.uppdaterad_sedan}))

    # -- dagordning
    p = _sub(sub, "dagordning",
             "Kammarens dagordning ett visst datum, även för datum som är äldre än kalenderns cirka fyra veckor. Punkterna har dok_id, beteckning, "
             "titel, antal reservationer och motioner, uppskattad talartid och vot_dok_id (voteringar). Datum utan sammanträde ger tom lista.",
             "Exempel:\n  dagordning 2026-11-25\n  dagordning 2026-11-11 --typ votering")
    p.add_argument("datum", type=v_datum, metavar="ÅÅÅÅ-MM-DD", help="Dag att visa dagordningen för.")
    p.add_argument("--typ", choices=["arbetsplenum", "votering", "interpellationsdebatt"], default="arbetsplenum",
                   help="Typ av aktivitet: arbetsplenum (debatter), votering eller interpellationsdebatt. Standard arbetsplenum.")
    add_spara(p)
    p.set_defaults(run=lambda a: dagordning(a.datum, a.typ))

    # -- blockrostning
    p = _sub(sub, "blockrostning",
             "Röster per grupp av partier för varje votering i ett betänkande. Varje grupp är en lista partier (summeras ihop), grupper åtskiljs med ;. "
             "Upp till 8 grupper. Svar: per votering totalsiffror och ja/nej/avstår/frånvarande per grupp.",
             "Exempel:\n  blockrostning --rm 2024/25 --beteckning FiU1 --grupper \"S,V,MP;M,KD,L,SD\"\n"
             "  blockrostning --rm 2024/25 --beteckning FiU1 --punkt 1 --grupper \"S;V;MP;C\"")
    p.add_argument("--rm", type=v_riksmote, required=True, help="Riksmöte, t.ex. 2024/25.")
    p.add_argument("--beteckning", type=v_str(20), required=True, help='Betänkandets beteckning, t.ex. "FiU1".')
    p.add_argument("--punkt", type=v_str(5), help="Förslagspunkt i betänkandet.")
    p.add_argument("--grupper", type=v_str(200), required=True, help='Partigrupper, t.ex. "S,V,MP;M,KD,L,SD" (komma inom en grupp, ; mellan grupper).')
    add_spara(p)
    p.set_defaults(run=lambda a: blockrostning(a.rm, a.beteckning, parse_grupper(a.grupper), a.punkt))
    return parser


KNOWN_CODES = (
    ("doktyp", "--doktyp", lambda: {k.lower() for k in DOKUMENTTYPER}),
    ("utskott", "--utskott", lambda: {k.lower() for k in list(UTSKOTT) + list(HISTORISKA_ORGAN)}),
    ("organ", "--organ", lambda: {k.lower() for k in KALENDER_ORGAN}),
    ("aktivitet", "--aktivitet", lambda: {k.lower() for k in KALENDER_AKTIVITETER}),
)


def check_args(args: argparse.Namespace) -> Optional[str]:
    """Reject contradictory arguments; return a note about codes the API will silently answer with nothing."""
    start, end = getattr(args, "from_", None), getattr(args, "tom", None)
    if start and end and start > end:
        raise input_error("--from (%s) är senare än --tom (%s)." % (start, end), "Byt plats på datumen.")
    for flag in ("sedan", "uppdaterad_sedan"):
        value = getattr(args, flag, None)
        if value and value > today():
            raise input_error("--%s (%s) ligger i framtiden." % (flag.replace("_", "-"), value), "Ange dagens datum eller ett tidigare.")
    if getattr(args, "exkludera_repliker", False) and getattr(args, "bara_repliker", False):
        raise input_error("--exkludera-repliker och --bara-repliker kan inte kombineras.", "Välj en av flaggorna.")
    sok = getattr(args, "sok", None)
    if isinstance(sok, str) and sok.count('"') % 2:
        args.sok = sok.replace('"', " ").strip() or None  # an unbalanced quote makes the API answer 500
    unknown = []
    if args.kommando != "utskott":  # utskott validates its own code
        for attr, flag, known in KNOWN_CODES:
            raw = getattr(args, attr, None)
            values = raw if isinstance(raw, list) else [raw] if isinstance(raw, str) else []
            codes = [c.strip() for v in values for c in str(v).split(",") if c.strip()]
            bad = [c for c in codes if c.lower() not in known()]
            if bad:
                unknown.append("%s %s" % (flag, ", ".join(bad)))
    if not unknown:
        return None
    return ("Koden finns inte i skriptets lista: %s. API:et svarar med noll träffar i stället för fel vid okända koder. "
            "Giltiga koder listas av `referens` (och `referens --live`)." % "; ".join(unknown))


def is_empty_answer(result: Dict[str, Any]) -> bool:
    """True when a list answer has no hits. The local code lists are not complete, so a code is only called unknown then."""
    if "traffar" in result:
        return not result["traffar"]
    lists = [value for value in result.values() if isinstance(value, list)]
    return bool(lists) and not any(lists)


def main(argv: Optional[List[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        spara = getattr(args, "spara", None)
        if spara:
            check_spara(args.kommando, spara, getattr(args, "ledamoter", True))
        code_note = check_args(args)
        result = args.run(args)
        if code_note and isinstance(result, dict) and is_empty_answer(result):
            result = dict(okand_kod=code_note, **result)
        emit(export_result(args.kommando, result, spara) if spara else result)
        return 0
    except RiksdagError as error:
        emit(error.to_dict())
        return EXIT_CODES[error.typ]
    except Exception as error:  # never show a traceback to the model
        emit(RiksdagError("kalla", "Oväntat fel: %s: %s" % (type(error).__name__, error),
                          "Försök igen; upprepas felet, kontrollera argumenten med --help.").to_dict())
        return EXIT_CODES["kalla"]


if __name__ == "__main__":
    sys.exit(main())
