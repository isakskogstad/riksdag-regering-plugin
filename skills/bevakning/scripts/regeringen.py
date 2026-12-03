#!/usr/bin/env python3
"""regeringen.py - sök i regeringens publiceringar (regeringen.se) via spegeln g0v.se.

Self-contained command line tool, Python standard library only.
Prints exactly one JSON document on stdout (errors too); progress notes go to stderr.

Data source: https://g0v.se mirrors regeringen.se as one JSON list per document type
plus a Markdown rendering of every page, refreshed once a day. This script only ever
sends GET requests to g0v.se. Result URLs point to https://www.regeringen.se but that
host is never contacted.

The per-type lists are large (up to ~30 MB). A short-lived CLI process cannot keep them
in memory, so a slimmed copy of each list is cached as JSON in
<tempdir>/riksdag-regering-cache (6 hours). That directory is the only thing this
script ever writes to.
"""
from __future__ import annotations

import argparse
import csv
import concurrent.futures
import datetime
import hashlib
import http.client
import io
import json
import os
import re
import stat
import sys
import threading
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from typing import Any, Dict, List, Optional, Tuple

VERSION = "0.2.2"
USER_AGENT = "riksdag-regering-plugin/" + VERSION

G0V = "https://g0v.se"
WWW = "https://www.regeringen.se"

HOUR = 3600
LIST_TTL = 6 * HOUR  # g0v.se refreshes once a day
DOC_TTL = 30 * 60  # single Markdown pages, only cached so that paging with --offset is cheap
LIST_TIMEOUT = 120  # seconds, per big list download
SMALL_TIMEOUT = 30  # seconds, for codes, documents and other small requests
LOAD_CONCURRENCY = 4  # never more than this many simultaneous downloads
RETRIES = 2
MAX_LIST_BYTES = 150 * 1024 * 1024  # cap for JSON lists and Markdown (decompressed); attachments use --max-mb
INFLATE_STEP = 4 * 1024 * 1024  # largest piece one decompress call may return
CACHE_DIR = os.path.join(tempfile.gettempdir(), "riksdag-regering-cache")
# Bump when the slimmed cache format changes: cache files written with another version are ignored.
CACHE_VERSION = 4

# Hosts this script ever fetches from (https only, GET only). regeringen.se is used for attachment downloads only.
G0V_HOST = "g0v.se"
WWW_HOST = "www.regeringen.se"
ALLOWED_HOSTS = (G0V_HOST, WWW_HOST)
DEFAULT_UT = os.path.join(".", "riksdag-regering-underlag", "regeringen")
DEFAULT_DAGAR = 7
DEFAULT_MAX_TRAFFAR = 5000
DOWNLOAD_PAUSE = 0.5  # seconds between attachment downloads
DEFAULT_MAX_FILER = 25  # attachments per hamta call
MAX_REMISS_PAGES = 60  # pages read per remisser call (one request each)
REMISS_SPACING = 0.2  # seconds between starts of the per-page requests
DEFAULT_REMISS_DAGAR = 180
WEBBTV_NAME = "Webb-tv"
DOWNLOAD_TIMEOUT = 60
# Sender names that are not ministers or officials (kept in "avsandare", left out of per-minister statistics).
GENERIC_SENDERS = ("Regeringen", "Regeringskansliet")

# Runtime switches (module level so tests can flip them).
STATE = {"read_cache": True, "quiet": False}

# ---------------------------------------------------------------------------------------------
# Document types
# ---------------------------------------------------------------------------------------------

# Document type key -> path on g0v.se/regeringen.se.
REGERING_TYPER: Dict[str, Dict[str, str]] = {
    "pressmeddelanden": {"path": "pressmeddelanden", "namn": "Pressmeddelanden"},
    "propositioner": {"path": "rattsliga-dokument/proposition", "namn": "Propositioner"},
    "skrivelser": {"path": "rattsliga-dokument/skrivelse", "namn": "Skrivelser"},
    "lagradsremisser": {"path": "rattsliga-dokument/lagradsremiss", "namn": "Lagrådsremisser"},
    "sou": {"path": "rattsliga-dokument/statens-offentliga-utredningar", "namn": "Statens offentliga utredningar (SOU)"},
    "ds": {"path": "rattsliga-dokument/departementsserien-och-promemorior", "namn": "Departementsserien och promemorior (Ds)"},
    "kommittedirektiv": {"path": "rattsliga-dokument/kommittedirektiv", "namn": "Kommittédirektiv"},
    "forordningsmotiv": {"path": "rattsliga-dokument/forordningsmotiv", "namn": "Förordningsmotiv"},
    "internationella_overenskommelser": {
        "path": "rattsliga-dokument/sveriges-internationella-overenskommelser",
        "namn": "Sveriges internationella överenskommelser",
    },
    "remisser": {"path": "remisser", "namn": "Remisser"},
    "regeringsuppdrag": {"path": "regeringsuppdrag", "namn": "Regeringsuppdrag"},
    "regeringsarenden": {"path": "regeringsarenden", "namn": "Regeringsärenden"},
    "rapporter": {"path": "rapporter", "namn": "Rapporter"},
    "tal": {"path": "tal", "namn": "Tal"},
    "uttalanden": {"path": "uttalanden", "namn": "Uttalanden"},
    "debattartiklar": {"path": "debattartiklar", "namn": "Debattartiklar"},
    "artiklar": {"path": "artiklar", "namn": "Artiklar"},
    "overenskommelser": {"path": "overenskommelser-och-avtal", "namn": "Överenskommelser och avtal"},
    "faktapromemorior": {"path": "faktapromemoria", "namn": "Faktapromemorior (EU-förslag)"},
    "informationsmaterial": {"path": "informationsmaterial", "namn": "Informationsmaterial"},
    "kommenterade_dagordningar": {"path": "kommenterade-dagordningar", "namn": "Kommenterade dagordningar (EU)"},
    "ud_avrader": {"path": "ud-avrader", "namn": "UD:s reseavrådan"},
    "arendeforteckningar": {"path": "arendeforteckningar", "namn": "Ärendeförteckningar (regeringssammanträden t.o.m. 2024)"},
    "bistandsstrategier": {"path": "strategier-for-internationellt-bistand", "namn": "Strategier för internationellt bistånd"},
    "mr_granskningar": {"path": "internationella-mr-granskningar-av-sverige", "namn": "Internationella MR-granskningar av Sverige"},
    "sakrad": {"path": "sakrad", "namn": "Sakråd"},
}
REGERING_TYP_KEYS = list(REGERING_TYPER.keys())

# Types searched when the caller does not pick any: what people usually mean by "regeringens dokument".
DEFAULT_TYPER = [
    "pressmeddelanden",
    "propositioner",
    "skrivelser",
    "lagradsremisser",
    "sou",
    "ds",
    "kommittedirektiv",
    "remisser",
    "regeringsuppdrag",
    "tal",
    "debattartiklar",
    "artiklar",
]

GRUPPERINGAR = ["departement", "typ", "manad", "ar", "statsrad", "amne"]

# Stage types in legislative chains that are not category codes in api/codes.json.
STAGE_NAMES = {
    "riksdagsbeslut": "Riksdagsbeslut",
    "sfs": "Svensk författningssamling (SFS)",
    "eu-direktiv": "EU-direktiv",
    "eu-forordning": "EU-förordning",
    "eu-rambeslut": "EU-rambeslut",
}
MAX_CHAINS = 5

# ---------------------------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------------------------

EXIT_CODES = {"indata": 2, "saknas": 3, "natverk": 4, "kalla": 5}

NETWORK_HINT = (
    "Skriptet når inte g0v.se. I Claudes chatt och Cowork måste domänen tillåtas: Settings > Capabilities, "
    "slå på \"Use the internet while making files\" och lägg till g0v.se under \"Allowed websites\" (på Team "
    "och Enterprise gör en administratör det i Organization settings > Capabilities). Som reserv kan enskilda "
    "dokument hämtas med webbhämtning från adressen i url (Markdown), eller direkt från regeringen.se."
)
WWW_NETWORK_HINT = (
    "Skriptet når inte www.regeringen.se (används bara för att hämta bilagor). I Claudes chatt och Cowork måste "
    "domänen tillåtas: Settings > Capabilities, slå på \"Use the internet while making files\" och lägg till "
    "www.regeringen.se under \"Allowed websites\" (på Team och Enterprise gör en administratör det i "
    "Organization settings > Capabilities). Som reserv kan bilagorna öppnas i en webbläsare eller hämtas med "
    "webbhämtning från länkarna i bilagor[].url."
)
SOURCE_HINT = (
    "Felet kommer från datakällan (g0v.se). Ändra parametrarna eller försök igen om en stund. "
    "Som reserv kan enskilda dokument hämtas med webbhämtning från regeringen.se."
)


def url_host(url: Optional[str]) -> str:
    try:
        return (urllib.parse.urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


class CliError(Exception):
    """Base error: becomes {"fel": {...}} on stdout and a specific exit code."""

    typ = "kalla"

    def __init__(self, meddelande: str, atgard: Optional[str] = None, url: Optional[str] = None):
        super().__init__(meddelande)
        self.meddelande = meddelande
        self.atgard = atgard
        self.url = url
        self.extra: Dict[str, Any] = {}  # extra keys for the error JSON, e.g. sparade_filer

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.typ]

    def as_json(self) -> Dict[str, Any]:
        fel: Dict[str, Any] = {"typ": self.typ, "meddelande": self.meddelande}
        if self.atgard:
            fel["atgard"] = self.atgard
        if self.url:
            fel["url"] = self.url
        fel.update(self.extra)
        return {"fel": fel}


class InputError(CliError):
    typ = "indata"

    def __init__(self, meddelande: str, atgard: Optional[str] = None, url: Optional[str] = None):
        super().__init__(meddelande, atgard or "Rätta argumentet och kör igen. Se '<underkommando> --help' för giltiga värden.", url)


class LocalWriteError(InputError):
    """A local file could not be written (read-only or full folder, name clash). Not a network problem; never retried."""

    def __init__(self, directory: str, error: BaseException):
        super().__init__(
            "Kan inte skriva i mappen %s: %s" % (directory, error),
            "Ange en annan, skrivbar mapp (--ut eller --spara) med ledigt utrymme och utan en mapp med samma namn som filen.",
        )


class NotFoundError(CliError):
    typ = "saknas"


class NetworkError(CliError):
    """The host could not be reached at all (blocked sandbox, DNS, refused, proxy, timeout)."""

    typ = "natverk"

    def __init__(self, meddelande: str, url: Optional[str] = None):
        super().__init__(meddelande, WWW_NETWORK_HINT if url_host(url) == WWW_HOST else NETWORK_HINT, url)


class UpstreamError(CliError):
    """g0v.se answered, but with an error or something unusable."""

    typ = "kalla"

    def __init__(self, meddelande: str, url: Optional[str] = None):
        super().__init__(meddelande, SOURCE_HINT, url)


# ---------------------------------------------------------------------------------------------
# Text helpers (port of text.ts)
# ---------------------------------------------------------------------------------------------

NAMED_ENTITIES = {
    "amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'", "nbsp": " ",
    "aring": "å", "auml": "ä", "ouml": "ö", "Aring": "Å", "Auml": "Ä", "Ouml": "Ö",
    "eacute": "é", "Eacute": "É", "egrave": "è", "uuml": "ü", "Uuml": "Ü", "aacute": "á", "agrave": "à",
    "ndash": "–", "mdash": "—", "hellip": "…", "rdquo": "”", "ldquo": "“", "rsquo": "’", "lsquo": "‘",
    "laquo": "«", "raquo": "»", "sect": "§", "deg": "°", "euro": "€", "copy": "©", "shy": "",
}  # fmt: skip

_ENTITY_RE = re.compile(r"&(#x[0-9a-f]+|#\d+|[a-z]+);", re.IGNORECASE)


def decode_entities(text: str) -> str:
    def repl(match: "re.Match[str]") -> str:
        body = match.group(1)
        if body[0] == "#":
            try:
                code = int(body[2:], 16) if body[1] in "xX" else int(body[1:], 10)
            except ValueError:
                return match.group(0)
            if 0 < code <= 0x10FFFF and not (0xD800 <= code <= 0xDFFF):
                return chr(code)
            return match.group(0)
        value = NAMED_ENTITIES.get(body)
        return match.group(0) if value is None else value

    return _ENTITY_RE.sub(repl, text)


def html_to_text(html: Optional[str]) -> str:
    """Convert an HTML fragment to readable plain text with paragraph breaks preserved."""
    if not html or not isinstance(html, str):
        return ""
    text = re.sub(r"<!--[\s\S]*?-->", "", html)
    text = re.sub(r"<(style|script|head)\b[\s\S]*?</\1>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|h[1-6]|li|tr|table|blockquote|section|article)>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(td|th)>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = decode_entities(text)
    text = text.replace("\r", "")
    text = re.sub("[\u200b\u200c\u200d\ufeff\u00ad]", "", text)
    text = re.sub("[ \t\u00a0]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def excerpt(text: Optional[str], max_chars: int = 280) -> Optional[str]:
    """Single-line excerpt, cut at a word boundary."""
    flat = re.sub(r"\s+", " ", html_to_text(text)).strip()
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
        # Prefer to stop at a paragraph or sentence boundary.
        window = text[start:end]
        boundary = max(window.rfind("\n"), window.rfind(". "))
        if boundary > max_chars * 0.7:
            end = start + boundary + 1
    out: Dict[str, Any] = {"text": text[start:end], "total_chars": len(text), "offset": start}
    if end < len(text):
        out["next_offset"] = end
    if offset >= len(text) > 0:
        out["notering"] = "--offset %d ligger efter textens slut (%d tecken), så ingen text visas." % (offset, len(text))
    return out


def _is_empty(value: Any) -> bool:
    if value is None or value == "":
        return True
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def compact(value: Any, top_level: bool = True) -> Any:
    """Recursively drop None, empty strings, empty lists and empty dicts. Top-level lists are kept even if empty."""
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


# ---------------------------------------------------------------------------------------------
# Disk cache (slimmed lists; JSON only; atomic writes; failures are never fatal)
# ---------------------------------------------------------------------------------------------


def safe_rel(url: Any) -> Optional[str]:
    """A site-relative URL: a string starting with a single "/", without whitespace, control characters or backslashes."""
    if isinstance(url, str) and url.startswith("/") and not url.startswith("//") and not re.search(r"[\x00-\x20\x7f\\]", url):
        return url
    return None


def www_url(url: Any) -> Optional[str]:
    """https://www.regeringen.se + a safe site-relative URL, or None. The host of an emitted link is always www.regeringen.se."""
    rel = safe_rel(url)
    return WWW + rel if rel else None


def _port_ok(parts: "urllib.parse.SplitResult") -> bool:
    try:
        return parts.port in (None, 443)
    except ValueError:
        return False


def _str(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value else None


def _str_list(value: Any) -> Optional[List[str]]:
    return [x for x in value if isinstance(x, str) and x] if isinstance(value, list) else None


def note(message: str) -> None:
    """One-line progress note on stderr (stdout is reserved for the JSON result)."""
    if not STATE["quiet"]:
        try:
            sys.stderr.write(message + "\n")
            sys.stderr.flush()
        except (OSError, ValueError):
            pass


def _cache_dir_usable(create: bool) -> bool:
    """True if the cache dir exists (or could be created) as a real directory owned by us."""
    try:
        if create:
            os.makedirs(CACHE_DIR, mode=0o700, exist_ok=True)
        info = os.lstat(CACHE_DIR)
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode):  # also rejects symlinks
        return False
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        return False
    return True


def cache_get(name: str, ttl: float, now: Optional[float] = None) -> Any:
    """Return cached data younger than ttl seconds, or None (missing, expired, corrupt, unreadable)."""
    if not STATE["read_cache"] or not _cache_dir_usable(False):
        return None
    try:
        with open(os.path.join(CACHE_DIR, name), "r", encoding="utf-8") as handle:
            envelope = json.load(handle)
        if not isinstance(envelope, dict) or envelope.get("v") != CACHE_VERSION:
            return None
        saved = float(envelope["saved"])
        age = (time.time() if now is None else now) - saved
        if age < -300 or age > ttl:
            return None
        return envelope.get("data")
    except (OSError, ValueError, KeyError, TypeError):
        return None


def cache_put(name: str, data: Any, meta: Optional[Dict[str, Any]] = None, now: Optional[float] = None) -> bool:
    """Write data atomically (temp file + os.replace). Returns False if the cache is unavailable."""
    if not _cache_dir_usable(True):
        return False
    tmp_path = None
    try:
        envelope = {"v": CACHE_VERSION, "saved": time.time() if now is None else now, "meta": meta or {}, "data": data}
        fd, tmp_path = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=CACHE_DIR)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(envelope, handle, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp_path, os.path.join(CACHE_DIR, name))
        tmp_path = None
        if name.startswith("dok-"):
            prune_documents()
        return True
    except (OSError, ValueError, TypeError):
        return False
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def prune_documents(now: Optional[float] = None) -> int:
    """Delete dok-*.json cache files past their TTL (30 minutes for pages, 6 hours for parsed remiss deadlines)."""
    if not _cache_dir_usable(False):
        return 0
    removed = 0
    current = time.time() if now is None else now
    try:
        with os.scandir(CACHE_DIR) as scan:
            for entry in scan:
                ttl = LIST_TTL if entry.name.startswith("dok-frist-") else DOC_TTL  # parsed remiss deadlines live as long as the lists
                if entry.name.startswith("dok-") and entry.is_file(follow_symlinks=False) and current - entry.stat(follow_symlinks=False).st_mtime > ttl:
                    try:
                        os.unlink(entry.path)
                        removed += 1
                    except OSError:
                        pass
    except OSError:
        pass
    return removed


def cache_entries() -> List[Dict[str, Any]]:
    prune_documents()
    if not _cache_dir_usable(False):
        return []
    entries = []
    try:
        with os.scandir(CACHE_DIR) as scan:
            for entry in scan:
                if not entry.is_file(follow_symlinks=False):
                    continue
                info = entry.stat(follow_symlinks=False)
                entries.append({"fil": entry.name, "alder_sekunder": max(0, int(time.time() - info.st_mtime)), "storlek_bytes": info.st_size})
    except OSError:
        pass
    return sorted(entries, key=lambda item: item["fil"])


def cache_clear() -> int:
    """Delete all regular files in the cache dir (not recursive, never follows symlinks)."""
    removed = 0
    if not _cache_dir_usable(False):
        return 0
    try:
        with os.scandir(CACHE_DIR) as scan:
            names = [entry.name for entry in scan if entry.is_file(follow_symlinks=False) or entry.is_symlink()]
    except OSError:
        return 0
    for name in names:
        try:
            os.unlink(os.path.join(CACHE_DIR, name))
            removed += 1
        except OSError:
            pass
    return removed


# ---------------------------------------------------------------------------------------------
# HTTP (GET only; g0v.se, plus www.regeringen.se for attachment downloads)
# ---------------------------------------------------------------------------------------------


class _Retry(Exception):
    """Internal: this attempt failed in a way worth retrying."""

    def __init__(self, error: CliError):
        super().__init__(error.meddelande)
        self.error = error


class _SafeRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to https URLs on the hosts this script is allowed to contact (or the original host)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        try:
            target = urllib.parse.urlsplit(newurl)
            port_ok = _port_ok(target)
        except ValueError:
            return None
        origin_host = url_host(req.full_url)
        if target.scheme == "https" and port_ok and ((target.hostname or "").lower() in ALLOWED_HOSTS or (target.hostname or "").lower() == origin_host):
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        return None  # urllib then raises HTTPError for the 3xx, reported as a source error


_OPENER = urllib.request.build_opener(_SafeRedirects())


def open_url(request: "urllib.request.Request", timeout: float):  # type: ignore[no-untyped-def]
    """Open a request (module level so tests can replace it). Redirects to other hosts are never followed."""
    return _OPENER.open(request, timeout=timeout)


def _host_label(url: str) -> str:
    return url_host(url) if url_host(url) in ALLOWED_HOSTS else G0V_HOST


def _is_timeout(error: object) -> bool:
    """True for connect/read timeouts (socket.timeout is not TimeoutError before Python 3.10)."""
    return isinstance(error, TimeoutError) or type(error).__name__ == "timeout" or "timed out" in str(error).lower()


def _inflate(decoder: Any, chunk: bytes) -> List[bytes]:
    """Decompress in bounded steps so a tiny compressed chunk cannot expand into one huge piece."""
    pieces: List[bytes] = []
    data = chunk
    while True:
        piece = decoder.decompress(data, INFLATE_STEP)
        if piece:
            pieces.append(piece)
        data = decoder.unconsumed_tail
        if not data and len(piece) < INFLATE_STEP:
            return pieces


def _fetch_once(url: str, accept: str, timeout: float) -> Tuple[int, bytes, int]:
    """One GET. Returns (status, body, wire_bytes) for 200 and 404; raises _Retry or CliError otherwise."""
    request = urllib.request.Request(
        url, method="GET", headers={"Accept": accept, "User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    )
    deadline = time.monotonic() + timeout
    try:
        with open_url(request, timeout) as response:
            status = response.status
            gzipped = (response.headers.get("Content-Encoding") or "").lower() == "gzip"
            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if gzipped else None
            chunks: List[bytes] = []
            wire = 0
            size = 0
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                wire += len(chunk)
                pieces = _inflate(decoder, chunk) if decoder else [chunk]
                for piece in pieces:
                    size += len(piece)
                    if size > MAX_LIST_BYTES:
                        raise UpstreamError("Svaret från g0v.se var oväntat stort och avbröts.", url)
                    chunks.append(piece)
                if time.monotonic() > deadline:
                    raise TimeoutError("download deadline exceeded")
            if decoder:
                chunks.append(decoder.flush())
                if not decoder.eof:  # the gzip stream was cut off: never parse or cache a partial list
                    raise _Retry(NetworkError("Svaret avbröts i förtid (ofullständig gzip-ström)", url))
            return status, b"".join(chunks), wire
    except urllib.error.HTTPError as error:
        status = error.code
        try:
            error.close()
        except OSError:
            pass
        if status == 404:
            return 404, b"", 0
        _raise_http(status, url)
    except CliError:
        raise
    except (OSError, zlib.error, http.client.HTTPException) as error:
        _raise_transport(error, url, timeout)
    raise AssertionError("unreachable")  # pragma: no cover


def _raise_http(status: int, url: str) -> None:
    """Translate an HTTP error status into _Retry (429/5xx) or a CliError. Never returns."""
    if status == 429 or status >= 500:
        raise _Retry(UpstreamError("Källan svarade %d" % status, url))
    if status in (403, 407):
        # Typical for a sandbox proxy that blocks the host (g0v.se itself does not answer 403).
        raise NetworkError("Anropet blockerades (HTTP %d, troligen av en proxy eller brandvägg)" % status, url)
    if 300 <= status < 400:
        raise UpstreamError("Källan svarade %d (omdirigering till en värd som inte tillåts)" % status, url)
    raise UpstreamError("Källan svarade %d" % status, url)


def _raise_transport(error: BaseException, url: str, timeout: float) -> None:
    """Translate a connection-level failure into _Retry (timeouts, dropped connections) or NetworkError."""
    slow = _Retry(NetworkError("Anropet tog för lång tid (mer än %d s)" % timeout, url))
    if isinstance(error, urllib.error.URLError):
        if _is_timeout(error.reason):
            raise slow
        raise NetworkError("Kunde inte nå %s: %s" % (_host_label(url), error.reason), url)
    if _is_timeout(error):  # also socket.timeout on Python 3.9
        raise slow
    if isinstance(error, (zlib.error, http.client.HTTPException, ConnectionError)):
        raise _Retry(NetworkError("Anslutningen bröts: %s" % (error,), url))
    raise NetworkError("Kunde inte nå %s: %s" % (_host_label(url), error), url)


def http_get(url: str, accept: str = "*/*", timeout: float = SMALL_TIMEOUT, retries: int = RETRIES) -> Tuple[int, bytes, int]:
    """GET with up to `retries` retries and backoff on 429/5xx/timeouts. Returns (status, body, wire_bytes)."""
    last: Optional[CliError] = None
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(0.4 * 2 ** (attempt - 1))
        try:
            return _fetch_once(url, accept, timeout)
        except _Retry as retry:
            last = retry.error
    assert last is not None
    raise last


def fetch_json(url: str, timeout: float = SMALL_TIMEOUT) -> Tuple[Any, int, int]:
    """Returns (data or None, raw_bytes, wire_bytes). None means 404 or a body that is not JSON."""
    status, body, wire = http_get(url, "application/json", timeout)
    if status == 404:
        return None, 0, wire
    try:
        return json.loads(body.decode("utf-8")), len(body), wire
    except ValueError:
        return None, len(body), wire


def fetch_text(url: str, timeout: float = SMALL_TIMEOUT) -> Optional[str]:
    status, body, _wire = http_get(url, "text/plain, text/markdown, text/html, */*", timeout)
    if status == 404:
        return None
    return body.decode("utf-8", errors="replace")


def _mb(size: float) -> str:
    return "%.1f MB" % (size / 1_000_000)


# ---------------------------------------------------------------------------------------------
# Loading data (g0v.se -> slimmed -> disk cache)
# ---------------------------------------------------------------------------------------------


def load_codes() -> Dict[str, str]:
    cached = cache_get("codes.json", LIST_TTL)
    if isinstance(cached, dict) and cached:
        return cached
    url = G0V + "/api/codes.json"
    data, _raw, _wire = fetch_json(url)
    codes = {str(k): v for k, v in data.items() if isinstance(v, str)} if isinstance(data, dict) else {}
    if codes:
        cache_put("codes.json", codes)
    return codes


def _slim_item(item: Any) -> Optional[Dict[str, Any]]:
    """Keep only the fields we use. Attachments and shortcuts are kept as [name, url] pairs.

    A record without a string title/published or a safe site-relative url is skipped (never the whole list).
    """
    if not isinstance(item, dict):
        return None
    title, url, published = _str(item.get("title")), safe_rel(item.get("url")), _str(item.get("published"))
    if not title or not url or not published:
        return None
    def pairs(key: str) -> List[List[str]]:
        found = []
        for a in item.get(key) if isinstance(item.get(key), list) else []:
            if isinstance(a, dict) and isinstance(a.get("url"), str) and a["url"]:
                found.append([a["name"] if isinstance(a.get("name"), str) else "", a["url"]])
        return found

    attachments = pairs("attachments")
    slim = {
        "title": title,
        "url": url,
        "published": published,
        "updated": _str(item.get("updated")),
        "senders": _str_list(item.get("senders")),
        "categories": _str_list(item.get("categories")),
        "summary": _str(item.get("summary")),
        "id": _str(item.get("id")),
        "chains": _str_list(item.get("chains")),
        "types": _str_list(item.get("types")),
        "attachments": attachments or None,
        "shortcuts": pairs("shortcuts") or None,
    }
    return {key: value for key, value in slim.items() if value not in (None, [], "")}


def load_type(key: str) -> List[Dict[str, Any]]:
    typ = REGERING_TYPER.get(key)
    if not typ:
        raise InputError(unknown_type_message(key), "Kör 'referens' för att se alla giltiga dokumenttyper.")
    name = "lista-%s.json" % key
    cached = cache_get(name, LIST_TTL)
    if isinstance(cached, list):
        return cached
    url = "%s/%s.json" % (G0V, typ["path"])
    note("Hämtar %s från g0v.se …" % typ["namn"])
    started = time.monotonic()
    data, raw, wire = fetch_json(url, LIST_TIMEOUT)
    if not isinstance(data, list):
        raise UpstreamError("g0v.se gav inget tolkbart svar för %s" % typ["namn"], url)
    items = [slim for slim in (_slim_item(item) for item in data) if slim]
    del data
    note("  klart: %s, %s (%s över nätet) på %.1f s" % (key, _mb(raw), _mb(wire), time.monotonic() - started))
    cache_put(name, items, {"raw_bytes": raw, "wire_bytes": wire})
    return items


def unknown_type_message(key: str) -> str:
    return 'Okänd dokumenttyp "%s". Giltiga: %s.' % (key, ", ".join(REGERING_TYP_KEYS))


def load_types(keys: List[str]) -> List[Tuple[Optional[List[Dict[str, Any]]], Optional[CliError]]]:
    """Load several lists, at most LOAD_CONCURRENCY at a time. One (items, error) pair per key, in order."""

    def one(key: str) -> Tuple[Optional[List[Dict[str, Any]]], Optional[CliError]]:
        try:
            return load_type(key), None
        except InputError:
            raise
        except CliError as error:
            return None, error

    # Lists already cached are cheap, only real downloads need the pool, but the pool handles both.
    with concurrent.futures.ThreadPoolExecutor(max_workers=LOAD_CONCURRENCY) as pool:
        return list(pool.map(one, keys))


def load_arenden() -> List[Dict[str, Any]]:
    cached = cache_get("regeringsarenden.json", LIST_TTL)
    if isinstance(cached, list):
        return cached
    url = G0V + "/api/regeringsarenden.json"
    note("Hämtar regeringsärenden från g0v.se …")
    started = time.monotonic()
    data, raw, wire = fetch_json(url, LIST_TIMEOUT)
    if not isinstance(data, list):
        raise UpstreamError("g0v.se gav inga tolkbara regeringsärenden", url)
    items = []
    for item in data:
        if isinstance(item, dict) and _str(item.get("title")):
            slim = {
                "source": safe_rel(item.get("source")), "title": item["title"],
                "department": _str(item.get("department")), "minister": _str(item.get("minister")),
                "agenda_number": _str(item.get("agenda_number")), "journal_ids": _str_list(item.get("journal_ids")),
                "responsible_official": _str(item.get("responsible_official")), "meeting_date": _str(item.get("meeting_date")),
                "year": item["year"] if isinstance(item.get("year"), int) and not isinstance(item.get("year"), bool) else None,
                "week": item["week"] if isinstance(item.get("week"), int) and not isinstance(item.get("week"), bool) else None,
            }
            items.append({key: value for key, value in slim.items() if value not in (None, [], "")})
    note("  klart: regeringsarenden, %s (%s över nätet) på %.1f s" % (_mb(raw), _mb(wire), time.monotonic() - started))
    cache_put("regeringsarenden.json", items, {"raw_bytes": raw, "wire_bytes": wire})
    return items


def _is_external(url: str) -> bool:
    return bool(re.match(r"^https?://", url, re.IGNORECASE))


def _chain_key(url: str) -> str:
    return re.sub(r"/+$", "", url).lower()


def _chain_url(url: Any) -> Optional[str]:
    """Site-relative (safe) or an https URL with a hostname (external links such as riksdagen.se); else None."""
    if not isinstance(url, str):
        return None
    if _is_external(url):
        try:
            parts = urllib.parse.urlsplit(url)
            ok = parts.scheme == "https" and bool(parts.hostname) and _port_ok(parts)
        except ValueError:
            return None
        return url if ok and not re.search(r"[\x00-\x20\x7f\\]", url) else None
    return safe_rel(url)


def _dicts(value: Any) -> List[Dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _slim_chain(chain: Any) -> Dict[str, Any]:
    """Keep only the fields get_lagstiftningskedja shows. Malformed parts and unsafe URLs are skipped."""
    phases = []
    for phase in _dicts(chain.get("phases")) if isinstance(chain, dict) else []:
        actors = []
        for actor in _dicts(phase.get("actors")):
            stages = []
            for stage in _dicts(actor.get("stages")):
                documents = []
                for doc in _dicts(stage.get("documents")):
                    url = _chain_url(doc.get("url"))
                    if url:
                        slim = {"url": url, "title": _str(doc.get("title")), "date": _str(doc.get("date")), "inferred": True if doc.get("inferred") is True else None}
                        documents.append({k: v for k, v in slim.items() if v is not None})
                stage_slim = {"type": _str(stage.get("type")), "name": _str(stage.get("name")), "documents": documents}
                stages.append({k: v for k, v in stage_slim.items() if v not in (None, "")})
            actors.append({"name": _str(actor.get("name")), "stages": stages})
        phase_slim = {"name": _str(phase.get("name")), "ongoing": True if phase.get("ongoing") is True else None, "actors": actors}
        phases.append({k: v for k, v in phase_slim.items() if v is not None})
    return {"phases": phases}


def build_chain_index(chains: Dict[str, Any]) -> Dict[str, Any]:
    """Slim every chain and index chain ids by the (lowercase, slash-less) path of each regeringen.se document."""
    slimmed: Dict[str, Any] = {}
    by_path: Dict[str, List[str]] = {}
    for chain_id, chain in chains.items():
        slim = _slim_chain(chain)
        slimmed[chain_id] = slim
        for phase in slim["phases"]:
            for actor in phase.get("actors", []):
                for stage in actor.get("stages", []):
                    for doc in stage.get("documents", []):
                        if _is_external(doc["url"]):
                            continue
                        ids = by_path.setdefault(_chain_key(doc["url"]), [])
                        if chain_id not in ids:
                            ids.append(chain_id)
    return {"chains": slimmed, "byPath": by_path}


def load_chains() -> Dict[str, Any]:
    cached = cache_get("chains.json", LIST_TTL)
    if isinstance(cached, dict) and isinstance(cached.get("chains"), dict) and isinstance(cached.get("byPath"), dict):
        return cached
    url = G0V + "/api/chains.json"
    note("Hämtar lagstiftningskedjor från g0v.se …")
    started = time.monotonic()
    data, raw, wire = fetch_json(url, LIST_TIMEOUT)
    chains = data.get("chains") if isinstance(data, dict) else None
    if not isinstance(chains, dict):
        raise UpstreamError("g0v.se gav inga tolkbara lagstiftningskedjor", url)
    index = build_chain_index(chains)
    note("  klart: chains, %s (%s över nätet) på %.1f s" % (_mb(raw), _mb(wire), time.monotonic() - started))
    cache_put("chains.json", index, {"raw_bytes": raw, "wire_bytes": wire})
    return index


# ---------------------------------------------------------------------------------------------
# Search and statistics
# ---------------------------------------------------------------------------------------------


def designation_key(value: str) -> str:
    """"Prop.  2025/26:7" and "prop 2025/26:7" compare equal."""
    return re.sub(r"[\s.]+", "", value.lower())


def is_department(name: str) -> bool:
    return bool(re.search(r"departementet\Z|^Statsrådsberedningen\Z", name))


# --- designations: upstream "id" holds designations ("Prop. 2025/26:1") and registry numbers ("Diarienummer: Ju2025/01234")

TYPE_PREFIX = {
    "propositioner": "Prop.", "skrivelser": "Skr.", "sou": "SOU", "ds": "Ds", "kommittedirektiv": "Dir.",
    "internationella_overenskommelser": "SÖ", "forordningsmotiv": "Fm",
}
_CANON_PREFIX = {"prop": "Prop.", "skr": "Skr.", "sou": "SOU", "ds": "Ds", "dir": "Dir.", "sö": "SÖ", "so": "SÖ", "fm": "Fm"}
_NUMBER = r"\d{4}(?:/\d{2,4})?:\d+(?:-\d+)?"
_DESIGNATION_RE = re.compile(r"^(prop|skr|sou|ds|dir|sö|so|fm)\.?\s*(%s)\.?$" % _NUMBER, re.IGNORECASE)
_BARE_DESIGNATION_RE = re.compile(r"^(%s)\.?$" % _NUMBER)
_DIARIE_RE = re.compile(r"^(?:Dnr\.?\s*)?[A-ZÅÄÖ][A-Za-zÅÄÖåäö]{0,3}\s?\d{4}/\d+")
_PREFIXED_DIARIE_RE = re.compile(r"^(?:prop|skr|sou|ds|dir)\.?\s*([A-ZÅÄÖ][A-Za-zÅÄÖåäö]{0,3}\s?\d{4}/\d+.*)$", re.IGNORECASE)


def normalize_id(raw: Optional[str], typ: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    """Split the upstream id into (beteckning, diarienummer). Designations get a canonical spelling ("Prop. 2025/26:1")."""
    text = re.sub(r"\s+", " ", raw or "").strip()
    if not text:
        return None, None

    def canonical(match: "re.Match[str]") -> str:
        return "%s %s" % (_CANON_PREFIX[match.group(1).lower()], match.group(2))

    labelled = re.match(r"^diarienummer:\s*(.*)$", text, re.IGNORECASE)
    if labelled:
        rest = labelled.group(1).strip()
        if not rest:
            return None, None
        designation = _DESIGNATION_RE.match(rest)
        if designation:  # "Diarienummer: SÖ 1921:40" is really a designation
            return canonical(designation), None
        return None, rest
    designation = _DESIGNATION_RE.match(text)
    if designation:
        return canonical(designation), None
    bare = _BARE_DESIGNATION_RE.match(text)
    if bare and typ in TYPE_PREFIX:
        return "%s %s" % (TYPE_PREFIX[typ], bare.group(1)), None
    prefixed = _PREFIXED_DIARIE_RE.match(text)
    if prefixed:  # "Dir. LI2025/01945"
        return None, prefixed.group(1).strip()
    if _DIARIE_RE.match(text):
        return None, re.sub(r"^Dnr\.?\s*", "", text)
    return text, None


# --- attachments (g0v list items carry [name, url]; urls are site-relative on regeringen.se)

_SIZE_RE = re.compile(r"\s*\(([A-Za-z0-9]+)\s+([\d.,]+\s*[kKMG]?B)\)\s*$")


def parse_attachment(pair: Any) -> Optional[Dict[str, Any]]:
    """Parse one [name, url] pair. Returns None for malformed records and for URLs not on https://www.regeringen.se/."""
    try:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2 or not isinstance(pair[1], str):
            return None
        name = pair[0] if isinstance(pair[0], str) else ""
        url = pair[1]
        if safe_rel(url):
            absolute = WWW + url
        elif url.startswith(WWW + "/") and not re.search(r"[\x00-\x20\x7f\\]", url) and url_host(url) == WWW_HOST and _port_ok(urllib.parse.urlsplit(url)):
            absolute = url
        else:
            return None
        path = urllib.parse.urlsplit(absolute).path
        extension = os.path.splitext(path)[1].lstrip(".").lower()
        match = _SIZE_RE.search(name)
        namn = (name[: match.start()] if match else name).strip() or os.path.basename(urllib.parse.unquote(path))
        return {
            "namn": namn,
            "filtyp": match.group(1).lower() if match else (extension or None),
            "storlek_text": match.group(2) if match else None,
            "url": absolute,
        }
    except ValueError:
        return None


def split_attachments(item: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], int]:
    """Valid attachments and the number of omitted ones (malformed or on another host)."""
    raw = item.get("attachments")
    parsed = [parse_attachment(pair) for pair in (raw if isinstance(raw, list) else [])]
    valid = [a for a in parsed if a]
    return valid, len(parsed) - len(valid)


def attachments_of(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    return split_attachments(item)[0]


_FILE_RE = re.compile(r"\.(pdf|docx?|xlsx?|pptx?|odt|ods|odp|zip|csv|txt|rtf|jpe?g|png|gif|mp3|mp4)$", re.IGNORECASE)


def parse_shortcut(pair: Any) -> Optional[Dict[str, Any]]:
    """One related link of a page: {namn, url, slag}. slag is sida|fil (on www.regeringen.se) or extern (https only).

    Site-relative URLs follow the attachment rules; anything unsafe or malformed returns None.
    """
    try:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2 or not isinstance(pair[1], str):
            return None
        name = pair[0].strip() if isinstance(pair[0], str) else ""
        url = pair[1]
        if re.search(r"[\x00-\x20\x7f\\]", url):
            return None
        if safe_rel(url):
            absolute = WWW + url
        else:
            parts = urllib.parse.urlsplit(url)
            if parts.scheme != "https" or not parts.hostname:
                return None
            parts.port  # noqa: B018 - raises ValueError for a malformed port
            if parts.hostname.lower() == WWW_HOST:
                if not _port_ok(parts):
                    return None
                absolute = url
            else:
                return {"namn": name or url, "url": url, "slag": "extern"}
        path = urllib.parse.urlsplit(absolute).path
        is_file = bool(_FILE_RE.search(path)) or path.startswith(("/globalassets/", "/contentassets/"))
        return {"namn": name or os.path.basename(urllib.parse.unquote(path)) or absolute, "url": absolute, "slag": "fil" if is_file else "sida"}
    except ValueError:
        return None


def split_shortcuts(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = item.get("shortcuts")
    return [shortcut for shortcut in (parse_shortcut(pair) for pair in (raw if isinstance(raw, list) else [])) if shortcut]


def is_webbtv(item: Dict[str, Any], code_names: Dict[str, str]) -> bool:
    return any(code_names.get(code) == WEBBTV_NAME for code in (item.get("types") or []))


def matches_words(text: str, matcha: Optional[str]) -> bool:
    """Case-insensitive: every word of `matcha` must occur in text."""
    words = (matcha or "").lower().split()
    haystack = text.lower()
    return all(word in haystack for word in words)


# --- remiss deadlines ("Sista dag att svara på remissen är den den 15 januari 2027.")

_MONTHS = {
    "januari": 1, "februari": 2, "mars": 3, "april": 4, "maj": 5, "juni": 6, "juli": 7, "augusti": 8,
    "september": 9, "sept": 9, "oktober": 10, "november": 11, "december": 12,
}
_DATE = r"(?:(\d{4})-(\d{2})-(\d{2})|(\d{1,2})\s*(?::[ae])?\s+([a-zåäö]+)\.?(?:\s+(\d{4}))?)"
_LEAD = r"\s*(?:är|:|-)?\s*(?:(?:den|senast|(?:mån|tis|ons|tors|fre|lör|sön)dag(?:en)?)\s+)*"
_DEADLINE_RES = [
    re.compile(prefix + _LEAD + _DATE, re.IGNORECASE)
    for prefix in (
        r"sista\s+(?:dag|dagen|gången)\s+att\s+svara(?:\s+på\s+[a-zåäö]+)?",  # also tolerates upstream typos ("remisen")
        r"sista\s+svarsdag(?:en)?",
        r"sista\s+svarsdatum",
        r"svarsdatum",
        r"svar\s+(?:ska\s+)?(?:lämnas|vara\s+\w+\s+tillhanda)\s+senast",
        r"senast",
    )
]


def parse_sista_svarsdag(markdown: Optional[str], published: Optional[str] = None) -> Optional[str]:
    """ISO date of a remiss deadline found in the page Markdown, or None.

    A missing year means the year of publication, or the next year if that date would be before publication.
    """
    text = re.sub(r"\s+", " ", markdown or "")
    base = None
    try:
        base = datetime.date.fromisoformat((published or "")[:10]) if published else None
    except ValueError:
        base = None
    for pattern in _DEADLINE_RES:
        for match in pattern.finditer(text):
            iso_y, iso_m, iso_d, day, month_name, year = match.groups()
            try:
                if iso_y:
                    return datetime.date(int(iso_y), int(iso_m), int(iso_d)).isoformat()
                month = _MONTHS.get(month_name.lower())
                if not month:
                    continue
                if year:
                    return datetime.date(int(year), month, int(day)).isoformat()
                year_guess = base.year if base else datetime.date.today().year
                found = datetime.date(year_guess, month, int(day))
                if base and found < base:
                    found = datetime.date(year_guess + 1, month, int(day))
                return found.isoformat()
            except ValueError:
                continue
    return None


def sender_names(item: Dict[str, Any], code_names: Dict[str, str]) -> List[str]:
    return [code_names[code] for code in (item.get("senders") or []) if code_names.get(code)]


def present(item: Dict[str, Any], typ: str, code_names: Dict[str, str]) -> Dict[str, Any]:
    senders = sender_names(item, code_names)
    beteckning, diarienummer = normalize_id(item.get("id"), typ)
    return {
        "titel": item["title"],
        "beteckning": beteckning,
        "diarienummer": diarienummer,
        "typ": typ,
        "publicerad": item["published"],
        "uppdaterad": item.get("updated"),
        "departement": [name for name in senders if is_department(name)],
        "avsandare": [name for name in senders if not is_department(name)],
        "amnen": [code_names[code] for code in (item.get("categories") or []) if code_names.get(code)],
        "sammanfattning": excerpt(item.get("summary")),
        "url": www_url(item["url"]),
        "antal_bilagor": len(attachments_of(item)) or None,
        "antal_genvagar": len(split_shortcuts(item)) or None,
        "webbtv": True if is_webbtv(item, code_names) else None,
        "har_lagstiftningskedja": True if item.get("chains") else None,
    }


def match_items(
    lists: List[Tuple[str, Optional[List[Dict[str, Any]]]]],
    code_names: Dict[str, str],
    sok: Optional[str] = None,
    departement: Optional[str] = None,
    from_: Optional[str] = None,
    tom: Optional[str] = None,
    statsrad: Optional[str] = None,
    amne: Optional[str] = None,
    since: Optional[str] = None,
    webbtv: bool = False,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Filter loaded lists. Returns (matches, failed type keys). A match is {"item", "typ", "titleHit"}.

    `since` keeps documents published or updated on/after that date (used by "nytt").
    """
    tokens = [token for token in (sok or "").lower().split() if token]
    dept = departement.lower() if departement else None
    minister = statsrad.lower() if statsrad else None
    topic = amne.lower() if amne else None
    # Designations are written inconsistently upstream ("Prop. 2025/26:19", "Prop 2025/26:19", "prop.  2025/26:7").
    designation_query = designation_key(sok or "")
    failed: List[str] = []
    matches: List[Dict[str, Any]] = []
    for typ, items in lists:
        if items is None:
            failed.append(typ)
            continue
        for item in items:
            published = item["published"]
            if from_ and published < from_:
                continue
            if tom and published > tom:
                continue
            if since and published < since and (item.get("updated") or "")[:10] < since:
                continue
            if dept:
                names = [(code_names.get(code) or "").lower() for code in (item.get("senders") or [])]
                if not any(dept in name for name in names):
                    continue
            if webbtv and not is_webbtv(item, code_names):
                continue
            if minister and not any(minister in name.lower() for name in sender_names(item, code_names) if not is_department(name)):
                continue
            if topic and not any(topic in (code_names.get(code) or "").lower() for code in (item.get("categories") or [])):
                continue
            title = item["title"].lower()
            title_hit = len(tokens) > 0
            if tokens:
                beteckning = normalize_id(item.get("id"), typ)[0] or ""
                if len(designation_query) >= 5 and designation_query in (designation_key(item.get("id") or ""), designation_key(beteckning)):
                    # An exact designation ("prop. 2025/26:195") is as precise as a title hit.
                    title_hit = True
                else:
                    haystack = "%s %s %s %s" % (title, (item.get("id") or "").lower(), beteckning.lower(), (item.get("summary") or "").lower())
                    if not all(token in haystack for token in tokens):
                        continue
                    title_hit = all(token in title for token in tokens)
            matches.append({"item": item, "typ": typ, "titleHit": title_hit})
    return matches, failed


def sort_matches(matches: List[Dict[str, Any]]) -> None:
    """Title matches first, then newest first (both sorts are stable)."""
    matches.sort(key=lambda m: m["item"]["published"], reverse=True)
    matches.sort(key=lambda m: not m["titleHit"])


def collect(query: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, str], List[str]]:
    typer = query.get("typer") or DEFAULT_TYPER
    for key in typer:
        if key not in REGERING_TYPER:
            raise InputError(unknown_type_message(key), "Kör 'referens' för att se alla giltiga dokumenttyper.")
    code_names = load_codes()
    results = load_types(list(typer))
    errors = [error for _items, error in results if error]
    if errors and len(errors) == len(results):
        # Every list failed: an empty result would be misleading, so report the real reason.
        raise errors[0]
    lists = [(typ, items) for typ, (items, _error) in zip(typer, results)]
    matches, failed = match_items(
        lists, code_names, query.get("sok"), query.get("departement"), query.get("from"), query.get("tom"),
        query.get("statsrad"), query.get("amne"), query.get("since"), bool(query.get("webbtv")),
    )
    return matches, code_names, failed


def paginate(matches: List[Dict[str, Any]], query: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], int, Optional[int], Dict[str, Any]]:
    """Returns (page, offset, nasta_offset, extra). With query["alla"] every match up to max_traffar is returned."""
    if query.get("alla"):
        cap = query.get("max_traffar") or DEFAULT_MAX_TRAFFAR
        extra = {"avkortad": True, "max_traffar": cap} if len(matches) > cap else {}
        return matches[:cap], 0, None, extra
    offset = query.get("offset") or 0
    antal = query.get("antal") or 20
    return matches[offset : offset + antal], offset, (offset + antal if offset + antal < len(matches) else None), {}


def search_regering(query: Dict[str, Any]) -> Dict[str, Any]:
    matches, code_names, failed = collect(query)
    sort_matches(matches)
    page, offset, nasta, extra = paginate(matches, query)
    result = {
        "traffar": len(matches),
        "visar": len(page),
        "offset": offset,
        "nasta_offset": nasta,
        "kunde_inte_hamtas": failed,
    }
    result.update(extra)
    result["dokument"] = [present(m["item"], m["typ"], code_names) for m in page]
    return compact(result)


# --- what's new

def _last_sunday(year: int, month: int) -> "datetime.date":
    day = datetime.date(year, month, 31 if month in (3, 10) else 30)
    return day - datetime.timedelta(days=(day.weekday() + 1) % 7)


def stockholm_date(now_utc: Optional["datetime.datetime"] = None) -> str:
    """Today's date in Sweden (YYYY-MM-DD). Uses zoneinfo when available, else the EU summer-time rule."""
    now_utc = now_utc or datetime.datetime.now(datetime.timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        return now_utc.astimezone(ZoneInfo("Europe/Stockholm")).date().isoformat()
    except Exception:  # missing tz database (e.g. Windows) or Python < 3.9
        year = now_utc.year
        start = datetime.datetime.combine(_last_sunday(year, 3), datetime.time(1), tzinfo=datetime.timezone.utc)
        end = datetime.datetime.combine(_last_sunday(year, 10), datetime.time(1), tzinfo=datetime.timezone.utc)
        hours = 2 if start <= now_utc < end else 1
        return (now_utc + datetime.timedelta(hours=hours)).date().isoformat()


def resolve_since(sedan: Optional[str], dagar: Optional[int], today: str) -> str:
    if sedan and dagar is not None:
        raise InputError("Ange antingen --sedan eller --dagar, inte båda.", "Använd t.ex. --dagar 7 eller --sedan 2026-12-01.")
    if sedan:
        return sedan
    days = DEFAULT_DAGAR if dagar is None else dagar
    return (datetime.date.fromisoformat(today) - datetime.timedelta(days=days)).isoformat()


def mirror_warning(latest: Optional[str], today: str) -> Optional[str]:
    """Return a warning when the g0v.se mirror lags two days or more behind today's date."""
    try:
        latest_date = datetime.date.fromisoformat(str(latest)[:10])
        days = (datetime.date.fromisoformat(today) - latest_date).days
    except ValueError:
        return None
    if days < 2:
        return None
    return (
        f"Speglingen g0v.se uppdaterades senast {latest} ({days} dygn sedan). Det som regeringen har publicerat efter "
        "det saknas i svaret, så få eller inga träffar betyder inte att inget har publicerats. De senaste dygnens "
        "publiceringar finns på https://www.regeringen.se/pressmeddelanden/."
    )


def regering_nytt(query: Dict[str, Any]) -> Dict[str, Any]:
    today = stockholm_date()
    since = resolve_since(query.get("sedan"), query.get("dagar"), today)
    q = dict(query)
    q["since"] = since
    matches, code_names, failed = collect(q)
    matches.sort(key=lambda m: m["item"]["published"], reverse=True)
    per_typ: Dict[str, int] = {}
    for match in matches:
        per_typ[match["typ"]] = per_typ.get(match["typ"], 0) + 1
    page, offset, nasta, extra = paginate(matches, query if query.get("alla") else dict(query, antal=query.get("antal") or 50))
    latest = None
    try:
        status, _raw, _wire = fetch_json(G0V + "/api/latest_updated.json")
        latest = status.get("latest_updated") if isinstance(status, dict) else None
    except CliError:
        pass
    result = {
        "sedan": since, "tom": today, "traffar": len(matches), "visar": len(page), "offset": offset, "nasta_offset": nasta,
        "per_typ": dict(sorted(per_typ.items(), key=lambda kv: (-kv[1], kv[0]))),
        "kunde_inte_hamtas": failed,
        "senast_uppdaterad": latest,
        "spegling_varning": mirror_warning(latest, today),
    }
    result.update(extra)
    result["dokument"] = [present(m["item"], m["typ"], code_names) for m in page]
    out = compact(result)
    out.setdefault("per_typ", {})
    return out


def group_matches(matches: List[Dict[str, Any]], code_names: Dict[str, str], gruppering: str) -> List[Dict[str, Any]]:
    counts: Dict[str, int] = {}

    def bump(key: str) -> None:
        counts[key] = counts.get(key, 0) + 1

    for match in matches:
        item = match["item"]
        if gruppering == "typ":
            bump(match["typ"])
        elif gruppering == "manad":
            bump(item["published"][:7])
        elif gruppering == "ar":
            bump(item["published"][:4])
        elif gruppering == "statsrad":
            names = [n for n in sender_names(item, code_names) if not is_department(n) and n not in GENERIC_SENDERS]
            if not names:
                bump("(ingen statsrad angiven)")
            for name in names:  # a document with two ministers counts once for each
                bump(name)
        elif gruppering == "amne":
            names = [code_names[c] for c in (item.get("categories") or []) if code_names.get(c)]
            if not names:
                bump("(inget ämne angivet)")
            for name in names:
                bump(name)
        else:
            departments = [n for n in sender_names(item, code_names) if is_department(n)]
            # A document sent by two departments counts once for each.
            if not departments:
                bump("(inget departement angivet)")
            for name in departments:
                bump(name)

    if gruppering in ("manad", "ar"):
        ordered = sorted(counts.items(), key=lambda kv: kv[0])
    else:
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], _sv_key(kv[0])))
    return [{"grupp": key, "antal": count} for key, count in ordered]


def _sv_key(text: str) -> str:
    """Approximate Swedish collation: å, ä, ö sort after z."""
    table = {"å": "{1", "ä": "{2", "ö": "{3"}
    return "".join(table.get(ch, ch) for ch in text.lower())


def regering_statistik(query: Dict[str, Any], gruppering: str) -> Dict[str, Any]:
    matches, code_names, failed = collect(query)
    return compact(
        {
            "antal_dokument": len(matches),
            "gruppering": gruppering,
            "kunde_inte_hamtas": failed,
            "grupper": group_matches(matches, code_names, gruppering),
        }
    )


# ---------------------------------------------------------------------------------------------
# Documents, attachments and downloads
# ---------------------------------------------------------------------------------------------


def to_path(value: str) -> str:
    """Accept a regeringen.se URL, a g0v.se URL or a bare path; return the site-relative path without trailing slash."""
    path = value.strip()
    match = re.match(r"^https?://(?:www\.)?(?:regeringen\.se|g0v\.se)(/.*)$", path, re.IGNORECASE)
    if match:
        path = match.group(1)
    elif re.match(r"^https?://", path, re.IGNORECASE):
        raise InputError(
            "Endast adresser på regeringen.se stöds.",
            "Ange url-fältet från 'sok' (adressen börjar med https://www.regeringen.se/).",
        )
    path = re.split(r"[?#]", path)[0]
    path = re.sub(r"\.(md|json)$", "", path, flags=re.IGNORECASE)
    path = re.sub(r"/+$", "", path)
    if not path.startswith("/"):
        path = "/" + path
    if path == "/" or ".." in path or re.search(r"[\x00-\x20\x7f\\]", path):
        raise InputError(
            "Ange hela adressen till dokumentet, t.ex. url-fältet från 'sok'.",
            "Kör 'sok' och använd url-fältet från en träff.",
        )
    return path


def _is_html(text: str) -> bool:
    return bool(re.match(r"^\s*<!doctype html", text, re.IGNORECASE))


def fetch_markdown(path: str) -> Tuple[Optional[str], str]:
    """The Markdown rendering of a page from g0v.se (disk-cached for 30 minutes). Returns (text or None, source url)."""
    quoted = urllib.parse.quote(path, safe="/%:@!$&'()*+,;=-._~")
    source = "%s%s.md" % (G0V, quoted)
    name = "dok-%s.json" % hashlib.sha256(path.encode("utf-8")).hexdigest()[:32]
    markdown = cache_get(name, DOC_TTL)
    if not isinstance(markdown, str):
        markdown = fetch_text(source)
        if markdown and not _is_html(markdown):
            cache_put(name, markdown)
    if not markdown or _is_html(markdown):
        return None, source
    return markdown, source


def find_item(path: str) -> Tuple[str, Dict[str, Any]]:
    """Find a page in the (cached) list of its document type. Raises NotFoundError if it is in no list."""
    typ = type_of_path(path)
    if typ is None:
        raise NotFoundError(
            "%s%s/ hör inte till någon av dokumenttyperna och finns därför inte i någon lista." % (WWW, path),
            "Använd url-fältet från en träff i 'sok'.",
        )
    key = _chain_key(path)
    for item in load_type(typ):
        if _chain_key(item["url"]) == key:
            return typ, item
    raise NotFoundError(
        "%s%s/ finns inte i g0v.se:s lista över %s." % (WWW, path, REGERING_TYPER[typ]["namn"].lower()),
        "Mycket nya sidor kan saknas eftersom g0v.se normalt uppdateras en gång per dygn och ibland släpar flera dygn. Kontrollera adressen med 'sok', "
        "eller hämta sidan direkt med webbhämtning från regeringen.se.",
    )


def item_metadata(item: Dict[str, Any], typ: str, code_names: Dict[str, str], markdown: Optional[str] = None) -> Dict[str, Any]:
    """Metadata of a page taken from its list item (g0v's Markdown omits the ingress and all of this)."""
    shown = present(item, typ, code_names)
    meta: Dict[str, Any] = {
        "ingress": html_to_text(item.get("summary")) or None,  # the FULL summary, not the 280-character excerpt
        "typ": typ,
        "publicerad": item["published"],
        "uppdaterad": item.get("updated"),
        "beteckning": shown.get("beteckning"),
        "diarienummer": shown.get("diarienummer"),
        "departement": shown.get("departement"),
        "avsandare": shown.get("avsandare"),
        "amnen": shown.get("amnen"),
        "webbtv": shown.get("webbtv"),
        "genvagar": split_shortcuts(item),
    }
    if typ == "remisser":
        meta["sista_svarsdag"] = parse_sista_svarsdag(markdown, item["published"])
        meta["antal_remissvar"] = len(attachments_of(item))
    return meta


def get_regering_dokument(url_or_path: str, offset: int = 0, max_tecken: int = 8000) -> Dict[str, Any]:
    path = to_path(url_or_path)
    markdown, source = fetch_markdown(path)
    if not markdown:
        raise NotFoundError(
            "Hittade inget dokument på %s%s/." % (WWW, path),
            "Kontrollera adressen och använd url-fältet från 'sok'. Mycket nya sidor kan saknas eftersom g0v.se "
            "uppdateras normalt en gång per dygn och kan släpa; hämta då sidan direkt med webbhämtning från regeringen.se.",
            source,
        )
    title = re.search(r"^#\s+(.+)$", markdown, re.MULTILINE)
    result: Dict[str, Any] = {
        "titel": title.group(1).strip() if title else None,
        "url": "%s%s/" % (WWW, path),
        "format": "markdown",
    }
    result.update(slice_text(markdown.strip(), offset, max_tecken))
    # g0v's Markdown omits the ingress and the real text is usually in the attachments (PDFs): add both from the list item.
    try:
        typ, item = find_item(path)
        found, omitted = split_attachments(item)
        result.update(item_metadata(item, typ, load_codes(), markdown))
        result["bilagor"] = found
        result["bilagor_utelamnade"] = omitted or None
    except NotFoundError:
        pass
    except CliError as error:
        result["bilagor_varning"] = "Bilagor och metadata kunde inte slås upp: %s" % error.meddelande
    return compact(result)


def get_bilagor(url_or_path: str, matcha: Optional[str] = None) -> Dict[str, Any]:
    path = to_path(url_or_path)
    typ, item = find_item(path)
    beteckning, diarienummer = normalize_id(item.get("id"), typ)
    bilagor, omitted = split_attachments(item)
    total = len(bilagor)
    if matcha:
        bilagor = [a for a in bilagor if matches_words(a["namn"], matcha)]
    return compact(
        {
            "titel": item["title"],
            "url": www_url(item["url"]),
            "beteckning": beteckning,
            "diarienummer": diarienummer,
            "typ": typ,
            "antal_bilagor": total,
            "antal_matchade": len(bilagor) if matcha else None,
            "bilagor_utelamnade": omitted or None,
            "bilagor": bilagor,
            "genvagar": split_shortcuts(item),
        }
    )


# --- safe file names

_TRANSLIT = str.maketrans({"å": "a", "ä": "a", "ö": "o", "é": "e", "è": "e", "ü": "u", "ø": "o", "æ": "ae"})


def slugify(text: Optional[str], max_len: int = 60) -> str:
    """Lowercase ASCII slug: letters and digits separated by single hyphens, never longer than max_len."""
    value = (text or "").lower().translate(_TRANSLIT)
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value[:max_len].rstrip("-")


def safe_file_name(prefix_parts: List[Optional[str]], original: Optional[str] = None, extension: Optional[str] = None, max_len: int = 120) -> str:
    """Build a file name from slugs of designation, title and the original file name. No separators, <= max_len."""
    ext = ""
    stem = ""
    if original:
        base = urllib.parse.unquote(urllib.parse.urlsplit(original).path).replace("\\", "/").rsplit("/", 1)[-1]
        stem, dot_ext = os.path.splitext(base)
        extension = extension or dot_ext
    if extension:
        slug_ext = slugify(extension.lstrip("."), 8)
        ext = "." + slug_ext if slug_ext else ""
    parts = [slugify(part, 40) for part in prefix_parts]
    if stem:
        stem_slug = slugify(stem, 80)
        # Attachment file names usually start with the title already; do not repeat it.
        if len(parts) >= 2 and parts[1] and stem_slug.startswith(parts[1][:25]):
            del parts[1]
        parts.append(stem_slug)
    name = "_".join(part for part in parts if part)
    name = name[: max(1, max_len - len(ext))].rstrip("-_")
    return (name or "dokument") + ext


def _apply_umask(path: str) -> None:
    """mkstemp creates 0600 files; downloads and exports should get the normal permissions (0666 minus umask)."""
    try:
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(path, 0o666 & ~mask)
    except OSError:
        pass


def write_atomic(directory: str, name: str, data: bytes) -> str:
    """Write bytes to directory/name through a temp file in the same directory and os.replace."""
    tmp_path = ""
    try:
        fd, tmp_path = tempfile.mkstemp(prefix=".tmp-", dir=directory)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        final = os.path.join(directory, name)
        _apply_umask(tmp_path)
        os.replace(tmp_path, final)
        tmp_path = ""
        return final
    except OSError as error:
        raise LocalWriteError(directory, error)
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _skipped(reason: str, byte: Optional[int] = None) -> Dict[str, Any]:
    return {"status": "hoppade", "byte": byte, "anledning": reason}


def _size_of(path: str) -> Optional[int]:
    """Size of an existing regular file, else None."""
    try:
        return os.path.getsize(path) if os.path.isfile(path) else None
    except OSError:
        return None


def _download_once(url: str, directory: str, name: str, max_bytes: int) -> Dict[str, Any]:
    request = urllib.request.Request(url, method="GET", headers={"Accept": "*/*", "User-Agent": USER_AGENT})
    tmp_path = ""
    try:
        with open_url(request, DOWNLOAD_TIMEOUT) as response:
            content_type = (response.headers.get("Content-Type") or "").lower()
            if content_type.startswith("text/html") and not name.lower().endswith((".htm", ".html")):
                return _skipped("Svaret var en HTML-sida i stället för en fil (möjligen bot-skydd). Öppna länken i en webbläsare.")
            try:
                length: Optional[int] = int(response.headers.get("Content-Length"))
            except (TypeError, ValueError):
                length = None
            if length is not None and length > max_bytes:
                return _skipped("Filen är större än --max-mb.", length)
            final = os.path.join(directory, name)
            if length is not None and _size_of(final) == length:
                return {"status": "fanns_redan", "byte": length}
            try:
                fd, tmp_path = tempfile.mkstemp(prefix=".tmp-", dir=directory)
            except OSError as error:
                raise LocalWriteError(directory, error)
            size = 0
            deadline = time.monotonic() + 15 * 60
            with os.fdopen(fd, "wb") as out:
                while True:
                    chunk = response.read(64 * 1024)  # a failure here is a network problem
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        return _skipped("Filen översteg --max-mb under nedladdningen och avbröts.", size)
                    try:
                        out.write(chunk)
                    except OSError as error:  # a failure here is local (full disk, quota)
                        raise LocalWriteError(directory, error)
                    if time.monotonic() > deadline:
                        raise TimeoutError("download deadline exceeded")
                try:
                    out.flush()
                except OSError as error:
                    raise LocalWriteError(directory, error)
            if length is not None and size != length:
                raise http.client.IncompleteRead(b"", length - size)
            if _size_of(final) == size:
                return {"status": "fanns_redan", "byte": size}
            try:
                _apply_umask(tmp_path)
                os.replace(tmp_path, final)  # also fails if a directory has the target name
            except OSError as error:
                raise LocalWriteError(directory, error)
            tmp_path = ""
            return {"status": "sparad", "byte": size}
    except urllib.error.HTTPError as error:
        status = error.code
        try:
            error.close()
        except OSError:
            pass
        if status == 404:
            return _skipped("Bilagan finns inte (HTTP 404).")
        _raise_http(status, url)
    except CliError:
        raise
    except (OSError, http.client.HTTPException) as error:
        _raise_transport(error, url, DOWNLOAD_TIMEOUT)
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    raise AssertionError("unreachable")  # pragma: no cover


def download_file(url: str, directory: str, name: str, max_bytes: int) -> Dict[str, Any]:
    """Stream url to directory/name. Returns {"status": sparad|fanns_redan|hoppade, "byte", "anledning"}.

    Only https URLs on www.regeringen.se are fetched. 404 and server errors become "hoppade";
    a blocked or unreachable host raises NetworkError (naming that host).
    """
    try:
        parts = urllib.parse.urlsplit(url)
        allowed = parts.scheme == "https" and (parts.hostname or "").lower() == WWW_HOST and _port_ok(parts)
    except ValueError:
        allowed = False
    if not allowed:
        return _skipped("Endast https-adresser på www.regeringen.se (standardporten) hämtas.")
    last: Optional[CliError] = None
    for attempt in range(RETRIES + 1):
        if attempt:
            time.sleep(0.4 * 2 ** (attempt - 1))
        try:
            return _download_once(url, directory, name, max_bytes)
        except _Retry as retry:
            last = retry.error
        except (UpstreamError, NotFoundError) as error:  # 4xx, disallowed redirect: this file only
            return _skipped(error.meddelande)
    assert last is not None
    if isinstance(last, NetworkError):
        raise last
    return _skipped(last.meddelande)


def parse_vad(value: Optional[str]) -> List[str]:
    parts = [part.strip().lower() for part in (value or "bilagor,text").split(",") if part.strip()]
    for part in parts:
        if part not in ("bilagor", "text", "genvagar"):
            raise InputError('Okänt värde för --vad: "%s". Giltiga: bilagor, text, genvagar.' % part, "Ange t.ex. --vad bilagor,text.")
    return list(dict.fromkeys(parts)) or ["bilagor", "text"]


def hamta_dokument(
    url_or_path: str, ut: Optional[str] = None, vad: Optional[List[str]] = None, max_mb: float = 100.0,
    matcha: Optional[str] = None, max_filer: int = DEFAULT_MAX_FILER,
) -> Dict[str, Any]:
    path = to_path(url_or_path)
    wanted = vad or ["bilagor", "text"]
    max_bytes = int(max_mb * 1024 * 1024)
    directory = os.path.abspath(os.path.expanduser(ut or DEFAULT_UT))
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError as error:
        raise InputError("Kan inte skapa mappen %s: %s" % (directory, error), "Ange en skrivbar mapp med --ut.")
    if not os.path.isdir(directory):
        raise InputError("%s är inte en mapp." % directory, "Ange en mapp med --ut.")

    typ: Optional[str] = None
    item: Optional[Dict[str, Any]] = None
    lookup_problem: Optional[str] = None
    try:
        typ, item = find_item(path)
    except NotFoundError as error:
        lookup_problem = error.meddelande
    except NetworkError:
        raise
    except CliError as error:
        lookup_problem = error.meddelande

    markdown: Optional[str] = None
    source = ""
    if "text" in wanted or item is None:
        markdown, source = fetch_markdown(path)
    if item is None and markdown is None:
        raise NotFoundError(lookup_problem or "Hittade inget dokument.", "Använd url-fältet från 'sok'.")
    heading = re.search(r"^#\s+(.+)$", markdown or "", re.MULTILINE)
    titel = item["title"] if item else (heading.group(1).strip() if heading else None)
    beteckning, diarienummer = normalize_id(item.get("id"), typ) if item else (None, None)
    prefix = [beteckning or diarienummer, titel]

    files: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    used: set = set()

    def unique(name: str) -> str:
        stem, ext = os.path.splitext(name)
        candidate, number = name, 2
        while candidate in used:
            candidate = "%s-%d%s" % (stem[: max(1, 120 - len(ext) - 4)], number, ext)
            number += 1
        used.add(candidate)
        return candidate

    def manifest() -> Dict[str, Any]:
        return compact(
            {
                "url": "%s%s/" % (WWW, path),
                "titel": titel,
                "beteckning": beteckning,
                "diarienummer": diarienummer,
                "mapp": directory,
                "filer": files,
                "hoppade_over": skipped,
                "bilagor_utelamnade": omitted or None,
                "ej_hamtade": not_downloaded,
                "notering": "Ingen bilaga matchade --matcha \"%s\". `bilagor URL` listar alla filnamn." % matcha
                if matcha and "bilagor" in wanted and not files and not skipped and not not_downloaded else None,
            }
        )

    omitted = 0
    not_downloaded: Optional[Dict[str, Any]] = None
    try:
        if "text" in wanted:
            if markdown is None:
                skipped.append({"url": source, "anledning": "Sidan finns inte hos g0v.se (mycket nya sidor kan saknas)."})
            else:
                data = markdown.strip().encode("utf-8")
                name = unique(safe_file_name(prefix, extension="md"))
                target = os.path.join(directory, name)
                entry = {"fil": name, "typ": "text", "byte": len(data), "kalla": source}
                if _size_of(target) == len(data):
                    entry["fanns_redan"] = True
                else:
                    write_atomic(directory, name, data)
                files.append(entry)

        if "bilagor" in wanted or "genvagar" in wanted:
            if item is None:
                skipped.append({"url": "%s%s/" % (WWW, path), "anledning": "Sidan finns inte i någon lista hos g0v.se, så inga bilagor är kända. %s" % (lookup_problem or "")})
            else:
                jobs: List[Tuple[str, str, Optional[str]]] = []  # (typ, url, file type)
                attachments, omitted = split_attachments(item)
                if "bilagor" in wanted:
                    jobs += [("bilaga", a["url"], a.get("filtyp")) for a in attachments if matches_words(a["namn"], matcha)]
                if "genvagar" in wanted:  # only files on www.regeringen.se, never pages or external links
                    jobs += [("genväg", g["url"], None) for g in split_shortcuts(item) if g["slag"] == "fil" and matches_words(g["namn"], matcha)]
                if len(jobs) > max_filer:
                    left_out = len(jobs) - max_filer
                    jobs = jobs[:max_filer]
                    not_downloaded = {
                        "antal": left_out,
                        "tips": "Högst %d filer hämtas per anrop (--max-filer). Begränsa med --matcha TEXT (t.ex. en organisations namn; lista namnen "
                                "med 'bilagor') eller höj --max-filer (högst 500)." % max_filer,
                    }
                for index, (kind, url, filtyp) in enumerate(jobs):
                    if index:
                        time.sleep(DOWNLOAD_PAUSE)
                    name = unique(safe_file_name(prefix, original=url, extension=filtyp))
                    outcome = download_file(url, directory, name, max_bytes)
                    if outcome["status"] == "hoppade":
                        skip = {"url": url, "byte": outcome.get("byte"), "anledning": outcome["anledning"]}
                        skipped.append({key: value for key, value in skip.items() if value is not None})
                    else:
                        entry = {"fil": name, "typ": kind, "byte": outcome["byte"], "kalla": url}
                        if outcome["status"] == "fanns_redan":
                            entry["fanns_redan"] = True
                        files.append(entry)
    except CliError as error:
        # Whatever was saved before the failure is reported in the error JSON.
        error.extra["sparade_filer"] = manifest()
        raise
    return manifest()


# ---------------------------------------------------------------------------------------------
# Export (--spara)
# ---------------------------------------------------------------------------------------------


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return " | ".join(_cell(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def csv_safe(text: str) -> str:
    """Neutralise spreadsheet formulas: a cell starting with = + - @ tab or CR gets a leading single quote."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def flatten_rows(rows: List[Dict[str, Any]], for_csv: bool = False) -> Tuple[List[str], List[List[str]]]:
    """Columns (in first-seen order) and string cells; lists are joined with " | ". for_csv guards against formula injection."""
    columns: List[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    fix = csv_safe if for_csv else (lambda text: text)
    return columns, [[fix(_cell(row.get(column))) for column in columns] for row in rows]


def to_csv_bytes(rows: List[Dict[str, Any]]) -> Tuple[List[str], bytes]:
    columns, matrix = flatten_rows(rows, for_csv=True)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow([csv_safe(column) for column in columns])
    writer.writerows(matrix)
    return columns, buffer.getvalue().encode("utf-8-sig")


def export_result(result: Dict[str, Any], main_key: str, spara: str) -> Dict[str, Any]:
    """Save a result as .json (full) or .csv (main list flattened); return a short summary for stdout."""
    extension = os.path.splitext(spara)[1].lower()
    if extension not in (".json", ".csv"):
        raise InputError("--spara måste sluta på .json eller .csv (fick \"%s\")." % spara, "Ange t.ex. --spara resultat.csv.")
    target = os.path.abspath(os.path.expanduser(spara))
    directory = os.path.dirname(target)
    try:
        os.makedirs(directory, exist_ok=True)
        rows = [row for row in result.get(main_key, []) if isinstance(row, dict)]
        if extension == ".csv":
            columns, data = to_csv_bytes(rows)
        else:
            columns = flatten_rows(rows)[0]
            data = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        write_atomic(directory, os.path.basename(target), data)
    except OSError as error:
        raise InputError("Kunde inte spara %s: %s" % (target, error), "Ange en skrivbar sökväg med --spara.")
    summary: Dict[str, Any] = {
        "sparad": target,
        "format": extension.lstrip("."),
        "rader": len(rows),
        "kolumner": columns,
        "forhandsvisning": rows[:3],
    }
    for key, value in result.items():
        if key != main_key and key not in summary:
            summary[key] = value
    return summary


# ---------------------------------------------------------------------------------------------
# Remisser (consultations) with deadlines
# ---------------------------------------------------------------------------------------------


class _Spacer:
    """Hands out start slots at least `spacing` seconds apart, so concurrent workers stay frugal."""

    def __init__(self, spacing: float):
        self.spacing = spacing
        self.next_slot = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_slot)
            self.next_slot = slot + self.spacing
        if slot > now:
            time.sleep(slot - now)


def fetch_deadline(item: Dict[str, Any]) -> Optional[str]:
    """Deadline of one remiss. The parsed result is cached for 6 hours (dok-frist-*); needs one g0v.se request when cold."""
    path = re.sub(r"/+$", "", item["url"])
    name = "dok-frist-%s.json" % hashlib.sha256(path.encode("utf-8")).hexdigest()[:32]
    cached = cache_get(name, LIST_TTL)
    if isinstance(cached, dict) and "frist" in cached:
        return cached["frist"]
    source = "%s%s.md" % (G0V, urllib.parse.quote(path, safe="/%:@!$&'()*+,;=-._~"))
    text = fetch_text(source)
    frist = parse_sista_svarsdag(text or "", item["published"])
    if text is not None:
        cache_put(name, {"frist": frist})
    return frist


def fetch_deadlines(items: List[Dict[str, Any]]) -> Dict[str, Tuple[Optional[str], Optional[CliError]]]:
    """Fetch deadlines for a batch (4 concurrent, 0.2 s apart). Maps item url -> (deadline, error)."""
    spacer = _Spacer(REMISS_SPACING)

    def one(item: Dict[str, Any]) -> Tuple[Optional[str], Optional[CliError]]:
        try:
            spacer.wait()
            return fetch_deadline(item), None
        except CliError as error:
            return None, error

    with concurrent.futures.ThreadPoolExecutor(max_workers=LOAD_CONCURRENCY) as pool:
        return {item["url"]: result for item, result in zip(items, pool.map(one, items))}


def regering_remisser(query: Dict[str, Any]) -> Dict[str, Any]:
    today = stockholm_date()
    antal = query.get("antal") or 30
    from_, tom = query.get("from"), query.get("tom")
    if not from_ and not tom:
        from_ = (datetime.date.fromisoformat(today) - datetime.timedelta(days=query.get("dagar") or DEFAULT_REMISS_DAGAR)).isoformat()
    code_names = load_codes()
    items = load_type("remisser")
    matches, _failed = match_items(
        [("remisser", items)], code_names, query.get("sok"), query.get("departement"), from_, tom, None, query.get("amne"),
    )
    matches.sort(key=lambda m: m["item"]["published"], reverse=True)

    deadlines: Dict[str, Optional[str]] = {}
    errors: List[CliError] = []
    attempted = 0

    def read(batch: List[Dict[str, Any]]) -> None:
        nonlocal attempted
        for url, (frist, error) in fetch_deadlines([m["item"] for m in batch]).items():
            attempted += 1
            deadlines[url] = frist
            if error:
                errors.append(error)

    selected: List[Dict[str, Any]]
    cut_off = False
    if query.get("oppna"):
        selected = []
        index = 0
        while index < len(matches) and len(selected) < antal and attempted < MAX_REMISS_PAGES:
            batch = matches[index : index + min(8, MAX_REMISS_PAGES - attempted)]
            read(batch)
            index += len(batch)
            for match in batch:
                frist = deadlines.get(match["item"]["url"])
                if frist and frist >= today and len(selected) < antal:
                    selected.append(match)
        cut_off = len(selected) < antal and index < len(matches) and attempted >= MAX_REMISS_PAGES
    else:
        selected = matches[:antal]
        read(selected)
    if errors and len(errors) == attempted and isinstance(errors[0], NetworkError):
        raise errors[0]

    rows = []
    for match in selected:
        item = match["item"]
        frist = deadlines.get(item["url"])
        shown = present(item, "remisser", code_names)
        rows.append({
            "titel": shown["titel"], "publicerad": shown["publicerad"], "diarienummer": shown.get("diarienummer"),
            "beteckning": shown.get("beteckning"), "departement": shown.get("departement"),
            "sista_svarsdag": frist, "oppen": (frist >= today) if frist else None,
            "antal_bilagor": shown.get("antal_bilagor"), "url": shown["url"],
            "har_lagstiftningskedja": shown.get("har_lagstiftningskedja"),
        })
    result = {
        "idag": today, "traffar": len(matches), "visar": len(rows), "genomsokta": attempted,
        "traffar_avser": "remisser som matchar filtren före kontrollen av sista svarsdag; visar är de öppna bland de genomsökta"
        if query.get("oppna") else None,
        "avbruten": True if cut_off else None,
        "sidor_som_inte_kunde_hamtas": len(errors) or None,
        "remisser": rows,
    }
    if cut_off:
        result["anmarkning"] = "Sökningen avbröts efter %d sidor (gränsen per anrop) innan %d öppna remisser hittats. Begränsa med --departement, --amne eller --sok." % (MAX_REMISS_PAGES, antal)
    return compact(result)


# ---------------------------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------------------------

COMMANDS_OVERVIEW = {
    "sok": "Sök dokument (fritext, typer, departement, --statsrad, --amne, datum). --spara fil.csv|json, --alla för alla träffar.",
    "nytt": "Vad är nytt: allt som publicerats eller uppdaterats sedan ett datum (--dagar 7). Bygger dagsbevakning, t.ex. --typer pressmeddelanden.",
    "dokument": "Läs sidans Markdown i delar. Svaret har ingress (g0v:s Markdown saknar den), metadata, genvagar, bilagor (själva texten är oftast en PDF) och för remisser sista_svarsdag.",
    "bilagor": "Lista ett dokuments bilagor (namn, filtyp, storlek, url) och genvägar; --matcha TEXT väljer ut t.ex. en organisations remissvar.",
    "hamta": "Ladda ned bilagor (PDF m.m.), genvagar (filer) och/eller sidtexten som .md till en mapp (--ut, --vad, --matcha, --max-filer, --max-mb).",
    "statistik": "Räkna per departement, typ, manad, ar, statsrad eller amne.",
    "kedja": "Lagstiftningskedjan för ett dokument.",
    "arenden": "Planerade ärenden på regeringssammanträdenas föredragningslistor (inte bevis för beslut). --ar, --vecka, --spara fil.csv|json.",
    "remisser": "Remisser med sista svarsdag och om de är öppna (--oppna); en sidhämtning per listad remiss första gången. --spara.",
    "referens": "Den här översikten: typer, departement, statsråd/avsändare (och med --amnen alla ämnen).",
    "cache": "Visa eller rensa diskcachen.",
}


def regering_referens(amnen: bool = False) -> Dict[str, Any]:
    code_names = load_codes()
    departement = sorted({name for name in code_names.values() if is_department(name)}, key=_sv_key)
    url = G0V + "/api/latest_updated.json"
    status, _raw, _wire = fetch_json(url)
    if not isinstance(status, dict):
        status = {}
    result: Dict[str, Any] = {
        "typer": {key: value["namn"] for key, value in REGERING_TYPER.items()},
        "standardtyper_vid_sokning": DEFAULT_TYPER,
        "departement": departement,
        "senast_uppdaterad": status.get("latest_updated"),
        "spegling_varning": mirror_warning(status.get("latest_updated"), stockholm_date()),
        "antal_dokument": status.get("items"),
        "kommandon": COMMANDS_OVERVIEW,
    }
    # Codes.json does not say which codes are senders or topics, so both come from the press release list
    # (every minister sends press releases); other lists are used for topics only if they are already cached.
    try:
        press = load_type("pressmeddelanden")
    except CliError as error:
        result["varning"] = "Statsråd och ämnen kunde inte läsas: %s" % error.meddelande
        return result
    sender_codes = {code for item in press for code in (item.get("senders") or [])}
    # Senders of the last 90 days, newest first: who is publishing as a minister now. The full list below covers all years.
    cutoff = (datetime.date.fromisoformat(stockholm_date()) - datetime.timedelta(days=90)).isoformat()
    latest_by_sender: Dict[str, str] = {}
    for item in press:
        published = str(item.get("published") or "")[:10]
        if published < cutoff:
            continue
        for code in item.get("senders") or []:
            name = code_names.get(code)
            if name and not is_department(name) and name not in ("Regeringen", "Regeringskansliet"):
                latest_by_sender[name] = max(latest_by_sender.get(name, ""), published)
    result["avsandare_senaste_90_dagarna"] = [
        {"namn": name, "senaste_pressmeddelande": date}
        for name, date in sorted(latest_by_sender.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    ]
    result["statsrad_och_avsandare"] = sorted({code_names[c] for c in sender_codes if code_names.get(c) and not is_department(code_names[c])}, key=_sv_key)
    if amnen:
        topic_codes = {code for item in press for code in (item.get("categories") or [])}
        for key in DEFAULT_TYPER:
            cached = cache_get("lista-%s.json" % key, LIST_TTL) if key != "pressmeddelanden" else None
            for item in cached if isinstance(cached, list) else []:
                topic_codes.update(item.get("categories") or [])
        result["amnen"] = sorted({code_names[c] for c in topic_codes if code_names.get(c)}, key=_sv_key)
    # Type codes that mark only some pages (e.g. "Webb-tv" on press releases) rather than naming the document type of a list:
    # a code that covers most pages of any list is that list's document type, every other code seen is a marking.
    primary: set = set()
    seen: set = set()
    for key in DEFAULT_TYPER:
        listed = press if key == "pressmeddelanden" else cache_get("lista-%s.json" % key, LIST_TTL)
        if not isinstance(listed, list) or not listed:
            continue
        counts: Dict[str, int] = {}
        for item in listed:
            for code in item.get("types") or []:
                counts[code] = counts.get(code, 0) + 1
        if not any(n * 10 >= len(listed) * 9 for n in counts.values()):
            continue  # a mixed list (e.g. artiklar) has no single document type, so its codes say nothing about markings
        seen.update(counts)
        primary.update(code for code, n in counts.items() if n * 2 > len(listed))
    marks = {code_names[code] for code in seen - primary if code_names.get(code)}
    result["markningar"] = sorted(marks, key=_sv_key)
    return result


# ---------------------------------------------------------------------------------------------
# Legislative chains
# ---------------------------------------------------------------------------------------------


def type_of_path(path: str) -> Optional[str]:
    """Which list a regeringen.se path belongs to, so titles can be looked up for chain documents."""
    best: Optional[str] = None
    for key, typ in REGERING_TYPER.items():
        if path.startswith("/%s/" % typ["path"]) and (best is None or len(typ["path"]) > len(REGERING_TYPER[best]["path"])):
            best = key
    return best


def get_lagstiftningskedja(url_or_path: str) -> Dict[str, Any]:
    path = to_path(url_or_path)
    index = load_chains()
    chains = index["chains"]
    ids = index["byPath"].get(_chain_key(path))
    if not ids:
        raise NotFoundError(
            "%s%s/ ingår inte i någon lagstiftningskedja." % (WWW, path),
            "Kedjor finns främst för kommittédirektiv, SOU, Ds, remisser, lagrådsremisser och propositioner. "
            "Kör 'sok' och välj en träff med har_lagstiftningskedja: true.",
        )
    selected = [chains[chain_id] for chain_id in ids[:MAX_CHAINS] if chain_id in chains]

    # The chains only carry URLs for regeringen.se documents, so titles come from the type lists.
    needed: List[str] = []
    for chain in selected:
        for phase in chain.get("phases", []):
            for actor in phase.get("actors", []):
                for stage in actor.get("stages", []):
                    for doc in stage.get("documents", []):
                        typ = None if _is_external(doc["url"]) else type_of_path(doc["url"])
                        if typ and typ not in needed:
                            needed.append(typ)
    lookup: Dict[str, Dict[str, Any]] = {}
    code_names = load_codes()
    for items, _error in load_types(needed):
        for item in items or []:
            lookup[_chain_key(item["url"])] = item

    def describe(doc: Dict[str, Any]) -> Dict[str, Any]:
        if _is_external(doc["url"]):
            return {"titel": doc.get("title"), "datum": doc.get("date"), "url": doc["url"], "harledd": doc.get("inferred") or None}
        item = lookup.get(_chain_key(doc["url"]))
        beteckning, diarienummer = normalize_id(item.get("id"), type_of_path(doc["url"])) if item else (None, None)
        return {
            "titel": item["title"] if item else doc.get("title"),
            "beteckning": beteckning,
            "diarienummer": diarienummer,
            "datum": item["published"] if item else doc.get("date"),
            "url": "%s/" % www_url(re.sub(r"/+$", "", doc["url"])),
            "harledd": doc.get("inferred") or None,
            "efterfragat": True if _chain_key(doc["url"]) == _chain_key(path) else None,
        }

    def stage_name(stage: Dict[str, Any]) -> Optional[str]:
        kind = stage.get("type")
        return (kind and (code_names.get(kind) or STAGE_NAMES.get(kind))) or stage.get("name") or kind

    return compact(
        {
            "url": "%s%s/" % (WWW, path),
            "antal_kedjor": len(ids),
            "visar": len(selected),
            "kedjor": [
                {
                    "faser": [
                        {
                            "fas": phase.get("name"),
                            "pagaende": phase.get("ongoing") or None,
                            "aktorer": [
                                {
                                    "aktor": actor.get("name"),
                                    "steg": [
                                        {"steg": stage_name(stage), "dokument": [describe(doc) for doc in stage.get("documents", [])]}
                                        for stage in actor.get("stages", [])
                                    ],
                                }
                                for actor in phase.get("actors", [])
                            ],
                        }
                        for phase in chain.get("phases", [])
                    ]
                }
                for chain in selected
            ],
        }
    )


# ---------------------------------------------------------------------------------------------
# Government matters (agenda items of the weekly government meetings)
# ---------------------------------------------------------------------------------------------


ARENDEN_NOTE = "Planerade ärenden på regeringssammanträdets föredragningslista - inte bevis för att något beslut fattades."


def search_regeringsarenden(query: Dict[str, Any]) -> Dict[str, Any]:
    everything = load_arenden()
    tokens = [token for token in (query.get("sok") or "").lower().split() if token]
    dept = (query.get("departement") or "").lower() or None
    minister = (query.get("statsrad") or "").lower() or None
    journal = re.sub(r"\s+", "", (query.get("diarienummer") or "").lower()) or None
    from_, tom = query.get("from"), query.get("tom")

    matches = []
    for item in everything:
        date = item.get("meeting_date") or ""
        if from_ and date < from_:
            continue
        if tom and (not date or date > tom):
            continue
        if query.get("ar") and item.get("year") != query["ar"]:
            continue
        if query.get("vecka") and item.get("week") != query["vecka"]:
            continue
        if dept and dept not in (item.get("department") or "").lower():
            continue
        if minister and minister not in (item.get("minister") or "").lower():
            continue
        if journal and not any(journal in str(jid).lower() for jid in (item.get("journal_ids") or [])):
            continue
        if tokens:
            title = (item.get("title") or "").lower()
            if not all(token in title for token in tokens):
                continue
        matches.append(item)
    matches.sort(key=lambda item: item.get("meeting_date") or "", reverse=True)

    dates = [item["meeting_date"] for item in everything if item.get("meeting_date")]
    page, offset, nasta, extra = paginate(matches, query)
    return compact(
        {
            "traffar": len(matches),
            "visar": len(page),
            "offset": offset,
            "nasta_offset": nasta,
            **extra,
            "tacker_sammantraden": {"from": min(dates), "tom": max(dates)} if dates else None,
            "anmarkning": ARENDEN_NOTE,
            "arenden": [
                {
                    "arende": item.get("title"),
                    "sammantrade": item.get("meeting_date"),
                    "ar": item.get("year"),
                    "vecka": item.get("week"),
                    "departement": item.get("department"),
                    "statsrad": item.get("minister"),
                    "arendenummer": item.get("agenda_number"),
                    "diarienummer": item.get("journal_ids"),
                    "handlaggare": item.get("responsible_official"),
                    "forteckning": www_url(item.get("source")),
                }
                for item in page
            ],
        }
    )


# ---------------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------------


def _type_listing() -> str:
    lines = []
    for key, value in REGERING_TYPER.items():
        marker = "*" if key in DEFAULT_TYPER else " "
        lines.append("  %s %-33s %s" % (marker, key, value["namn"]))
    return "\n".join(lines)


TYPES_HELP = "Giltiga typnycklar (* = ingår i standardsökningen):\n" + _type_listing()

PERF_NOTE = (
    "OBS prestanda: varje dokumenttyp är en stor lista hos g0v.se (upp till ~30 MB JSON). Första anropet laddar ned "
    "de listor som behövs och sparar en slimmad kopia i cache (6 timmar); därefter går det snabbt. Standardsökningen "
    "täcker 12 typer och är därför långsam när cachen är kall. Ange --typer för att begränsa nedladdningen "
    "(t.ex. --typer propositioner,sou)."
)

TOP_DESCRIPTION = """\
Sök i regeringens och Regeringskansliets publiceringar på regeringen.se via spegeln g0v.se (uppdateras normalt en gång per dygn, kan släpa flera dygn):
pressmeddelanden, propositioner, SOU, Ds, kommittédirektiv, lagrådsremisser, remisser, regeringsuppdrag, tal,
debattartiklar m.m. Endast g0v.se kontaktas (GET), förutom att 'hamta' laddar ned bilagor (PDF m.m.) från
www.regeringen.se. Resultatets url-fält pekar på https://www.regeringen.se/ men de sidorna hämtas via g0v.se.

Resultatet skrivs som ETT JSON-dokument på stdout (exit 0). Förloppsmeddelanden går till stderr.
Fel skrivs också som JSON: {"fel": {"typ", "meddelande", "atgard", "url"}} med exit 2 (indata),
3 (saknas), 4 (natverk, g0v.se eller www.regeringen.se onåbart, t.ex. blockerat i sandlåda) eller 5 (kalla, felsvar).

Underkommandon:
  sok         sök dokument (fritext, typer, departement, --statsrad, --amne, datum); --spara fil.csv|json, --alla
  nytt        vad är nytt: allt publicerat/uppdaterat sedan ett datum (--dagar 7), t.ex. --typer pressmeddelanden
  dokument    hämta sidans Markdown (i delar med --offset); svaret listar bilagorna (själva texten är ofta en PDF)
  bilagor     lista ett dokuments bilagor och genvägar (--matcha väljer ut t.ex. en organisations remissvar)
  hamta       ladda ned bilagor, genvagar (filer) och/eller sidtexten (.md) till en mapp (--ut, --vad, --matcha, --max-filer)
  remisser    remisser med sista svarsdag och om de är öppna (--oppna); en sidhämtning per listad remiss första gången
  statistik   räkna per departement, typ, månad, år, statsråd eller ämne
  kedja       lagstiftningskedjan för ett dokument (direktiv -> SOU -> remiss -> proposition -> riksdagsbeslut -> SFS)
  arenden     planerade ärenden på regeringssammanträdenas föredragningslistor (från hösten 2024; inte bevis för beslut)
  referens    dokumenttyper, departement, statsråd/avsändare, kommandoöversikt (--amnen: alla ämnen)
  cache       visa eller rensa diskcachen

Kör 'regeringen.py <underkommando> --help' för flaggor och exempel.

""" + PERF_NOTE

TOP_EPILOG = TYPES_HELP + """

Vanliga arbetsflöden:
  Journalist som följer statsråd:  nytt --typer pressmeddelanden --statsrad "Svantesson" --dagar 7
  Allt om ett ämne:                sok --amne jordbruk --typer propositioner,sou,regeringsuppdrag --alla --spara underlag.csv
  Läsa ett dokument:               sok -> välj en träff -> dokument <url> (ingress) -> hamta <url> (PDF-bilagorna) eller kedja <url>
Export: --spara fil.csv (UTF-8 med BOM, listor sammanfogade med " | ") eller fil.json (hela resultatet).
Cache: <tempkatalog>/riksdag-regering-cache. Använd --ingen-cache för att hoppa över cachen vid läsning (listorna
hämtas då på nytt och cachen uppdateras)."""

DATE_HELP = "ÅÅÅÅ-MM-DD"
STATSRAD_HELP = (
    'Statsråd/avsändare: delsträng i avsändarnamnet (ej departement), t.ex. "Svantesson" eller "Ebba Busch". '
    "Avsändarkoderna innehåller bara personnamn (förnamn efternamn, t.ex. Gunnar Strömmer, Elisabeth Svantesson, "
    "Ulf Kristersson), samt \"Regeringen\" och \"Regeringskansliet\" - inga titlar. \"Utbildningsminister\" går därför inte "
    "att filtrera på; använd namnet (se 'referens', statsrad_och_avsandare) eller --departement."
)
AMNE_HELP = (
    'Ämne: delsträng i ämnesnamnet, t.ex. "skola", "jordbruk", "energi" eller "kärnkraft". Dokumenten har en eller flera '
    "ämnesetiketter (amnen i svaret). Alla ämnen listas med 'referens --amnen'."
)
WEBBTV_HELP = 'Bara sidor märkta "Webb-tv" (en webbsändning hör till sidan; webbtv: true i svaret, 296 pressmeddelanden av 320 sidor).'
SPARA_HELP = (
    "Spara resultatet i en fil i stället för att skriva det på stdout: .json (hela resultatet) eller .csv (huvudlistan "
    'platt, UTF-8 med BOM, listor sammanfogade med " | "). Stdout får då en kort sammanfattning: sparad (absolut sökväg), '
    "format, rader, kolumner och forhandsvisning (3 första raderna)."
)
MATCHA_HELP = (
    "Välj bara bilagor vars namn innehåller ALLA orden i TEXT (skiftlägesokänsligt), t.ex. --matcha \"Boverket\" för en "
    "organisations remissvar bland hundratals."
)
UT_NOTE = (
    "I Claudes chatt/Cowork: ange den mapp där användaren ser utdata med --ut (standardmappen är relativ till "
    "arbetskatalogen och syns inte alltid för användaren)."
)


class _Parser(argparse.ArgumentParser):
    """Argparse that reports usage errors as our JSON error document instead of printing usage text."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise InputError("Ogiltiga argument: %s" % message, "Kör 'regeringen.py --help' eller '<underkommando> --help' för giltiga flaggor.")


def _add_common(sub: argparse.ArgumentParser) -> None:
    sub.add_argument("--ingen-cache", action="store_true", default=argparse.SUPPRESS,
                     help="Läs inte diskcachen (listorna hämtas på nytt från g0v.se och cachen uppdateras).")


def _add_filters(sub: argparse.ArgumentParser, with_sok: bool = True, with_dates: bool = True) -> None:
    if with_sok:
        sub.add_argument(
            "--sok", metavar="TEXT",
            help='Sökord som alla måste finnas i titel, beteckning eller sammanfattning, t.ex. "skola betyg" eller '
                 '"prop. 2025/26:195". Sökningen är ordagrann, så pröva flera böjningsformer vid få träffar. '
                 "Utan --sok listas de senaste dokumenten.",
        )
    sub.add_argument(
        "--typer", metavar="TYPER", action="append",
        help="Dokumenttyper att söka i, kommaseparerade eller upprepade flaggor, t.ex. propositioner,sou. "
             "Standard: pressmeddelanden, propositioner, skrivelser, lagradsremisser, sou, ds, kommittedirektiv, remisser, "
             "regeringsuppdrag, tal, debattartiklar och artiklar (12 stora listor). Ange färre typer för snabbare sökning "
             "och mindre nedladdning. Se typnycklar i 'regeringen.py --help'.",
    )
    sub.add_argument("--departement", metavar="NAMN", help='Departement, hela eller del av namnet, t.ex. "Finansdepartementet" eller "utbildning".')
    sub.add_argument("--statsrad", metavar="NAMN", help=STATSRAD_HELP)
    sub.add_argument("--amne", metavar="NAMN", help=AMNE_HELP)
    if with_dates:
        sub.add_argument("--from", dest="from_", metavar="DATUM", help="Tidigaste publiceringsdatum, " + DATE_HELP + ".")
        sub.add_argument("--tom", metavar="DATUM", help="Senaste publiceringsdatum, " + DATE_HELP + ".")


def _add_export(sub: argparse.ArgumentParser, alla: bool = False) -> None:
    sub.add_argument("--spara", metavar="FIL", help=SPARA_HELP)
    if alla:
        sub.add_argument("--alla", action="store_true", help="Returnera alla träffar i stället för en sida. Kräver --spara (resultatet blir stort), "
                                                           "kan inte kombineras med --antal/--offset och begränsas av --max-traffar.")
        sub.add_argument("--max-traffar", type=int, metavar="N", help="Tak för --alla. Standard %d." % DEFAULT_MAX_TRAFFAR)


def build_parser() -> argparse.ArgumentParser:
    fmt = argparse.RawDescriptionHelpFormatter
    parser = _Parser(prog="regeringen.py", description=TOP_DESCRIPTION, epilog=TOP_EPILOG, formatter_class=fmt, allow_abbrev=False)
    parser.add_argument("--version", action="version", version="regeringen.py " + VERSION)
    parser.add_argument("--ingen-cache", action="store_true", help="Läs inte diskcachen (hämtar på nytt och uppdaterar cachen). Gäller alla underkommandon.")
    subs = parser.add_subparsers(dest="kommando", metavar="UNDERKOMMANDO", parser_class=_Parser)

    sok = subs.add_parser(
        "sok", formatter_class=fmt, allow_abbrev=False, help="Sök regeringens dokument.",
        description="Sök bland dokument och nyheter från regeringen och Regeringskansliet. Filtrera på typ, departement och datum. "
                    "Träffar i titeln rankas först, därefter nyast först. Svaret ger url (används med 'dokument' för hela texten) "
                    "och har_lagstiftningskedja när 'kedja' kan visa ärendets gång. Data uppdateras normalt en gång per dygn men kan släpa flera dygn.\n\n" + PERF_NOTE,
        epilog='Exempel:\n  regeringen.py sok --sok kärnkraft --typer propositioner,sou --antal 5\n'
               '  regeringen.py sok --sok "prop. 2025/26:195" --typer propositioner\n'
               '  regeringen.py sok --typer pressmeddelanden --departement Finansdepartementet --from 2026-01-01\n'
               '  regeringen.py sok --typer propositioner --antal 20 --offset 20     (nästa sida)\n\n' + TYPES_HELP,
    )
    _add_filters(sok)
    sok.add_argument("--antal", type=int, metavar="N", help="Max antal träffar, 1-100. Standard 20.")
    sok.add_argument("--offset", type=int, metavar="N", help="Hoppa över så här många träffar (för nästa sida; använd nasta_offset). Standard 0.")
    sok.add_argument("--webbtv", action="store_true", help=WEBBTV_HELP)
    _add_export(sok, alla=True)
    _add_common(sok)

    nytt = subs.add_parser(
        "nytt", formatter_class=fmt, allow_abbrev=False, help="Vad är nytt sedan ett datum (dagsbevakning).",
        description="Allt som publicerats ELLER uppdaterats från och med ett datum, nyast först, över standardtyperna om inte --typer anges. "
                    "Svaret har sedan, tom (dagens datum, svensk tid), traffar, per_typ (antal per dokumenttyp), dokument och "
                    "senast_uppdaterad (när g0v.se senast uppdaterades; normalt högst ett dygn sedan) och spegling_varning när speglingen släpar två dygn eller mer. Byggstenen för bevakning: "
                    "TYPISK JOURNALISTANVÄNDNING ÄR --typer pressmeddelanden (en enda lista, ca 2 MB), ev. med --statsrad eller --departement. "
                    "Utan --typer läses alla 12 standardlistorna (ca 11 MB över nätet första gången, därefter från cachen).",
        epilog="Exempel:\n  regeringen.py nytt --typer pressmeddelanden --dagar 7\n"
               "  regeringen.py nytt --typer pressmeddelanden --statsrad Svantesson --sedan 2026-11-01\n"
               "  regeringen.py nytt --amne energi --dagar 30 --antal 100\n"
               "  regeringen.py nytt --dagar 14 --alla --spara nytt.csv\n\n" + TYPES_HELP,
    )
    nytt.add_argument("--sedan", metavar="DATUM", help="Från och med detta datum, " + DATE_HELP + ". Alternativ till --dagar.")
    nytt.add_argument("--dagar", type=int, metavar="N", help="De senaste N dagarna (1-3650). Standard %d om varken --sedan eller --dagar anges." % DEFAULT_DAGAR)
    _add_filters(nytt, with_dates=False)
    nytt.add_argument("--antal", type=int, metavar="N", help="Max antal dokument, 1-100. Standard 50 (använd --offset för nästa sida).")
    nytt.add_argument("--offset", type=int, metavar="N", help="Hoppa över så här många dokument. Standard 0.")
    nytt.add_argument("--webbtv", action="store_true", help=WEBBTV_HELP)
    _add_export(nytt, alla=True)
    _add_common(nytt)

    dok = subs.add_parser(
        "dokument", formatter_class=fmt, allow_abbrev=False, help="Hämta en sida som Markdown.",
        description="Hämta hela innehållet på en sida från regeringen.se som Markdown (via g0v.se) - t.ex. ett pressmeddelande, "
                    "en proposition, en SOU eller en remiss. g0v:s Markdown OMITTER ingressen (och för t.ex. UD:s reseavrådan är den nästan tom); "
                    "därför läggs metadata från typlistan till när sidan finns där: ingress (hela sammanfattningen), typ, publicerad, uppdaterad, "
                    "beteckning/diarienummer, departement, avsandare, amnen, webbtv, genvagar (relaterade länkar: sida, fil eller extern) och bilagor. "
                    "Själva texten finns oftast i bilagorna (PDF; ladda ned med 'hamta'). För remisser tillkommer sista_svarsdag (tolkad ur sidan) "
                    "och antal_remissvar (= antal bilagor). Långa sidor levereras i delar: finns next_offset i svaret, skicka det som --offset.",
        epilog='Exempel:\n  regeringen.py dokument https://www.regeringen.se/pressmeddelanden/2026/11/exempel/\n'
               '  regeringen.py dokument /rattsliga-dokument/proposition/2026/11/prop.-20262720 --offset 8000 --max-tecken 20000\n\n'
               'URL kan vara en regeringen.se- eller g0v.se-adress eller en sökväg. Andra värdar avvisas.',
    )
    dok.add_argument("url", metavar="URL", help='Adressen från "sok", t.ex. "https://www.regeringen.se/pressmeddelanden/2026/11/…/" (eller bara sökvägen).')
    dok.add_argument("--offset", type=int, metavar="N", help="Teckenposition att börja läsa från. Standard 0.")
    dok.add_argument("--max-tecken", type=int, metavar="N", help="Max antal tecken per anrop, 500-50000. Standard 8000.")
    _add_common(dok)

    bil = subs.add_parser(
        "bilagor", formatter_class=fmt, allow_abbrev=False, help="Lista ett dokuments bilagor.",
        description="Lista bilagorna (PDF m.m.) till ett dokument: titel, url och bilagor[] med namn, filtyp, storlek_text och absolut url "
                    "(https://www.regeringen.se/…), samt genvagar[] (relaterade länkar: namn, url, slag sida|fil|extern). Hämtas ur typlistan "
                    "(cachen; listan laddas ned om den saknas). En remiss kan ha hundratals remissvar: välj ut med --matcha. Själva filerna "
                    "laddas ned med 'hamta'.",
        epilog="Exempel:\n  regeringen.py bilagor https://www.regeringen.se/rattsliga-dokument/kommittedirektiv/2026/11/dir.-2026124\n"
               "  regeringen.py bilagor <url> --spara bilagor.csv\n  regeringen.py bilagor <remiss-url> --matcha \"Boverket\"",
    )
    bil.add_argument("url", metavar="URL", help='Adressen från "sok" (regeringen.se-adress eller sökväg).')
    bil.add_argument("--matcha", metavar="TEXT", help=MATCHA_HELP)
    _add_export(bil)
    _add_common(bil)

    ham = subs.add_parser(
        "hamta", formatter_class=fmt, allow_abbrev=False, help="Ladda ned bilagor och/eller sidtexten (.md).",
        description="Ladda ned ett dokuments bilagor från https://www.regeringen.se (endast https, inga omdirigeringar till andra värdar, "
                    "0,5 s paus mellan filer) och/eller spara sidans Markdown (från g0v.se) som .md. Filnamn byggs av beteckning, titel och "
                    "originalnamn (ASCII, högst ca 120 tecken). Filer som redan finns med samma storlek hoppas över (fanns_redan). "
                    "Svaret är ett manifest: url, titel, beteckning, mapp (absolut), filer[{fil, typ, byte, kalla}] och hoppade_over[]. "
                    "Om regeringen.se blockeras (t.ex. i en sandlåda) ges fel typ natverk som nämner www.regeringen.se; öppna då länkarna "
                    "från 'bilagor' i en webbläsare eller hämta dem med webbhämtning. " + UT_NOTE,
        epilog="Exempel:\n  regeringen.py hamta <url> --ut ./underlag\n  regeringen.py hamta <url> --vad bilagor --max-mb 20\n"
               "  regeringen.py hamta <url> --vad text",
    )
    ham.add_argument("url", metavar="URL", help='Adressen från "sok" (regeringen.se-adress eller sökväg).')
    ham.add_argument("--ut", metavar="MAPP", help="Mapp att spara i (skapas vid behov). Standard %s (relativt arbetskatalogen). %s" % (DEFAULT_UT + os.sep, UT_NOTE))
    ham.add_argument("--vad", metavar="LISTA", help="Vad som ska sparas, kommaseparerat: bilagor, text, genvagar (bara FILER på www.regeringen.se bland de relaterade "
                                                    "länkarna, aldrig sidor eller externa länkar). Standard bilagor,text.")
    ham.add_argument("--matcha", metavar="TEXT", help=MATCHA_HELP)
    ham.add_argument("--max-filer", type=int, metavar="N", help="Högst så här många filer (bilagor + genvagar) per anrop, 1-500. Standard %d. "
                                                                 "Resten rapporteras i ej_hamtade med tips." % DEFAULT_MAX_FILER)
    ham.add_argument("--max-mb", type=float, metavar="MB", help="Hoppa över filer större än så här många MB (kontrolleras via Content-Length och under nedladdningen). Standard 100.")
    _add_common(ham)

    stat = subs.add_parser(
        "statistik", formatter_class=fmt, allow_abbrev=False, help="Räkna dokument per departement, typ, månad, år, statsråd eller ämne.",
        description='Räkna regeringens dokument per departement, dokumenttyp, månad, år, statsråd eller ämne, med samma filter som "sok". '
                    'För frågor som "hur många propositioner lämnade varje departement 2025?".\n\n' + PERF_NOTE,
        epilog="Exempel:\n  regeringen.py statistik --typer propositioner --from 2025-01-01 --tom 2025-12-31 --gruppering departement\n"
               "  regeringen.py statistik --sok skola --typer pressmeddelanden --gruppering ar\n"
               "  regeringen.py statistik --typer pressmeddelanden --from 2026-01-01 --gruppering statsrad\n"
               "  regeringen.py statistik --typer propositioner --gruppering amne --spara amnen.csv\n\n" + TYPES_HELP,
    )
    _add_export(stat)
    stat.add_argument("--gruppering", metavar="G", help="OBLIGATORISK. Vad antalen ska delas upp på: departement, typ, manad, ar, statsrad (avsändarnamn, utan Regeringen/Regeringskansliet) eller amne. Dokument med flera departement/statsråd/ämnen räknas en gång per värde.")
    _add_filters(stat)
    _add_common(stat)

    ked = subs.add_parser(
        "kedja", formatter_class=fmt, allow_abbrev=False, help="Visa lagstiftningskedjan för ett dokument.",
        description="Visa hela lagstiftningskedjan som ett regeringsdokument ingår i: kommittédirektiv -> SOU/Ds -> remiss -> lagrådsremiss -> "
                    "proposition -> riksdagsbeslut -> SFS, samt EU-steg när ärendet bygger på EU-rätt. Använd för frågor som \"vad hände med "
                    "utredningen?\", \"vilken SOU ligger bakom propositionen?\" eller \"har förslaget blivit lag?\". Ange url från 'sok' (träffar med "
                    "har_lagstiftningskedja). Varje dokument i svaret har url för 'dokument'; riksdagens betänkanden länkas till riksdagen.se. "
                    "Titlar slås upp i typlistorna, så kommandot kan ladda ned några listor första gången.",
        epilog="Exempel:\n  regeringen.py kedja https://www.regeringen.se/rattsliga-dokument/proposition/2026/11/prop.-20262720/",
    )
    ked.add_argument("url", metavar="URL", help="Adressen till ett dokument på regeringen.se, t.ex. en proposition, SOU eller remiss från 'sok'.")
    _add_common(ked)

    aren = subs.add_parser(
        "arenden", formatter_class=fmt, allow_abbrev=False, help="Sök regeringsärenden från regeringssammanträden.",
        description="Sök bland enskilda ärenden på föredragningslistorna till regeringens veckovisa regeringssammanträden (från hösten 2024): "
                    "ärendets rubrik, år, vecka, departement, föredragande statsråd, diarienummer och sammanträdesdatum. Det är PLANERADE ärenden på "
                    "sammanträdets föredragningslista - inte bevis för att något beslut fattades (g0v:s egen beskrivning). Förteckningen innehåller "
                    "bara rubriker, inte själva besluten. Utan filter listas de senaste ärendena, nyast först. Äldre sammanträden finns som PDF via "
                    "'sok --typer arendeforteckningar'.",
        epilog='Exempel:\n  regeringen.py arenden --sok skola --antal 3\n  regeringen.py arenden --statsrad Svantesson --from 2026-01-01\n'
               '  regeringen.py arenden --diarienummer U2026/',
    )
    aren.add_argument("--sok", metavar="TEXT", help='Ord som alla måste finnas i ärendets rubrik, t.ex. "uppdrag Skolverket". Sökningen är ordagrann.')
    aren.add_argument("--departement", metavar="NAMN", help='Departement, hela eller del av namnet, t.ex. "Finansdepartementet" eller "utbildning".')
    aren.add_argument("--statsrad", metavar="NAMN", help='Föredragande statsråd, hela eller del av namnet, t.ex. "Svantesson".')
    aren.add_argument("--diarienummer", metavar="NR", help='Diarienummer eller början av det, t.ex. "Fi2025/01893" eller "U2026/".')
    aren.add_argument("--from", dest="from_", metavar="DATUM", help="Tidigaste sammanträdesdatum, " + DATE_HELP + ".")
    aren.add_argument("--tom", metavar="DATUM", help="Senaste sammanträdesdatum, " + DATE_HELP + ".")
    aren.add_argument("--ar", type=int, metavar="ÅR", help="Bara ärenden från detta år (listans år), t.ex. 2026.")
    aren.add_argument("--vecka", type=int, metavar="V", help="Bara ärenden från denna vecka (1-53), ofta tillsammans med --ar.")
    aren.add_argument("--antal", type=int, metavar="N", help="Max antal ärenden, 1-200. Standard 20.")
    aren.add_argument("--offset", type=int, metavar="N", help="Hoppa över så här många ärenden (för nästa sida). Standard 0.")
    _add_export(aren, alla=True)
    _add_common(aren)

    rem = subs.add_parser(
        "remisser", formatter_class=fmt, allow_abbrev=False, help="Remisser med sista svarsdag.",
        description="Lista remisser, nyast först, med sista_svarsdag, oppen (sista svarsdag idag eller senare, svensk tid), antal_bilagor, "
                    "departement, diarienummer, url och har_lagstiftningskedja. Sista svarsdag står bara i sidans Markdown, så kommandot gör "
                    "EN sidhämtning (g0v.se) PER LISTAD REMISS första gången (högst 60 per anrop, 4 samtidiga, 0,2 s mellan start); tolkade "
                    "datum cachas i 6 timmar. Med --oppna läses nyast först tills --antal öppna remisser hittats eller 60 sidor lästs "
                    "(genomsokta, avbruten i svaret). Remisser vars sida saknar tolkbart datum får sista_svarsdag utelämnat och räknas inte som öppna.",
        epilog="Exempel:\n  regeringen.py remisser --oppna --antal 5\n  regeringen.py remisser --oppna --departement Finansdepartementet\n"
               "  regeringen.py remisser --amne skola --dagar 365 --antal 20\n  regeringen.py remisser --from 2026-06-01 --tom 2026-06-30 --spara remisser.csv",
    )
    rem.add_argument("--oppna", action="store_true", help="Bara remisser som fortfarande är öppna för svar.")
    rem.add_argument("--departement", metavar="NAMN", help='Departement, hela eller del av namnet, t.ex. "Finansdepartementet".')
    rem.add_argument("--amne", metavar="NAMN", help=AMNE_HELP)
    rem.add_argument("--sok", metavar="TEXT", help="Ord som alla måste finnas i titel, diarienummer eller sammanfattning.")
    rem.add_argument("--dagar", type=int, metavar="N", help="Remisser publicerade de senaste N dagarna (1-3650). Standard %d om varken --dagar, --from eller --tom anges." % DEFAULT_REMISS_DAGAR)
    rem.add_argument("--from", dest="from_", metavar="DATUM", help="Tidigaste publiceringsdatum, " + DATE_HELP + ".")
    rem.add_argument("--tom", metavar="DATUM", help="Senaste publiceringsdatum, " + DATE_HELP + ".")
    rem.add_argument("--antal", type=int, metavar="N", help="Max antal remisser, 1-60. Standard 30 (varje remiss kostar en sidhämtning).")
    _add_export(rem)
    _add_common(rem)

    ref = subs.add_parser(
        "referens", formatter_class=fmt, allow_abbrev=False, help="Dokumenttyper, departement och datakällans status.",
        description="Slå upp regeringens dokumenttyper (nyckel och namn), standardtyperna vid sökning, departementens namn, "
                    "när g0v.se senast uppdaterades (senast_uppdaterad), antal dokument, statsrad_och_avsandare (namn som kan "
                    "användas med --statsrad) och en kort kommandoöversikt. Med --amnen följer även hela ämneslistan (för --amne). "
                    "Statsråd och ämnen läses ur pressmeddelandelistan (ca 2 MB första gången).",
        epilog="Exempel:\n  regeringen.py referens\n  regeringen.py referens --amnen",
    )
    ref.add_argument("--amnen", action="store_true", help="Ta med hela listan över ämnen (annars hålls svaret litet).")
    _add_common(ref)

    cache = subs.add_parser(
        "cache", formatter_class=fmt, allow_abbrev=False, help="Visa eller rensa diskcachen.",
        description="Utan flaggor: visa vad som ligger i cachen (fil, ålder, storlek). Med --rensa: ta bort cachens filer. "
                    "Cachen ligger i <tempkatalog>/riksdag-regering-cache och är den enda plats skriptet skriver till.",
        epilog="Exempel:\n  regeringen.py cache\n  regeringen.py cache --rensa",
    )
    cache.add_argument("--rensa", action="store_true", help="Ta bort alla filer i cachekatalogen.")
    return parser


# --- argument validation (mirrors the Zod schemas of the MCP tools) ---


def _check_text(value: Optional[str], name: str, max_len: int) -> Optional[str]:
    if value is None:
        return None
    if len(value) > max_len:
        raise InputError("%s är för långt (max %d tecken)." % (name, max_len))
    return value


def _check_date(value: Optional[str], name: str) -> Optional[str]:
    if value is None:
        return None
    if not re.match(r"^\d{4}-\d{2}-\d{2}\Z", value):
        raise InputError("Datum ska anges som ÅÅÅÅ-MM-DD (%s fick \"%s\")." % (name, value))
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        raise InputError("Datumet finns inte i kalendern (%s fick \"%s\")." % (name, value), "Ange ett giltigt datum som ÅÅÅÅ-MM-DD.")
    return value


def _check_int(value: Optional[int], name: str, low: int, high: Optional[int]) -> Optional[int]:
    if value is None:
        return None
    if value < low or (high is not None and value > high):
        raise InputError("%s måste vara ett heltal %s." % (name, ("mellan %d och %d" % (low, high)) if high is not None else "på minst %d" % low))
    return value


def parse_typer(values: Optional[List[str]]) -> Optional[List[str]]:
    """Accept comma-separated and repeated values; drop duplicates; validate against the type table."""
    if not values:
        return None
    keys: List[str] = []
    for chunk in values:
        for part in chunk.split(","):
            key = part.strip()
            if not key:
                continue
            if key not in REGERING_TYPER:
                raise InputError(unknown_type_message(key), "Kör 'referens' för att se alla giltiga dokumenttyper.")
            if key not in keys:
                keys.append(key)
    return keys or None


def _filters(args: argparse.Namespace) -> Dict[str, Any]:
    return {
        "webbtv": bool(getattr(args, "webbtv", False)),
        "sok": _check_text(getattr(args, "sok", None), "--sok", 200),
        "typer": parse_typer(getattr(args, "typer", None)),
        "departement": _check_text(args.departement, "--departement", 60),
        "statsrad": _check_text(getattr(args, "statsrad", None), "--statsrad", 60),
        "amne": _check_text(getattr(args, "amne", None), "--amne", 60),
        "from": _check_date(getattr(args, "from_", None), "--from"),
        "tom": _check_date(getattr(args, "tom", None), "--tom"),
    }


def _paging(args: argparse.Namespace, query: Dict[str, Any], default_hint: str = "") -> None:
    """--alla / --max-traffar / --antal / --offset validation shared by sok, nytt and arenden."""
    alla = bool(getattr(args, "alla", False))
    if alla:
        if not args.spara:
            raise InputError("--alla kräver --spara (resultatet blir stort).", "Lägg till t.ex. --spara resultat.csv.")
        if args.antal is not None or args.offset is not None:
            raise InputError("--alla kan inte kombineras med --antal eller --offset.", "Ta bort --antal/--offset, eller använd --max-traffar som tak.")
        query["alla"] = True
        query["max_traffar"] = _check_int(args.max_traffar, "--max-traffar", 1, 100000)
    elif getattr(args, "max_traffar", None) is not None:
        raise InputError("--max-traffar gäller bara tillsammans med --alla.", "Lägg till --alla --spara FIL.")


def _finish(args: argparse.Namespace, result: Dict[str, Any], main_key: str) -> Dict[str, Any]:
    return export_result(result, main_key, args.spara) if getattr(args, "spara", None) else result


def _with_mirror_status(result: Dict[str, Any]) -> Dict[str, Any]:
    """Add spegling_varning to a result when the g0v.se mirror lags, so an empty answer is not read as 'nothing published'."""
    try:
        status, _raw, _wire = fetch_json(G0V + "/api/latest_updated.json")
    except CliError:
        return result
    latest = status.get("latest_updated") if isinstance(status, dict) else None
    warning = mirror_warning(latest, stockholm_date())
    if warning:
        result["senast_uppdaterad"] = latest
        result["spegling_varning"] = warning
    return result


EMPTY_HINT = (
    "Inga träffar. --statsrad matchar personnamn och --departement departementsnamn så som regeringen.se skriver dem "
    "('referens' listar dem), och --sok är ordagrann."
)


def _with_empty_hint(args: argparse.Namespace, result: Dict[str, Any]) -> Dict[str, Any]:
    """Explain an empty answer when a name filter was used: an unknown name gives no hits, not an error."""
    empty = result.get("traffar") == 0 or result.get("antal_dokument") == 0
    if empty and (getattr(args, "statsrad", None) or getattr(args, "departement", None)):
        result["notering"] = EMPTY_HINT
    return result


def _need_url(value: str) -> str:
    url = _check_text(value, "URL", 400) or ""
    if len(url.strip()) < 5:
        raise InputError("URL är för kort.", "Använd url-fältet från 'sok'.")
    return url


def run_command(args: argparse.Namespace) -> Dict[str, Any]:
    command = args.kommando
    spara = getattr(args, "spara", None)
    if spara and os.path.splitext(spara)[1].lower() not in (".json", ".csv"):  # fail before any download
        raise InputError("--spara måste sluta på .json eller .csv (fick \"%s\")." % spara, "Ange t.ex. --spara resultat.csv.")
    start, end = _check_date(getattr(args, "from_", None), "--from"), _check_date(getattr(args, "tom", None), "--tom")
    if start and end and start > end:
        raise InputError("--from (%s) är senare än --tom (%s)." % (start, end), "Byt plats på datumen.")
    if command == "sok":
        query = _filters(args)
        _paging(args, query)
        if not query.get("alla"):
            query["antal"] = _check_int(args.antal, "--antal", 1, 100)
            query["offset"] = _check_int(args.offset, "--offset", 0, None)
        return _with_mirror_status(_with_empty_hint(args, _finish(args, search_regering(query), "dokument")))
    if command == "nytt":
        query = _filters(args)
        _paging(args, query)
        if not query.get("alla"):
            query["antal"] = _check_int(args.antal, "--antal", 1, 100)
            query["offset"] = _check_int(args.offset, "--offset", 0, None)
        query["sedan"] = _check_date(args.sedan, "--sedan")
        if query["sedan"] and query["sedan"] > stockholm_date():
            raise InputError("--sedan (%s) ligger i framtiden." % query["sedan"], "Ange dagens datum eller ett tidigare.")
        query["dagar"] = _check_int(args.dagar, "--dagar", 1, 3650)
        return _with_empty_hint(args, _finish(args, regering_nytt(query), "dokument"))
    if command == "dokument":
        url = _need_url(args.url)
        offset = _check_int(args.offset, "--offset", 0, None) or 0
        max_tecken = _check_int(args.max_tecken, "--max-tecken", 500, 50000) or 8000
        return get_regering_dokument(url, offset, max_tecken)
    if command == "bilagor":
        return _finish(args, get_bilagor(_need_url(args.url), _check_text(args.matcha, "--matcha", 200)), "bilagor")
    if command == "remisser":
        if args.dagar is not None and (args.from_ or args.tom):
            raise InputError("Ange antingen --dagar eller --from/--tom.", "Använd t.ex. --dagar 90.")
        query = {
            "oppna": bool(args.oppna), "sok": _check_text(args.sok, "--sok", 200),
            "departement": _check_text(args.departement, "--departement", 60), "amne": _check_text(args.amne, "--amne", 60),
            "dagar": _check_int(args.dagar, "--dagar", 1, 3650), "from": _check_date(args.from_, "--from"), "tom": _check_date(args.tom, "--tom"),
            "antal": _check_int(args.antal, "--antal", 1, 60),
        }
        return _with_mirror_status(_with_empty_hint(args, _finish(args, regering_remisser(query), "remisser")))
    if command == "hamta":
        url = _need_url(args.url)
        vad = parse_vad(args.vad)
        max_mb = 100.0 if args.max_mb is None else args.max_mb
        if not (0 < max_mb <= 10000):
            raise InputError("--max-mb måste vara större än 0 och högst 10000.", "Ange t.ex. --max-mb 50.")
        max_filer = _check_int(args.max_filer, "--max-filer", 1, 500) or DEFAULT_MAX_FILER
        return hamta_dokument(url, _check_text(args.ut, "--ut", 400), vad, max_mb, _check_text(args.matcha, "--matcha", 200), max_filer)
    if command == "statistik":
        if args.gruppering not in GRUPPERINGAR:
            given = ' (fick "%s")' % args.gruppering if args.gruppering else ""
            raise InputError("--gruppering krävs och måste vara en av: %s%s." % (", ".join(GRUPPERINGAR), given), "Ange t.ex. --gruppering departement.")
        return _with_mirror_status(_with_empty_hint(args, _finish(args, regering_statistik(_filters(args), args.gruppering), "grupper")))
    if command == "kedja":
        return get_lagstiftningskedja(_need_url(args.url))
    if command == "arenden":
        query = {
            "sok": _check_text(args.sok, "--sok", 200),
            "departement": _check_text(args.departement, "--departement", 60),
            "statsrad": _check_text(args.statsrad, "--statsrad", 60),
            "diarienummer": _check_text(args.diarienummer, "--diarienummer", 40),
            "from": _check_date(args.from_, "--from"),
            "tom": _check_date(args.tom, "--tom"),
            "ar": _check_int(args.ar, "--ar", 2000, 2100),
            "vecka": _check_int(args.vecka, "--vecka", 1, 53),
        }
        _paging(args, query)
        if not query.get("alla"):
            query["antal"] = _check_int(args.antal, "--antal", 1, 200)
            query["offset"] = _check_int(args.offset, "--offset", 0, None)
        return _with_mirror_status(_finish(args, search_regeringsarenden(query), "arenden"))
    if command == "referens":
        return regering_referens(bool(args.amnen))
    if command == "cache":
        if args.rensa:
            return {"cache_katalog": CACHE_DIR, "rensade_filer": cache_clear()}
        entries = cache_entries()
        return {
            "cache_katalog": CACHE_DIR,
            "ttl_timmar": LIST_TTL // HOUR,
            "antal_filer": len(entries),
            "totalt_bytes": sum(entry["storlek_bytes"] for entry in entries),
            "filer": entries,
        }
    raise InputError("Ange ett underkommando: sok, nytt, dokument, bilagor, hamta, remisser, statistik, kedja, arenden, referens eller cache.", "Kör 'regeringen.py --help'.")


def emit(document: Any) -> None:
    sys.stdout.write(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.flush()


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass
    try:
        args = build_parser().parse_args(argv)
        STATE["read_cache"] = not getattr(args, "ingen_cache", False)
        emit(run_command(args))
        return 0
    except CliError as error:
        emit(error.as_json())
        return error.exit_code
    except KeyboardInterrupt:
        emit({"fel": {"typ": "kalla", "meddelande": "Avbrutet.", "atgard": "Kör kommandot igen."}})
        return 5
    except Exception as error:  # last resort: never show a traceback
        emit({"fel": {"typ": "kalla", "meddelande": "Oväntat fel: %s: %s" % (type(error).__name__, error), "atgard": SOURCE_HINT}})
        return 5


if __name__ == "__main__":
    sys.exit(main())
