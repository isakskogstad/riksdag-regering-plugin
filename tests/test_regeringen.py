"""Offline tests for skills/regeringen/scripts/regeringen.py (standard library only).

Run from the project root:  python3 -m unittest discover -s tests
The network layer is replaced by fixtures, so nothing here contacts g0v.se.
"""
from __future__ import annotations

import contextlib
import http.server
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, os.pardir, "skills", "regeringen", "scripts", "regeringen.py")

spec = importlib.util.spec_from_file_location("regeringen_script", SCRIPT)
rg = importlib.util.module_from_spec(spec)
sys.modules["regeringen_script"] = rg
spec.loader.exec_module(rg)

CODES = {
    "1285": "Finansdepartementet",
    "1294": "Utbildningsdepartementet",
    "1293": "Statsrådsberedningen",
    "2608": "Elisabeth Svantesson",
    "1274": "Skatter",
}

PRESS = [
    {"title": "Ny skola i Kiruna", "url": "/pressmeddelanden/2026/11/ny-skola/", "published": "2026-11-20",
     "senders": ["1294"], "categories": [], "summary": "Regeringen satsar.", "attachments": [{"name": "stor.pdf", "url": "/contentassets/x/stor.pdf"}]},
    {"title": "Sänkt skatt på arbete", "url": "/pressmeddelanden/2026/10/sankt-skatt/", "published": "2026-10-05",
     "updated": "2026-10-06", "senders": ["1285", "2608"], "categories": ["1274"], "summary": "Förslaget gäller även skola och förskola."},
    {"title": "Budgeten för 2025", "url": "/pressmeddelanden/2025/09/budget/", "published": "2025-09-20",
     "senders": ["1285", "1293"], "summary": None},
    {"title": "", "url": "/trasig/", "published": "2026-01-01"},
]
PROPS = [
    {"title": "En ny skollag", "url": "/rattsliga-dokument/proposition/2026/03/skollag/", "published": "2026-03-10",
     "senders": ["1294"], "summary": ""},
]


class FakeNet:
    """Maps URL suffixes to fixture data and counts requests."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    def fetch_json(self, url, timeout=0):
        self.requests.append(url)
        for suffix, value in self.routes.items():
            if url.endswith(suffix):
                if isinstance(value, Exception):
                    raise value
                return value, 100, 10
        return None, 0, 0

    def fetch_text(self, url, timeout=0):
        self.requests.append(url)
        for suffix, value in self.routes.items():
            if url.endswith(suffix):
                return value
        return None


class BaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rg-test-")
        self.saved = (rg.CACHE_DIR, dict(rg.STATE), rg.fetch_json, rg.fetch_text)
        rg.CACHE_DIR = os.path.join(self.tmp, "cache")
        rg.STATE["read_cache"] = True
        rg.STATE["quiet"] = True

    def tearDown(self):
        rg.CACHE_DIR, state, rg.fetch_json, rg.fetch_text = self.saved
        rg.STATE.update(state)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def use(self, routes):
        net = FakeNet(routes)
        rg.fetch_json = net.fetch_json
        rg.fetch_text = net.fetch_text
        return net

    def base_routes(self, **extra):
        routes = {"api/codes.json": CODES, "pressmeddelanden.json": PRESS, "rattsliga-dokument/proposition.json": PROPS}
        routes.update(extra)
        return routes


class TypeTable(unittest.TestCase):
    def test_default_types_exist(self):
        for key in rg.DEFAULT_TYPER:
            self.assertIn(key, rg.REGERING_TYPER)
        self.assertEqual(len(rg.DEFAULT_TYPER), 12)


class ToPath(unittest.TestCase):
    def test_accepts(self):
        cases = {
            "https://www.regeringen.se/pressmeddelanden/2026/11/ny-skola/": "/pressmeddelanden/2026/11/ny-skola",
            "http://regeringen.se/pressmeddelanden/2026/11/ny-skola": "/pressmeddelanden/2026/11/ny-skola",
            "https://g0v.se/pressmeddelanden/2026/11/ny-skola.md": "/pressmeddelanden/2026/11/ny-skola",
            "/pressmeddelanden/2026/11/ny-skola/?utm=x#top": "/pressmeddelanden/2026/11/ny-skola",
            "pressmeddelanden/2026/11/ny-skola": "/pressmeddelanden/2026/11/ny-skola",
            "  /a/b.json  ": "/a/b",
        }
        for given, expected in cases.items():
            self.assertEqual(rg.to_path(given), expected, given)

    def test_rejects(self):
        for bad in ("https://example.com/x", "https://evil.se/regeringen.se/x", "https://www.regeringen.se/", "/",
                    "/../etc/passwd", "/a/../b", "https://www.regeringen.se.evil.com/x", "/a b/c", "/a\\b"):
            with self.assertRaises(rg.InputError, msg=bad):
                rg.to_path(bad)


class TextHelpers(unittest.TestCase):
    def test_designation_key(self):
        self.assertEqual(rg.designation_key("Prop.  2025/26:7"), rg.designation_key("prop 2025/26:7"))
        self.assertEqual(rg.designation_key("Prop. 2025/26:7"), "prop2025/26:7")
        self.assertNotEqual(rg.designation_key("Prop. 2025/26:7"), rg.designation_key("Prop. 2025/26:70"))

    def test_slice_text_windows_reassemble(self):
        text = "Första meningen. " * 40 + "\nNytt stycke här. " * 20
        first = rg.slice_text(text, 0, 200)
        self.assertLessEqual(len(first["text"]), 200)
        self.assertEqual(first["total_chars"], len(text))
        self.assertIn("next_offset", first)
        collected, offset = "", 0
        while True:
            part = rg.slice_text(text, offset, 200)
            collected += part["text"]
            if "next_offset" not in part:
                break
            offset = part["next_offset"]
        self.assertEqual(collected, text)

    def test_slice_text_edges(self):
        past_end = rg.slice_text("abc", 99, 10)
        self.assertEqual((past_end["text"], past_end["offset"]), ("", 3))
        self.assertIn("efter textens slut", past_end["notering"])
        self.assertEqual(rg.slice_text("abc", -5, 10)["text"], "abc")

    def test_html_and_entities(self):
        self.assertEqual(rg.decode_entities("godk&auml;nner &#229; &#xE5; &amp; &lt;"), "godkänner å å & <")
        self.assertEqual(rg.decode_entities("&okand; &#0;"), "&okand; &#0;")
        html = "<style>p{}</style><h1>Rubrik</h1><p>Första <b>stycket</b>.</p><script>x()</script><p>Andra<br/>raden</p>"
        self.assertEqual(rg.html_to_text(html), "Rubrik\nFörsta stycket.\nAndra\nraden")
        self.assertEqual(rg.html_to_text(None), "")

    def test_excerpt(self):
        self.assertEqual(rg.excerpt("<p>Kort</p>"), "Kort")
        self.assertIsNone(rg.excerpt("   "))
        long = rg.excerpt("ord " * 200, 50)
        self.assertTrue(long.endswith("…"))
        self.assertLessEqual(len(long), 51)

    def test_compact_keeps_top_level_lists(self):
        out = rg.compact({"a": None, "b": "", "c": [], "d": {"e": None}, "f": [{"g": None}, {"h": 0}], "i": False})
        self.assertEqual(out, {"c": [], "f": [{"h": 0}], "i": False})


class Search(BaseCase):
    two = ["pressmeddelanden", "propositioner"]

    def titles(self, result):
        return [doc["titel"] for doc in result["dokument"]]

    def test_every_word_title_hits_first_then_newest(self):
        self.use(self.base_routes())
        result = rg.search_regering({"sok": "SKOLA", "typer": self.two})
        self.assertEqual(result["traffar"], 2)
        self.assertEqual(self.titles(result), ["Ny skola i Kiruna", "Sänkt skatt på arbete"])
        narrower = rg.search_regering({"sok": "skola skatt", "typer": self.two})
        self.assertEqual(self.titles(narrower), ["Sänkt skatt på arbete"])

    def test_title_hit_outranks_newer_summary_hit(self):
        items = [
            {"title": "Något annat", "url": "/p/nyare/", "published": "2026-12-01", "summary": "handlar om skola"},
            {"title": "Skola", "url": "/p/aldre/", "published": "2020-01-01"},
        ]
        self.use(self.base_routes(**{"pressmeddelanden.json": items}))
        result = rg.search_regering({"sok": "skola", "typer": ["pressmeddelanden"]})
        self.assertEqual(self.titles(result), ["Skola", "Något annat"])

    def test_no_query_lists_newest_across_types(self):
        self.use(self.base_routes())
        result = rg.search_regering({"typer": self.two})
        self.assertEqual([d["publicerad"] for d in result["dokument"]], ["2026-11-20", "2026-10-05", "2026-03-10", "2025-09-20"])
        self.assertEqual(result["dokument"][2]["typ"], "propositioner")

    def test_presentation_fields(self):
        self.use(self.base_routes())
        result = rg.search_regering({"sok": "sänkt", "typer": ["pressmeddelanden"]})
        self.assertEqual(result["dokument"][0], {
            "titel": "Sänkt skatt på arbete", "typ": "pressmeddelanden", "publicerad": "2026-10-05",
            "uppdaterad": "2026-10-06", "departement": ["Finansdepartementet"], "avsandare": ["Elisabeth Svantesson"],
            "amnen": ["Skatter"], "sammanfattning": "Förslaget gäller även skola och förskola.",
            "url": "https://www.regeringen.se/pressmeddelanden/2026/10/sankt-skatt/",
        })

    def test_department_and_date_filters(self):
        self.use(self.base_routes())
        by_dept = rg.search_regering({"departement": "finans", "typer": self.two})
        self.assertEqual(self.titles(by_dept), ["Sänkt skatt på arbete", "Budgeten för 2025"])
        by_date = rg.search_regering({"from": "2026-01-01", "tom": "2026-10-31", "typer": self.two})
        self.assertEqual([d["publicerad"] for d in by_date["dokument"]], ["2026-10-05", "2026-03-10"])

    def test_paging(self):
        self.use(self.base_routes())
        first = rg.search_regering({"typer": self.two, "antal": 3})
        self.assertEqual((first["traffar"], first["visar"], first["nasta_offset"]), (4, 3, 3))
        second = rg.search_regering({"typer": self.two, "antal": 3, "offset": 3})
        self.assertEqual(second["visar"], 1)
        self.assertNotIn("nasta_offset", second)

    def test_empty_result_keeps_lists(self):
        self.use(self.base_routes())
        result = rg.search_regering({"sok": "finnsinte", "typer": self.two})
        self.assertEqual((result["traffar"], result["dokument"], result["kunde_inte_hamtas"]), (0, [], []))

    def test_designation_search_ignores_spacing_and_dot(self):
        with_ids = [
            {"title": "Förbättrat stöd i skolan", "url": "/rattsliga-dokument/proposition/2026/03/prop.-202526195",
             "published": "2026-03-17", "senders": ["1294"], "id": "Prop. 2025/26:195", "chains": ["abc"]},
            {"title": "En ny skollag", "url": "/rattsliga-dokument/proposition/2026/03/skollag/", "published": "2026-03-10",
             "id": None, "chains": []},
        ]
        self.use(self.base_routes(**{"rattsliga-dokument/proposition.json": with_ids}))
        for query in ("prop. 2025/26:195", "Prop 2025/26:195", "PROP.2025/26:195"):
            result = rg.search_regering({"sok": query, "typer": ["propositioner"]})
            self.assertEqual([d["beteckning"] for d in result["dokument"]], ["Prop. 2025/26:195"], query)
            self.assertTrue(result["dokument"][0]["har_lagstiftningskedja"])
        plain = rg.search_regering({"sok": "skollag", "typer": ["propositioner"]})
        self.assertNotIn("har_lagstiftningskedja", plain["dokument"][0])
        self.assertNotIn("beteckning", plain["dokument"][0])

    def test_unknown_type_lists_valid_keys(self):
        self.use(self.base_routes())
        with self.assertRaises(rg.InputError) as caught:
            rg.search_regering({"typer": ["hittepa"]})
        self.assertIn("pressmeddelanden", caught.exception.meddelande)

    def test_partial_failure_is_reported(self):
        self.use(self.base_routes(**{"rattsliga-dokument/proposition.json": rg.UpstreamError("Källan svarade 503", "u")}))
        result = rg.search_regering({"sok": "skola", "typer": self.two})
        self.assertEqual(result["kunde_inte_hamtas"], ["propositioner"])
        self.assertEqual(result["traffar"], 2)

    def test_all_lists_failing_raises_instead_of_empty_result(self):
        err = rg.NetworkError("blockerat", "https://g0v.se/x.json")
        self.use(self.base_routes(**{"pressmeddelanden.json": err, "rattsliga-dokument/proposition.json": err}))
        with self.assertRaises(rg.NetworkError):
            rg.search_regering({"typer": self.two})

    def test_only_requested_types_are_downloaded(self):
        net = self.use(self.base_routes())
        rg.search_regering({"sok": "skola", "typer": ["pressmeddelanden"]})
        self.assertEqual([u for u in net.requests if u.endswith(".json") and "codes" not in u],
                         ["https://g0v.se/pressmeddelanden.json"])


class Statistik(BaseCase):
    two = ["pressmeddelanden", "propositioner"]

    def test_per_department_counts_each_sender_once(self):
        self.use(self.base_routes())
        result = rg.regering_statistik({"typer": self.two}, "departement")
        self.assertEqual(result["antal_dokument"], 4)
        self.assertEqual(result["grupper"], [
            {"grupp": "Finansdepartementet", "antal": 2},
            {"grupp": "Utbildningsdepartementet", "antal": 2},
            {"grupp": "Statsrådsberedningen", "antal": 1},
        ])

    def test_per_type_largest_first(self):
        self.use(self.base_routes())
        result = rg.regering_statistik({"typer": self.two}, "typ")
        self.assertEqual(result["grupper"], [{"grupp": "pressmeddelanden", "antal": 3}, {"grupp": "propositioner", "antal": 1}])

    def test_per_year_and_month_chronological_with_filter(self):
        self.use(self.base_routes())
        per_year = rg.regering_statistik({"typer": self.two}, "ar")
        self.assertEqual(per_year["grupper"], [{"grupp": "2025", "antal": 1}, {"grupp": "2026", "antal": 3}])
        per_month = rg.regering_statistik({"typer": self.two, "sok": "skola"}, "manad")
        self.assertEqual(per_month["grupper"], [{"grupp": "2026-10", "antal": 1}, {"grupp": "2026-11", "antal": 1}])

    def test_swedish_letters_sort_after_z(self):
        codes = dict(CODES, **{"9001": "Östra departementet", "9002": "Zebradepartementet"})
        items = [
            {"title": "a", "url": "/a/", "published": "2026-01-01", "senders": ["9001"]},
            {"title": "b", "url": "/b/", "published": "2026-01-01", "senders": ["9002"]},
        ]
        self.use({"api/codes.json": codes, "pressmeddelanden.json": items})
        result = rg.regering_statistik({"typer": ["pressmeddelanden"]}, "departement")
        self.assertEqual([g["grupp"] for g in result["grupper"]], ["Zebradepartementet", "Östra departementet"])

    def test_no_department_label(self):
        self.use(self.base_routes(**{"pressmeddelanden.json": [{"title": "x", "url": "/x/", "published": "2026-01-01"}]}))
        result = rg.regering_statistik({"typer": ["pressmeddelanden"]}, "departement")
        self.assertEqual(result["grupper"], [{"grupp": "(inget departement angivet)", "antal": 1}])


class Dokument(BaseCase):
    markdown = "# Ny skola i Kiruna\n\n" + "Brödtext med innehåll. " * 60

    def test_window_and_continuation(self):
        net = self.use({"/pressmeddelanden/2026/11/ny-skola.md": self.markdown})
        result = rg.get_regering_dokument("https://www.regeringen.se/pressmeddelanden/2026/11/ny-skola/", 0, 500)
        self.assertEqual(net.requests[0], "https://g0v.se/pressmeddelanden/2026/11/ny-skola.md")
        self.assertEqual(result["titel"], "Ny skola i Kiruna")
        self.assertEqual(result["url"], "https://www.regeringen.se/pressmeddelanden/2026/11/ny-skola/")
        self.assertLessEqual(len(result["text"]), 500)
        rest = rg.get_regering_dokument("/pressmeddelanden/2026/11/ny-skola/", result["next_offset"], 50000)
        self.assertEqual(result["text"] + rest["text"], self.markdown.strip())
        self.assertNotIn("next_offset", rest)
        # The second read came from the disk cache.
        self.assertEqual(len([u for u in net.requests if u.endswith(".md")]), 1)

    def test_missing_page_and_html_error_page(self):
        self.use({"/finns/html.md": "<!DOCTYPE html><html>404</html>"})
        for path in ("/finns/inte", "/finns/html"):
            with self.assertRaises(rg.NotFoundError):
                rg.get_regering_dokument(path)

    def test_rejects_foreign_host(self):
        with self.assertRaises(rg.InputError):
            rg.get_regering_dokument("https://example.com/x")


class Kedja(BaseCase):
    chains = {"chains": {"abc": {"phases": [{"name": "Lagstiftning i Sverige", "ongoing": True, "actors": [{"name": "Regeringen", "stages": [
        {"type": "1331", "documents": [{"url": "/rattsliga-dokument/statens-offentliga-utredningar/2025/04/sou-202544/"}]},
        {"type": "1329", "documents": [{"url": "/rattsliga-dokument/proposition/2026/03/prop.-202526195"}]},
        {"type": "riksdagsbeslut", "documents": [{"url": "https://www.riksdagen.se/sv/x_hd01ubu24/", "title": "Betänkande 2025/26:UbU24", "inferred": True}]},
    ]}]}]}}}

    def routes(self):
        return self.base_routes(**{
            "api/codes.json": dict(CODES, **{"1331": "Statens offentliga utredningar", "1329": "Proposition"}),
            "api/chains.json": self.chains,
            "rattsliga-dokument/proposition.json": [{"title": "Förbättrat stöd i skolan", "url": "/rattsliga-dokument/proposition/2026/03/prop.-202526195",
                                                      "published": "2026-03-17", "id": "Prop. 2025/26:195"}],
            "rattsliga-dokument/statens-offentliga-utredningar.json": [{"title": "Förbättrat stöd i skolan (SOU)",
                "url": "/rattsliga-dokument/statens-offentliga-utredningar/2025/04/sou-202544/", "published": "2025-04-08", "id": "SOU 2025:44"}],
        })

    def test_chain_with_stage_names_titles_and_designations(self):
        self.use(self.routes())
        result = rg.get_lagstiftningskedja("https://www.regeringen.se/rattsliga-dokument/proposition/2026/03/prop.-202526195/")
        self.assertEqual(result["antal_kedjor"], 1)
        phase = result["kedjor"][0]["faser"][0]
        self.assertEqual((phase["fas"], phase["pagaende"]), ("Lagstiftning i Sverige", True))
        steps = phase["aktorer"][0]["steg"]
        self.assertEqual([s["steg"] for s in steps], ["Statens offentliga utredningar", "Proposition", "Riksdagsbeslut"])
        self.assertEqual(steps[0]["dokument"][0], {
            "titel": "Förbättrat stöd i skolan (SOU)", "beteckning": "SOU 2025:44", "datum": "2025-04-08",
            "url": "https://www.regeringen.se/rattsliga-dokument/statens-offentliga-utredningar/2025/04/sou-202544/"})
        self.assertTrue(steps[1]["dokument"][0]["efterfragat"])
        self.assertEqual(steps[2]["dokument"][0], {"titel": "Betänkande 2025/26:UbU24", "url": "https://www.riksdagen.se/sv/x_hd01ubu24/", "harledd": True})

    def test_chain_survives_failed_title_list(self):
        routes = self.routes()
        routes["rattsliga-dokument/statens-offentliga-utredningar.json"] = rg.UpstreamError("503", "u")
        self.use(routes)
        result = rg.get_lagstiftningskedja("/rattsliga-dokument/proposition/2026/03/prop.-202526195")
        self.assertTrue(result["kedjor"][0]["faser"][0]["aktorer"][0]["steg"][0]["dokument"][0]["url"].endswith("sou-202544/"))

    def test_not_in_any_chain(self):
        self.use(self.routes())
        with self.assertRaises(rg.NotFoundError) as caught:
            rg.get_lagstiftningskedja("/pressmeddelanden/2026/11/ny-skola/")
        self.assertIn("har_lagstiftningskedja", caught.exception.atgard)

    def test_chains_are_downloaded_once_and_indexed_on_disk(self):
        net = self.use(self.routes())
        rg.get_lagstiftningskedja("/rattsliga-dokument/proposition/2026/03/prop.-202526195")
        rg.get_lagstiftningskedja("/rattsliga-dokument/statens-offentliga-utredningar/2025/04/sou-202544")
        self.assertEqual(len([u for u in net.requests if "chains.json" in u]), 1)
        index = rg.cache_get("chains.json", 3600)
        self.assertEqual(index["byPath"]["/rattsliga-dokument/proposition/2026/03/prop.-202526195"], ["abc"])
        self.assertNotIn("https://www.riksdagen.se/sv/x_hd01ubu24", " ".join(index["byPath"]))


class Arenden(BaseCase):
    data = [
        {"source": "/regeringsarenden/regeringsarenden-vecka-45-2025/", "department": "Finansdepartementet", "minister": "Elisabeth Svantesson",
         "title": "Begäran att få ta del av handling", "agenda_number": "I:2", "journal_ids": ["Fi2025/01893"], "responsible_official": "A B", "meeting_date": "2025-11-06"},
        {"source": "/regeringsarenden/regeringsarenden-vecka-48-2026/", "department": "Utbildningsdepartementet", "minister": "Simona Mohamsson",
         "title": "Uppdrag till Statens skolverket om betyg", "agenda_number": "II:1", "journal_ids": ["U2026/02011", "U2026/01000"], "meeting_date": "2026-11-26"},
        {"source": "/regeringsarenden/regeringsarenden-vecka-48-2026/", "department": "Finansdepartementet", "title": "Uppdrag till Skatteverket",
         "agenda_number": "I:1", "journal_ids": [], "meeting_date": None},
        {"title": None},
    ]

    def test_newest_first_and_coverage(self):
        self.use({"api/regeringsarenden.json": self.data})
        result = rg.search_regeringsarenden({})
        self.assertEqual(result["traffar"], 3)
        self.assertEqual(result["tacker_sammantraden"], {"from": "2025-11-06", "tom": "2026-11-26"})
        self.assertEqual(result["arenden"][0], {
            "arende": "Uppdrag till Statens skolverket om betyg", "sammantrade": "2026-11-26", "departement": "Utbildningsdepartementet",
            "statsrad": "Simona Mohamsson", "arendenummer": "II:1", "diarienummer": ["U2026/02011", "U2026/01000"],
            "forteckning": "https://www.regeringen.se/regeringsarenden/regeringsarenden-vecka-48-2026/"})

    def test_filters(self):
        self.use({"api/regeringsarenden.json": self.data})
        count = lambda **q: rg.search_regeringsarenden(q)["traffar"]  # noqa: E731
        self.assertEqual(count(sok="uppdrag betyg"), 1)
        self.assertEqual(count(departement="finans"), 2)
        self.assertEqual(count(statsrad="svantesson"), 1)
        self.assertEqual(count(diarienummer="U2026/"), 1)
        self.assertEqual(count(diarienummer="u2026 / 02011".replace(" ", "")), 1)
        self.assertEqual(count(**{"from": "2026-01-01"}), 1)
        self.assertEqual(count(tom="2025-12-31"), 1)

    def test_paging_and_empty(self):
        self.use({"api/regeringsarenden.json": self.data})
        self.assertEqual(rg.search_regeringsarenden({"antal": 2})["nasta_offset"], 2)
        empty = rg.search_regeringsarenden({"sok": "finnsinte"})
        self.assertEqual((empty["traffar"], empty["arenden"]), (0, []))


class DiskCache(BaseCase):
    def test_round_trip_and_atomic_file(self):
        self.assertTrue(rg.cache_put("lista-x.json", [{"a": 1}], {"raw_bytes": 5}))
        self.assertEqual(rg.cache_get("lista-x.json", 60), [{"a": 1}])
        names = os.listdir(rg.CACHE_DIR)
        self.assertEqual(names, ["lista-x.json"])  # no temp files left behind
        with open(os.path.join(rg.CACHE_DIR, "lista-x.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["v"], rg.CACHE_VERSION)

    def test_ttl_expiry(self):
        rg.cache_put("t.json", {"x": 1}, now=1_000_000)
        self.assertEqual(rg.cache_get("t.json", 6 * 3600, now=1_000_000 + 6 * 3600 - 1), {"x": 1})
        self.assertIsNone(rg.cache_get("t.json", 6 * 3600, now=1_000_000 + 6 * 3600 + 1))

    def test_old_cache_version_is_ignored(self):
        os.makedirs(rg.CACHE_DIR)
        with open(os.path.join(rg.CACHE_DIR, "lista-old.json"), "w", encoding="utf-8") as handle:
            json.dump({"v": rg.CACHE_VERSION - 1, "saved": 1e12, "data": [{"title": "gammal"}]}, handle)
        self.assertIsNone(rg.cache_get("lista-old.json", 10 ** 15))
        self.assertGreater(rg.CACHE_VERSION, 1)
        # ...and a list cached in the old format is downloaded again.
        net = self.use(self.base_routes())
        with open(os.path.join(rg.CACHE_DIR, "lista-pressmeddelanden.json"), "w", encoding="utf-8") as handle:
            json.dump({"v": 1, "saved": 4e9, "data": []}, handle)
        result = rg.search_regering({"typer": ["pressmeddelanden"]})
        self.assertEqual(result["traffar"], 3)
        self.assertEqual(len([u for u in net.requests if u.endswith("pressmeddelanden.json")]), 1)

    def test_corrupt_and_foreign_files_are_ignored(self):
        os.makedirs(rg.CACHE_DIR)
        for name, content in (("bad.json", "{not json"), ("empty.json", ""), ("list.json", "[1,2]"),
                              ("old.json", '{"v": 99, "saved": 1, "data": []}'), ("nosave.json", '{"v": 1, "data": []}')):
            with open(os.path.join(rg.CACHE_DIR, name), "w", encoding="utf-8") as handle:
                handle.write(content)
            self.assertIsNone(rg.cache_get(name, 10 ** 12), name)

    def test_corrupt_list_cache_triggers_redownload(self):
        net = self.use(self.base_routes())
        rg.search_regering({"typer": ["pressmeddelanden"]})
        with open(os.path.join(rg.CACHE_DIR, "lista-pressmeddelanden.json"), "w", encoding="utf-8") as handle:
            handle.write("{broken")
        rg.search_regering({"typer": ["pressmeddelanden"]})
        self.assertEqual(len([u for u in net.requests if u.endswith("pressmeddelanden.json")]), 2)

    def test_warm_run_uses_cache_and_ingen_cache_refreshes(self):
        net = self.use(self.base_routes())
        rg.search_regering({"sok": "skola", "typer": ["pressmeddelanden"]})
        rg.search_regering({"sok": "skatt", "typer": ["pressmeddelanden"]})
        self.assertEqual(len([u for u in net.requests if u.endswith("pressmeddelanden.json")]), 1)
        rg.STATE["read_cache"] = False
        rg.search_regering({"sok": "skola", "typer": ["pressmeddelanden"]})
        self.assertEqual(len([u for u in net.requests if u.endswith("pressmeddelanden.json")]), 2)

    def test_slim_list_drops_attachments_and_broken_items(self):
        self.use(self.base_routes())
        rg.search_regering({"typer": ["pressmeddelanden"]})
        cached = rg.cache_get("lista-pressmeddelanden.json", 60)
        self.assertEqual(len(cached), 3)  # the item without a title is dropped
        self.assertNotIn("shortcuts", cached[0])
        self.assertEqual(set(cached[0]), {"title", "url", "published", "senders", "summary", "attachments"})
        self.assertEqual(cached[0]["attachments"], [["stor.pdf", "/contentassets/x/stor.pdf"]])

    def test_unwritable_cache_dir_is_not_fatal(self):
        blocker = os.path.join(self.tmp, "file")
        with open(blocker, "w", encoding="utf-8") as handle:
            handle.write("x")
        rg.CACHE_DIR = os.path.join(blocker, "sub")  # cannot be created below a regular file
        self.assertFalse(rg.cache_put("a.json", [1]))
        self.assertIsNone(rg.cache_get("a.json", 60))
        self.use(self.base_routes())
        result = rg.search_regering({"sok": "skola", "typer": ["pressmeddelanden"]})
        self.assertEqual(result["traffar"], 2)

    def test_symlinked_cache_dir_is_refused(self):
        if not hasattr(os, "symlink"):
            self.skipTest("no symlinks")
        target = os.path.join(self.tmp, "target")
        os.makedirs(target)
        os.symlink(target, rg.CACHE_DIR)
        self.assertFalse(rg.cache_put("a.json", [1]))
        self.assertEqual(os.listdir(target), [])

    def test_entries_and_clear(self):
        rg.cache_put("lista-a.json", [1, 2, 3])
        rg.cache_put("codes.json", {"1": "x"})
        entries = rg.cache_entries()
        self.assertEqual([e["fil"] for e in entries], ["codes.json", "lista-a.json"])
        self.assertTrue(all(e["storlek_bytes"] > 0 and e["alder_sekunder"] >= 0 for e in entries))
        self.assertEqual(rg.cache_clear(), 2)
        self.assertEqual(rg.cache_entries(), [])


class _Handler(http.server.BaseHTTPRequestHandler):
    status = 200

    def do_GET(self):  # noqa: N802
        self.send_response(type(self).status)
        self.end_headers()
        self.wfile.write(b"[]")

    def log_message(self, *args):
        pass


class HttpErrors(unittest.TestCase):
    """Classification of failures, against a throw-away server on 127.0.0.1 (no outside network)."""

    def serve(self, status):
        handler = type("H", (_Handler,), {"status": status})
        server = http.server.HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        return "http://127.0.0.1:%d/x.json" % server.server_port

    def setUp(self):
        saved = rg.time.sleep
        rg.time.sleep = lambda _seconds: None
        self.addCleanup(setattr, rg.time, "sleep", saved)

    def test_proxy_forbidden_is_network_error(self):
        url = self.serve(403)
        with self.assertRaises(rg.NetworkError) as caught:
            rg.http_get(url)
        self.assertEqual(caught.exception.url, url)
        self.assertIn("g0v.se", caught.exception.atgard)

    def test_server_error_is_source_error_after_retries(self):
        url = self.serve(503)
        with self.assertRaises(rg.UpstreamError) as caught:
            rg.http_get(url)
        self.assertEqual(caught.exception.exit_code, 5)

    def test_not_found_returns_none(self):
        status, body, _wire = rg.http_get(self.serve(404))
        self.assertEqual((status, body), (404, b""))

    def test_connection_refused_is_network_error(self):
        with self.assertRaises(rg.NetworkError):
            rg.http_get("http://127.0.0.1:9/x.json")

    def test_ok_body_is_returned(self):
        data, raw, _wire = rg.fetch_json(self.serve(200))
        self.assertEqual((data, raw), ([], 2))


class Cli(BaseCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rg.main(list(argv))
        return code, json.loads(out.getvalue())

    def test_input_errors_are_json_with_exit_2(self):
        for argv in (("sok", "--typer", "hej"), ("sok", "--from", "2025"), ("sok", "--antal", "0"), ("sok", "--antal", "abc"),
                     ("statistik",), ("statistik", "--gruppering", "vecka"), ("dokument", "https://example.com/x"),
                     ("arenden", "--antal", "201"), ("dokument", "/x/y", "--max-tecken", "10"), ("nonsens",), ()):
            code, doc = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(doc["fel"]["typ"], "indata", argv)

    def test_typer_comma_separated_repeated_and_deduplicated(self):
        self.assertEqual(rg.parse_typer(["propositioner,sou", "sou", " ds "]), ["propositioner", "sou", "ds"])
        self.assertIsNone(rg.parse_typer(None))
        with self.assertRaises(rg.InputError) as caught:
            rg.parse_typer(["sou,hej"])
        self.assertIn("hej", caught.exception.meddelande)

    def test_sok_end_to_end(self):
        self.use(self.base_routes())
        code, doc = self.run_cli("sok", "--sok", "skola", "--typer", "pressmeddelanden,propositioner", "--antal", "1")
        self.assertEqual(code, 0)
        self.assertEqual((doc["traffar"], doc["visar"], doc["nasta_offset"]), (2, 1, 1))

    def test_missing_document_exit_3(self):
        self.use({})
        code, doc = self.run_cli("dokument", "/finns/inte")
        self.assertEqual((code, doc["fel"]["typ"]), (3, "saknas"))
        self.assertTrue(doc["fel"]["url"].startswith("https://g0v.se/"))

    def test_network_error_json_and_exit_4(self):
        self.use(self.base_routes(**{"api/codes.json": rg.NetworkError("Kunde inte nå g0v.se", "https://g0v.se/api/codes.json")}))
        code, doc = self.run_cli("sok", "--typer", "sou")
        self.assertEqual(code, 4)
        self.assertEqual(doc["fel"]["typ"], "natverk")
        self.assertEqual(doc["fel"]["url"], "https://g0v.se/api/codes.json")
        self.assertIn("lägg till g0v.se", doc["fel"]["atgard"])

    def test_cache_subcommand(self):
        rg.cache_put("lista-a.json", [1])
        code, doc = self.run_cli("cache")
        self.assertEqual((code, doc["antal_filer"]), (0, 1))
        code, doc = self.run_cli("cache", "--rensa")
        self.assertEqual((code, doc["rensade_filer"]), (0, 1))
        self.assertEqual(rg.cache_entries(), [])

    def test_unexpected_exception_never_prints_traceback(self):
        def boom(_query):
            raise RuntimeError("kaboom")

        saved = rg.search_regering
        rg.search_regering = boom
        try:
            code, doc = self.run_cli("sok")
        finally:
            rg.search_regering = saved
        self.assertEqual((code, doc["fel"]["typ"]), (5, "kalla"))
        self.assertIn("kaboom", doc["fel"]["meddelande"])


class Designations(unittest.TestCase):
    def test_diarienummer_goes_to_its_own_field(self):
        n = rg.normalize_id
        self.assertEqual(n("Diarienummer: Ju2015/04825"), (None, "Ju2015/04825"))
        self.assertEqual(n("Diarienummer: M2018/00217, M2018/00221"), (None, "M2018/00217, M2018/00221"))
        self.assertEqual(n("Dnr M2016/01191/R"), (None, "M2016/01191/R"))
        self.assertEqual(n("Fi2019/00980"), (None, "Fi2019/00980"))
        self.assertEqual(n("Dir. LI2025/01945"), (None, "LI2025/01945"))
        self.assertEqual(n("Diarienummer:"), (None, None))
        self.assertEqual(n(None), (None, None))

    def test_designations_get_canonical_spelling(self):
        n = rg.normalize_id
        for raw, expected in {
            "Prop. 2025/26:1": "Prop. 2025/26:1", "prop. 2025/26:16": "Prop. 2025/26:16", "Prop 2025/26:7": "Prop. 2025/26:7",
            "prop.  1999/2000:56": "Prop. 1999/2000:56", "Skr.2003/04:130": "Skr. 2003/04:130", "SKR 1996/97:71": "Skr. 1996/97:71",
            "SOU 2026:19.": "SOU 2026:19", "sou 2025:44": "SOU 2025:44", "Dir 2006:13": "Dir. 2006:13", "Dir.2005:59": "Dir. 2005:59",
            "Ds 2025:12": "Ds 2025:12", "SÖ 1974:57-58": "SÖ 1974:57-58", "Diarienummer: SÖ 1921:40": "SÖ 1921:40",
            "Fm. 2016:1": "Fm 2016:1",
        }.items():
            self.assertEqual(n(raw), (expected, None), raw)

    def test_bare_numbers_borrow_the_prefix_of_their_type(self):
        self.assertEqual(rg.normalize_id("1995/96:226", "propositioner"), ("Prop. 1995/96:226", None))
        self.assertEqual(rg.normalize_id("2013:19", "ds"), ("Ds 2013:19", None))
        self.assertEqual(rg.normalize_id("2013:19", "tal"), ("2013:19", None))

    def test_presentation_uses_both_fields(self):
        item = {"title": "T", "url": "/x/", "published": "2026-01-01", "id": "Diarienummer: S2026/00001"}
        shown = rg.present(item, "remisser", {})
        self.assertEqual(shown["diarienummer"], "S2026/00001")
        self.assertNotIn("beteckning", rg.compact(shown))
        shown = rg.present(dict(item, id="prop 2025/26:7"), "propositioner", {})
        self.assertEqual(shown["beteckning"], "Prop. 2025/26:7")


NEWS = [
    {"title": "Skola först", "url": "/pressmeddelanden/2026/12/skola/", "published": "2026-12-02", "senders": ["1294", "2791"], "categories": ["2694"],
     "attachments": [{"name": "Faktablad (pdf 101 kB)", "url": "/contentassets/a/faktablad.pdf"}, {"name": "Bilaga (docx 2 MB)", "url": "/contentassets/b/bilaga.docx"}]},
    {"title": "Skatt på bensin", "url": "/pressmeddelanden/2026/11/bensin/", "published": "2026-11-20", "updated": "2026-12-01T10:00:00",
     "senders": ["1285", "2613"], "categories": ["2777", "2694"]},
    {"title": "Gammalt om jordbruk", "url": "/pressmeddelanden/2026/10/jordbruk/", "published": "2026-10-01", "senders": ["1291", "2626", "1296"], "categories": ["2802"]},
    {"title": "Utan avsändare", "url": "/pressmeddelanden/2026/09/x/", "published": "2026-09-01"},
]
NEWS_CODES = dict(CODES, **{"2791": "Simona Mohamsson", "2613": "Elisabeth Svantesson", "2626": "Peter Kullgren", "1291": "Klimat- och näringslivsdepartementet",
                            "1296": "Regeringen", "2694": "Skola", "2777": "Sveriges elförsörjning", "2802": "EU-gemensam jordbrukspolitik"})


class Filters(BaseCase):
    def setUp(self):
        super().setUp()
        self.use({"api/codes.json": NEWS_CODES, "pressmeddelanden.json": NEWS, "api/latest_updated.json": {"latest_updated": "2026-12-01 11:55:24", "items": 5}})

    def titles(self, **query):
        query.setdefault("typer", ["pressmeddelanden"])
        return [d["titel"] for d in rg.search_regering(query)["dokument"]]

    def test_statsrad_matches_person_names_not_departments(self):
        self.assertEqual(self.titles(statsrad="svantesson"), ["Skatt på bensin"])
        self.assertEqual(self.titles(statsrad="Mohamsson"), ["Skola först"])
        self.assertEqual(self.titles(statsrad="regeringen"), ["Gammalt om jordbruk"])
        self.assertEqual(self.titles(statsrad="Utbildningsdepartementet"), [])  # departments are not ministers
        self.assertEqual(self.titles(statsrad="utbildningsminister"), [])

    def test_amne_matches_topic_names(self):
        self.assertEqual(self.titles(amne="skola"), ["Skola först", "Skatt på bensin"])
        self.assertEqual(self.titles(amne="JORDBRUK"), ["Gammalt om jordbruk"])
        self.assertEqual(self.titles(amne="el", statsrad="svantesson"), ["Skatt på bensin"])

    def test_results_show_attachment_count_and_both_name_lists(self):
        first = rg.search_regering({"typer": ["pressmeddelanden"], "amne": "skola"})["dokument"][0]
        self.assertEqual(first["antal_bilagor"], 2)
        self.assertEqual(first["departement"], ["Utbildningsdepartementet"])
        self.assertEqual(first["avsandare"], ["Simona Mohamsson"])
        self.assertEqual(first["amnen"], ["Skola"])
        second = rg.search_regering({"typer": ["pressmeddelanden"], "amne": "skola"})["dokument"][1]
        self.assertNotIn("antal_bilagor", second)

    def test_new_groupings(self):
        stat = lambda g, **q: rg.regering_statistik(dict(typer=["pressmeddelanden"], **q), g)["grupper"]  # noqa: E731
        self.assertEqual(stat("statsrad"), [
            {"grupp": "(ingen statsrad angiven)", "antal": 1},
            {"grupp": "Elisabeth Svantesson", "antal": 1}, {"grupp": "Peter Kullgren", "antal": 1}, {"grupp": "Simona Mohamsson", "antal": 1}])
        self.assertEqual(stat("amne"), [
            {"grupp": "Skola", "antal": 2}, {"grupp": "(inget ämne angivet)", "antal": 1},
            {"grupp": "EU-gemensam jordbrukspolitik", "antal": 1}, {"grupp": "Sveriges elförsörjning", "antal": 1}])
        self.assertEqual(stat("statsrad", amne="skola"), [{"grupp": "Elisabeth Svantesson", "antal": 1}, {"grupp": "Simona Mohamsson", "antal": 1}])

    def test_referens_lists_ministers_and_optionally_topics(self):
        small = rg.regering_referens()
        self.assertEqual(small["statsrad_och_avsandare"], ["Elisabeth Svantesson", "Peter Kullgren", "Regeringen", "Simona Mohamsson"])
        self.assertIn("nytt", small["kommandon"])
        self.assertIn("hamta", small["kommandon"])
        self.assertNotIn("amnen", small)
        big = rg.regering_referens(amnen=True)
        self.assertEqual(big["amnen"], ["EU-gemensam jordbrukspolitik", "Skola", "Sveriges elförsörjning"])


class Nytt(BaseCase):
    def setUp(self):
        super().setUp()
        self.use({"api/codes.json": NEWS_CODES, "pressmeddelanden.json": NEWS, "api/latest_updated.json": {"latest_updated": "2026-12-01 11:55:24"}})
        self.saved_today = rg.stockholm_date
        rg.stockholm_date = lambda now_utc=None: "2026-12-03"

    def tearDown(self):
        rg.stockholm_date = self.saved_today
        super().tearDown()

    def test_default_is_seven_days_published_or_updated(self):
        result = rg.regering_nytt({"typer": ["pressmeddelanden"]})
        self.assertEqual((result["sedan"], result["tom"]), ("2026-11-26", "2026-12-03"))
        # "Skatt på bensin" was published 2026-11-20 but updated 2026-12-01, so it counts.
        self.assertEqual([d["titel"] for d in result["dokument"]], ["Skola först", "Skatt på bensin"])
        self.assertEqual(result["per_typ"], {"pressmeddelanden": 2})
        self.assertEqual(result["senast_uppdaterad"], "2026-12-01 11:55:24")

    def test_warns_when_the_mirror_lags_two_days_or_more(self):
        result = rg.regering_nytt({"typer": ["pressmeddelanden"]})
        self.assertIn("2026-12-01 11:55:24 (2 dygn sedan)", result["spegling_varning"])
        self.assertIn("https://www.regeringen.se/pressmeddelanden/", result["spegling_varning"])
        self.assertIn("spegling_varning", rg.regering_referens())

    def test_no_warning_when_the_mirror_is_fresh_or_the_date_is_unreadable(self):
        self.assertIsNone(rg.mirror_warning("2026-12-02 11:55:24", "2026-12-03"))
        self.assertIsNone(rg.mirror_warning("2026-12-03 04:00:00", "2026-12-03"))
        self.assertIsNone(rg.mirror_warning(None, "2026-12-03"))
        self.assertIsNone(rg.mirror_warning("x", "2026-12-03"))
        rg.stockholm_date = lambda now_utc=None: "2026-12-02"
        self.assertNotIn("spegling_varning", rg.regering_nytt({"typer": ["pressmeddelanden"]}))

    def test_search_and_statistics_also_warn_when_the_mirror_lags(self):
        args = rg.build_parser().parse_args(["sok", "--typer", "pressmeddelanden"])
        self.assertIn("2 dygn sedan", rg.run_command(args)["spegling_varning"])
        args = rg.build_parser().parse_args(["statistik", "--typer", "pressmeddelanden", "--gruppering", "typ"])
        self.assertIn("spegling_varning", rg.run_command(args))
        rg.stockholm_date = lambda now_utc=None: "2026-12-02"
        args = rg.build_parser().parse_args(["sok", "--typer", "pressmeddelanden"])
        self.assertNotIn("spegling_varning", rg.run_command(args))

    def test_dates_that_do_not_exist_are_input_errors(self):
        for bad in ("2026-13-45", "2026-02-30"):
            with self.assertRaises(rg.InputError):
                rg._check_date(bad, "--from")
        self.assertEqual(rg._check_date("2024-02-29", "--from"), "2024-02-29")

    def test_empty_answers_and_input_errors_explain_themselves(self):
        parse = rg.build_parser().parse_args
        result = rg.run_command(parse(["sok", "--typer", "pressmeddelanden", "--statsrad", "Nobody"]))
        self.assertEqual(result["traffar"], 0)
        self.assertIn("personnamn", result["notering"])
        with self.assertRaises(rg.InputError) as ctx:
            rg.run_command(parse(["sok", "--typer", "pressmeddelanden", "--from", "2026-12-01", "--tom", "2026-01-01"]))
        self.assertIn("senare än", ctx.exception.meddelande)
        self.assertIn("atgard", rg.InputError("x").as_json()["fel"])
        recent = rg.regering_referens()["avsandare_senaste_90_dagarna"]
        self.assertTrue(all(set(row) == {"namn", "senaste_pressmeddelande"} for row in recent))

    def test_sedan_and_dagar(self):
        self.assertEqual(rg.regering_nytt({"typer": ["pressmeddelanden"], "sedan": "2026-10-01"})["traffar"], 3)
        self.assertEqual(rg.regering_nytt({"typer": ["pressmeddelanden"], "dagar": 1})["sedan"], "2026-12-02")
        with self.assertRaises(rg.InputError):
            rg.regering_nytt({"sedan": "2026-10-01", "dagar": 3})
        empty = rg.regering_nytt({"typer": ["pressmeddelanden"], "sedan": "2027-01-01"})
        self.assertEqual((empty["traffar"], empty["dokument"], empty["per_typ"]), (0, [], {}))

    def test_filters_and_paging(self):
        by_minister = rg.regering_nytt({"typer": ["pressmeddelanden"], "sedan": "2026-01-01", "statsrad": "Svantesson"})
        self.assertEqual([d["titel"] for d in by_minister["dokument"]], ["Skatt på bensin"])
        paged = rg.regering_nytt({"typer": ["pressmeddelanden"], "sedan": "2026-01-01", "antal": 2})
        self.assertEqual((paged["traffar"], paged["visar"], paged["nasta_offset"]), (4, 2, 2))

    def test_stockholm_date_fallback_follows_eu_summer_time(self):
        utc = rg.datetime.timezone.utc
        late_summer = rg.datetime.datetime(2026, 7, 1, 22, 30, tzinfo=utc)  # 00:30 next day in CEST
        late_winter = rg.datetime.datetime(2026, 12, 1, 22, 30, tzinfo=utc)  # 23:30 same day in CET
        self.assertEqual(rg._last_sunday(2026, 3), rg.datetime.date(2026, 3, 29))
        self.assertEqual(rg._last_sunday(2026, 10), rg.datetime.date(2026, 10, 25))
        rg.stockholm_date = self.saved_today
        self.assertIn(rg.stockholm_date(late_summer), ("2026-07-02",))
        self.assertEqual(rg.stockholm_date(late_winter), "2026-12-01")
        self.assertEqual(len(rg.stockholm_date()), 10)


class Bilagor(BaseCase):
    def setUp(self):
        super().setUp()
        self.use({"api/codes.json": NEWS_CODES, "pressmeddelanden.json": NEWS})

    def test_parse_attachment(self):
        parsed = rg.parse_attachment(["Tilläggsdirektiv, dir. 2026:124 (pdf 101 kB)", "/contentassets/a/x.pdf"])
        self.assertEqual(parsed, {"namn": "Tilläggsdirektiv, dir. 2026:124", "filtyp": "pdf", "storlek_text": "101 kB",
                                  "url": "https://www.regeringen.se/contentassets/a/x.pdf"})
        odd = rg.parse_attachment(["Ingen storlek", "/contentassets/a/data.XLSX"])
        self.assertEqual((odd["namn"], odd["filtyp"], odd["storlek_text"]), ("Ingen storlek", "xlsx", None))

    def test_list_attachments_for_a_page(self):
        result = rg.get_bilagor("https://www.regeringen.se/pressmeddelanden/2026/12/skola/")
        self.assertEqual((result["titel"], result["antal_bilagor"]), ("Skola först", 2))
        self.assertEqual([b["filtyp"] for b in result["bilagor"]], ["pdf", "docx"])
        self.assertTrue(all(b["url"].startswith("https://www.regeringen.se/contentassets/") for b in result["bilagor"]))

    def test_page_missing_from_the_list(self):
        with self.assertRaises(rg.NotFoundError):
            rg.get_bilagor("/pressmeddelanden/2026/12/finns-inte/")
        with self.assertRaises(rg.NotFoundError):
            rg.get_bilagor("/helt/okand/typ/")

    def test_dokument_includes_attachments(self):
        self.use({"api/codes.json": NEWS_CODES, "pressmeddelanden.json": NEWS, "/pressmeddelanden/2026/12/skola.md": "# Skola först\n\nIngress."})
        result = rg.get_regering_dokument("/pressmeddelanden/2026/12/skola/")
        self.assertEqual(len(result["bilagor"]), 2)


class FileNames(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(rg.slugify("Åtgärder för skolan: Ö-ä & Co!"), "atgarder-for-skolan-o-a-co")
        self.assertEqual(rg.slugify(None), "")
        self.assertLessEqual(len(rg.slugify("a" * 500, 60)), 60)

    def test_names_are_flat_ascii_and_short(self):
        hostile = ["../../etc/passwd", "a/b\\c", "C:\\Windows\\x.pdf", "..", "ååå ööö", "x" * 400, "", "\x00bad\n"]
        for part in hostile:
            for original in ("/contentassets/a/%s.pdf" % part, "/contentassets/a/..%2F..%2Fsecret.pdf", None):
                name = rg.safe_file_name(["Prop. 2025/26:1", part], original=original, extension=None if original else "md")
                self.assertLessEqual(len(name), 120, name)
                self.assertRegex(name, r"^[a-z0-9][a-z0-9._-]*$", name)
                self.assertNotIn("..", name)
                self.assertEqual(os.path.basename(name), name)

    def test_extension_is_kept_even_when_truncated(self):
        name = rg.safe_file_name(["Dir. 2026:124", "t" * 300], original="/c/" + "u" * 300 + ".PDF")
        self.assertTrue(name.endswith(".pdf"))
        self.assertLessEqual(len(name), 120)

    def test_title_is_not_repeated_when_file_name_starts_with_it(self):
        name = rg.safe_file_name(["Dir. 2026:124", "Tilläggsdirektiv till utredningen"], original="/c/tillaggsdirektiv-till-utredningen-dir.-2026_124.pdf")
        self.assertEqual(name.count("tillaggsdirektiv"), 1)
        self.assertTrue(name.startswith("dir-2026-124_"))

    def test_text_name(self):
        self.assertEqual(rg.safe_file_name(["Prop. 2025/26:1", "Budgetpropositionen för 2026"], extension="md"), "prop-2025-26-1_budgetpropositionen-for-2026.md")


class FakeResponse:
    def __init__(self, body=b"", headers=None, status=200):
        import io as _io

        self.body = _io.BytesIO(body)
        self.headers = headers or {}
        self.status = status

    def read(self, size=-1):
        return self.body.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class DownloadHarness(BaseCase):
    PDF = b"%PDF-1.7 " + b"x" * 5000
    URL = "https://www.regeringen.se/contentassets/a/faktablad.pdf"

    def setUp(self):
        super().setUp()
        self.out = os.path.join(self.tmp, "ut")
        os.makedirs(self.out)
        self.calls = []
        self.saved_open = rg.open_url
        self.saved_sleep = rg.time.sleep
        self.sleeps = []
        rg.time.sleep = self.sleeps.append
        self.response = lambda request: FakeResponse(self.PDF, {"Content-Type": "application/pdf", "Content-Length": str(len(self.PDF))})
        rg.open_url = self.opener

    def tearDown(self):
        rg.open_url = self.saved_open
        rg.time.sleep = self.saved_sleep
        super().tearDown()

    def opener(self, request, timeout):
        self.calls.append((request.full_url, request.get_method(), request.get_header("User-agent")))
        result = self.response(request)
        if isinstance(result, Exception):
            raise result
        return result

    def http_error(self, code):
        import io as _io

        return rg.urllib.error.HTTPError(self.URL, code, "x", {}, _io.BytesIO(b""))

    # --- the full "hamta" flow with the lists faked

    def hamta(self, **kwargs):
        item = {"title": "Tilläggsdirektiv till utredningen", "url": "/rattsliga-dokument/kommittedirektiv/2026/11/dir.-2026124", "published": "2026-11-20",
                "id": "Dir 2026:124", "attachments": [{"name": "Tilläggsdirektiv till utredningen, dir. 2026:124 (pdf 101 kB)",
                                                       "url": "/contentassets/a/tillaggsdirektiv-till-utredningen-dir.-2026_124.pdf"},
                                                      {"name": "Bilaga (pdf 1 kB)", "url": "/contentassets/b/bilaga.pdf"}]}
        self.use({"api/codes.json": CODES, "rattsliga-dokument/kommittedirektiv.json": [item],
                  "/rattsliga-dokument/kommittedirektiv/2026/11/dir.-2026124.md": "# Tilläggsdirektiv till utredningen\n\nIngress."})
        return rg.hamta_dokument("https://www.regeringen.se/rattsliga-dokument/kommittedirektiv/2026/11/dir.-2026124/", self.out, **kwargs)



class Downloads(DownloadHarness):
    def test_saves_file_atomically_and_identifies_itself(self):
        outcome = rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)
        self.assertEqual((outcome["status"], outcome["byte"]), ("sparad", len(self.PDF)))
        self.assertEqual(os.listdir(self.out), ["a.pdf"])
        with open(os.path.join(self.out, "a.pdf"), "rb") as handle:
            self.assertEqual(handle.read(), self.PDF)
        self.assertEqual(self.calls, [(self.URL, "GET", "riksdag-regering-plugin/0.2.2")])

    def test_existing_file_with_identical_size_is_skipped(self):
        rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)
        before = os.stat(os.path.join(self.out, "a.pdf")).st_mtime_ns
        outcome = rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)
        self.assertEqual(outcome["status"], "fanns_redan")
        self.assertEqual(os.stat(os.path.join(self.out, "a.pdf")).st_mtime_ns, before)

    def test_content_length_over_the_limit_is_skipped_without_reading(self):
        outcome = rg.download_file(self.URL, self.out, "a.pdf", 1000)
        self.assertEqual((outcome["status"], outcome["byte"]), ("hoppade", len(self.PDF)))
        self.assertEqual(os.listdir(self.out), [])

    def test_limit_is_also_enforced_while_streaming(self):
        self.response = lambda request: FakeResponse(self.PDF, {"Content-Type": "application/pdf"})  # no Content-Length
        outcome = rg.download_file(self.URL, self.out, "a.pdf", 1000)
        self.assertEqual(outcome["status"], "hoppade")
        self.assertIn("--max-mb", outcome["anledning"])
        self.assertEqual(os.listdir(self.out), [])  # temp file removed

    def test_truncated_download_is_not_kept(self):
        self.response = lambda request: FakeResponse(self.PDF[:100], {"Content-Length": str(len(self.PDF))})
        with self.assertRaises(rg.NetworkError):  # a connection that keeps dropping is a network problem
            rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)
        self.assertEqual(os.listdir(self.out), [])

    def test_html_instead_of_file_is_reported_not_saved(self):
        self.response = lambda request: FakeResponse(b"<html>challenge</html>", {"Content-Type": "text/html; charset=utf-8"})
        outcome = rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)
        self.assertEqual(outcome["status"], "hoppade")
        self.assertEqual(os.listdir(self.out), [])

    def test_404_is_skipped_and_proxy_block_names_regeringen_host(self):
        self.response = lambda request: self.http_error(404)
        self.assertEqual(rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)["status"], "hoppade")
        self.response = lambda request: self.http_error(403)
        with self.assertRaises(rg.NetworkError) as caught:
            rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)
        self.assertEqual(caught.exception.url, self.URL)
        self.assertIn("www.regeringen.se", caught.exception.atgard)
        self.assertNotIn("lägg till g0v.se", caught.exception.atgard)
        self.response = lambda request: rg.urllib.error.URLError(OSError(8, "nodename nor servname provided"))
        with self.assertRaises(rg.NetworkError) as caught:
            rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)
        self.assertIn("www.regeringen.se", caught.exception.meddelande)

    def test_server_errors_are_retried_then_skipped(self):
        self.response = lambda request: self.http_error(503)
        outcome = rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)
        self.assertEqual(outcome["status"], "hoppade")
        self.assertEqual(len(self.calls), 3)

    def test_other_hosts_and_plain_http_are_never_fetched(self):
        for url in ("https://example.com/a.pdf", "http://www.regeringen.se/a.pdf", "https://www.regeringen.se.evil.com/a.pdf", "ftp://www.regeringen.se/a.pdf"):
            self.assertEqual(rg.download_file(url, self.out, "a.pdf", 10 ** 6)["status"], "hoppade", url)
        self.assertEqual(self.calls, [])

    def test_redirects_to_other_hosts_are_refused(self):
        handler = rg._SafeRedirects()
        request = rg.urllib.request.Request(self.URL)
        refused = ("https://evil.example/x.pdf", "http://www.regeringen.se/x.pdf", "https://g0v.se.evil.com/x")
        for target in refused:
            self.assertIsNone(handler.redirect_request(request, None, 302, "Found", {}, target), target)
        self.assertIsNotNone(handler.redirect_request(request, None, 301, "Moved", {}, "https://www.regeringen.se/y.pdf"))

    def test_hamta_writes_text_and_attachments_with_a_manifest_and_pauses(self):
        manifest = self.hamta()
        self.assertEqual((manifest["beteckning"], manifest["mapp"]), ("Dir. 2026:124", os.path.abspath(self.out)))
        self.assertEqual([f["typ"] for f in manifest["filer"]], ["text", "bilaga", "bilaga"])
        self.assertEqual(manifest["hoppade_over"], [])
        self.assertEqual(sorted(os.listdir(self.out)), sorted(f["fil"] for f in manifest["filer"]))
        self.assertTrue(manifest["filer"][0]["fil"].endswith(".md"))
        self.assertEqual(manifest["filer"][1]["byte"], len(self.PDF))
        self.assertTrue(manifest["filer"][1]["kalla"].startswith("https://www.regeringen.se/contentassets/"))
        self.assertEqual(self.sleeps, [rg.DOWNLOAD_PAUSE])  # one pause between the two attachments
        again = self.hamta()
        self.assertTrue(all(f.get("fanns_redan") for f in again["filer"]))

    def test_hamta_vad_and_max_mb(self):
        only_text = self.hamta(vad=["text"])
        self.assertEqual([f["typ"] for f in only_text["filer"]], ["text"])
        self.assertEqual(self.calls, [])
        limited = self.hamta(vad=["bilagor"], max_mb=0.001)
        self.assertEqual(limited["filer"], [])
        self.assertEqual(len(limited["hoppade_over"]), 2)
        self.assertEqual(limited["hoppade_over"][0]["byte"], len(self.PDF))
        self.assertTrue(limited["hoppade_over"][0]["url"].startswith("https://www.regeringen.se/"))

    def test_hamta_page_not_in_any_list(self):
        self.use({"api/codes.json": CODES, "rattsliga-dokument/kommittedirektiv.json": [], "/x/y.md": None})
        # Neither the list nor the page exists: the same "saknas" as dokument and kedja give, not an empty manifest.
        with self.assertRaises(rg.NotFoundError):
            rg.hamta_dokument("/rattsliga-dokument/kommittedirektiv/2026/11/ny", self.out)

    def test_parse_vad(self):
        self.assertEqual(rg.parse_vad(None), ["bilagor", "text"])
        self.assertEqual(rg.parse_vad("text, bilagor,text"), ["text", "bilagor"])
        with self.assertRaises(rg.InputError):
            rg.parse_vad("pdf")


class Export(BaseCase):
    ROWS = [
        {"titel": "Åtgärder för skolan", "typ": "tal", "amnen": ["Skola", "Barn; unga"], "antal_bilagor": 2, "ok": True},
        {"titel": 'Citat "inuti", och komma', "typ": "tal", "extra": None},
    ]

    def test_flatten_rows(self):
        columns, matrix = rg.flatten_rows(self.ROWS)
        self.assertEqual(columns, ["titel", "typ", "amnen", "antal_bilagor", "ok", "extra"])
        self.assertEqual(matrix[0], ["Åtgärder för skolan", "tal", "Skola | Barn; unga", "2", "true", ""])
        self.assertEqual(matrix[1][2:], ["", "", "", ""])

    def test_csv_has_bom_and_round_trips_unicode(self):
        import csv as _csv
        import io as _io

        columns, data = rg.to_csv_bytes(self.ROWS)
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        parsed = list(_csv.reader(_io.StringIO(data.decode("utf-8-sig"), newline="")))
        self.assertEqual(parsed[0], columns)
        self.assertEqual(parsed[1][0], "Åtgärder för skolan")
        self.assertEqual(parsed[2][0], 'Citat "inuti", och komma')

    def test_export_csv_and_json_summaries(self):
        result = {"traffar": 2, "visar": 2, "dokument": self.ROWS + self.ROWS}
        target = os.path.join(self.tmp, "sub", "x.CSV")
        summary = rg.export_result(result, "dokument", target)
        self.assertEqual((summary["sparad"], summary["format"], summary["rader"]), (os.path.abspath(target), "csv", 4))
        self.assertEqual(len(summary["forhandsvisning"]), 3)
        self.assertEqual((summary["traffar"], summary["visar"]), (2, 2))
        self.assertNotIn("dokument", summary)
        with open(target, "rb") as handle:
            self.assertTrue(handle.read().startswith(b"\xef\xbb\xbf"))
        json_target = os.path.join(self.tmp, "x.json")
        rg.export_result(result, "dokument", json_target)
        with open(json_target, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), result)
        self.assertEqual([n for n in os.listdir(self.tmp) if n.startswith(".tmp")], [])

    def test_other_extensions_are_refused(self):
        with self.assertRaises(rg.InputError):
            rg.export_result({"dokument": []}, "dokument", os.path.join(self.tmp, "x.txt"))


class AllAndSpara(BaseCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rg.main(list(argv))
        return code, json.loads(out.getvalue())

    def test_alla_needs_spara_and_is_capped(self):
        many = [{"title": "Dokument %d" % i, "url": "/pressmeddelanden/2026/01/d%d/" % i, "published": "2026-01-%02d" % (i % 28 + 1)} for i in range(30)]
        self.use({"api/codes.json": CODES, "pressmeddelanden.json": many})
        code, doc = self.run_cli("sok", "--typer", "pressmeddelanden", "--alla")
        self.assertEqual((code, doc["fel"]["typ"]), (2, "indata"))
        code, doc = self.run_cli("sok", "--typer", "pressmeddelanden", "--alla", "--antal", "5", "--spara", os.path.join(self.tmp, "a.csv"))
        self.assertEqual(code, 2)
        path = os.path.join(self.tmp, "a.csv")
        code, doc = self.run_cli("sok", "--typer", "pressmeddelanden", "--alla", "--max-traffar", "12", "--spara", path)
        self.assertEqual((code, doc["rader"], doc["traffar"], doc["avkortad"]), (0, 12, 30, True))
        code, doc = self.run_cli("sok", "--typer", "pressmeddelanden", "--alla", "--spara", path)
        self.assertEqual((doc["rader"], "avkortad" in doc), (30, False))
        code, doc = self.run_cli("sok", "--typer", "pressmeddelanden", "--spara", os.path.join(self.tmp, "b.json"), "--antal", "3")
        self.assertEqual((doc["rader"], doc["format"]), (3, "json"))

    def test_export_works_for_every_listed_command(self):
        self.use({"api/codes.json": NEWS_CODES, "pressmeddelanden.json": NEWS, "api/regeringsarenden.json": Arenden.data,
                  "api/latest_updated.json": {"latest_updated": "x"}})
        t = self.tmp
        for argv, rows in (
            (("nytt", "--typer", "pressmeddelanden", "--sedan", "2026-01-01", "--spara", t + "/n.csv"), 4),
            (("arenden", "--spara", t + "/a.csv"), 3),
            (("statistik", "--typer", "pressmeddelanden", "--gruppering", "typ", "--spara", t + "/s.csv"), 1),
            (("bilagor", "/pressmeddelanden/2026/12/skola/", "--spara", t + "/b.csv"), 2),
        ):
            code, doc = self.run_cli(*argv)
            self.assertEqual((code, doc.get("rader")), (0, rows), argv)

    def test_bad_spara_extension_fails_before_downloading(self):
        net = self.use(self.base_routes())
        code, doc = self.run_cli("sok", "--spara", os.path.join(self.tmp, "x.xlsx"))
        self.assertEqual(code, 2)
        self.assertEqual(net.requests, [])

    def test_new_cli_inputs_are_validated(self):
        for argv in (("nytt", "--dagar", "0"), ("nytt", "--sedan", "igår"), ("nytt", "--sedan", "2026-01-01", "--dagar", "3"),
                     ("hamta", "/x/y", "--vad", "pdf"), ("hamta", "/x/y", "--max-mb", "0"), ("hamta", "https://example.com/x"),
                     ("sok", "--max-traffar", "5"), ("statistik", "--gruppering", "vecka")):
            code, doc = self.run_cli(*argv)
            self.assertEqual((code, doc["fel"]["typ"]), (2, "indata"), argv)

    def test_hamta_network_block_on_regeringen_names_that_host(self):
        item = {"title": "T", "url": "/rattsliga-dokument/kommittedirektiv/2026/11/dir.-1", "published": "2026-11-20", "id": "Dir. 2026:1",
                "attachments": [{"name": "T (pdf 1 kB)", "url": "/contentassets/a/t.pdf"}]}
        self.use({"api/codes.json": CODES, "rattsliga-dokument/kommittedirektiv.json": [item]})
        saved = rg.open_url
        rg.open_url = lambda request, timeout: (_ for _ in ()).throw(rg.urllib.error.URLError(OSError(8, "blocked")))
        try:
            code, doc = self.run_cli("hamta", "/rattsliga-dokument/kommittedirektiv/2026/11/dir.-1", "--vad", "bilagor", "--ut", os.path.join(self.tmp, "o"))
        finally:
            rg.open_url = saved
        self.assertEqual((code, doc["fel"]["typ"]), (4, "natverk"))
        self.assertEqual(doc["fel"]["url"], "https://www.regeringen.se/contentassets/a/t.pdf")
        self.assertIn("www.regeringen.se", doc["fel"]["atgard"])

    def test_help_documents_what_sender_codes_contain(self):
        text = rg.STATSRAD_HELP
        self.assertIn("personnamn", text)
        self.assertIn("inga titlar", text)




class ReviewFixes(DownloadHarness):
    """One test group per code-review finding (reuses the fake opener of the Downloads tests)."""

    # 1. hostile urls never become links
    def test_unsafe_site_relative_urls_are_dropped(self):
        for bad in ("//evil.com/x", "https://evil.com/x", "javascript:alert(1)", "/a b", "/a\\b", "/a\nb", "", None, 5, ["/x"]):
            self.assertIsNone(rg.safe_rel(bad), bad)
            self.assertIsNone(rg.www_url(bad), bad)
        self.assertEqual(rg.www_url("/a/b/"), "https://www.regeringen.se/a/b/")
        raw = [{"title": "ok", "url": "/p/ok/", "published": "2026-01-01"}, {"title": "bad", "url": "//evil.com/x", "published": "2026-01-01"},
               {"title": "bad2", "url": "https://evil.com/", "published": "2026-01-01"}, {"title": 5, "url": "/p/x/", "published": "2026-01-01"}]
        self.assertEqual([i["title"] for i in (rg._slim_item(r) for r in raw) if i], ["ok"])

    def test_attachment_urls_only_on_www_regeringen_se(self):
        item = {"attachments": [["Bra (pdf 1 kB)", "/contentassets/a/x.pdf"], ["Absolut", "https://www.regeringen.se/contentassets/b/y.pdf"],
                                ["Annan värd", "https://evil.com/z.pdf"], ["Http", "http://www.regeringen.se/z.pdf"], ["Dubbelt", "//evil.com/z.pdf"],
                                ["Porten", "https://www.regeringen.se:8443/z.pdf"], ["Lurig", "https://www.regeringen.se.evil.com/z.pdf"]]}
        valid, omitted = rg.split_attachments(item)
        self.assertEqual([a["url"] for a in valid], ["https://www.regeringen.se/contentassets/a/x.pdf", "https://www.regeringen.se/contentassets/b/y.pdf"])
        self.assertEqual(omitted, 5)
        self.use({"api/codes.json": CODES, "pressmeddelanden.json": [dict(title="T", url="/pressmeddelanden/2026/01/t/", published="2026-01-01", attachments=[{"name": n, "url": u} for n, u in item["attachments"]])]})
        result = rg.get_bilagor("/pressmeddelanden/2026/01/t/")
        self.assertEqual((result["antal_bilagor"], result["bilagor_utelamnade"]), (2, 5))
        shown = rg.search_regering({"typer": ["pressmeddelanden"]})["dokument"][0]
        self.assertEqual(shown["antal_bilagor"], 2)

    def test_chain_and_arende_urls_are_checked(self):
        chain = {"phases": [{"actors": [{"stages": [{"type": "x", "documents": [
            {"url": "//evil.com/a"}, {"url": "/rattsliga-dokument/proposition/2026/03/p/"}, {"url": "https://www.riksdagen.se/sv/x/", "title": "Bet."},
            {"url": "http://www.riksdagen.se/sv/y/"}, {"url": "https://[::1/x"}, {"url": 7}, {"url": "javascript:x"}]}]}]}]}
        urls = [d["url"] for d in rg._slim_chain(chain)["phases"][0]["actors"][0]["stages"][0]["documents"]]
        self.assertEqual(urls, ["/rattsliga-dokument/proposition/2026/03/p/", "https://www.riksdagen.se/sv/x/"])
        self.use({"api/regeringsarenden.json": [{"title": "A", "source": "//evil.com/x", "meeting_date": "2026-01-01"},
                                                  {"title": "B", "source": "/regeringsarenden/v1/", "meeting_date": "2026-01-02"}]})
        rows = {r["arende"]: r for r in rg.search_regeringsarenden({})["arenden"]}
        self.assertNotIn("forteckning", rows["A"])
        self.assertEqual(rows["B"]["forteckning"], "https://www.regeringen.se/regeringsarenden/v1/")

    # 2. local write errors are indata, never network
    def test_local_write_errors_are_input_errors_without_retries(self):
        os.makedirs(os.path.join(self.out, "a.pdf"))  # a directory has the target name
        with self.assertRaises(rg.LocalWriteError) as caught:
            rg.download_file(self.URL, self.out, "a.pdf", 10 ** 6)
        self.assertEqual((caught.exception.typ, caught.exception.exit_code), ("indata", 2))
        self.assertIn(self.out, caught.exception.meddelande)
        self.assertNotIn("g0v.se", caught.exception.atgard)
        self.assertEqual(len(self.calls), 1)  # not retried
        self.assertEqual([n for n in os.listdir(self.out) if n.startswith(".tmp")], [])
        missing = os.path.join(self.tmp, "finns-inte")
        with self.assertRaises(rg.LocalWriteError):
            rg.download_file(self.URL, missing, "b.pdf", 10 ** 6)
        with self.assertRaises(rg.LocalWriteError):
            rg.write_atomic(missing, "x.md", b"x")
        os.makedirs(os.path.join(self.out, "t.md"))
        with self.assertRaises(rg.LocalWriteError):
            rg.write_atomic(self.out, "t.md", b"x")

    def test_spara_and_text_write_errors_have_no_unexpected_error(self):
        os.makedirs(os.path.join(self.tmp, "x.csv"))
        self.use(self.base_routes())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rg.main(["sok", "--typer", "pressmeddelanden", "--spara", os.path.join(self.tmp, "x.csv")])
        doc = json.loads(out.getvalue())
        self.assertEqual((code, doc["fel"]["typ"]), (2, "indata"))
        self.assertNotIn("Oväntat", doc["fel"]["meddelande"])

    # 3. a failed attachment does not abort hamta
    def test_hamta_skips_failed_attachments_and_goes_on(self):
        failures = iter([self.http_error(410), self.http_error(404)])
        good = self.response

        def respond(request):
            if request.full_url.endswith("tillaggsdirektiv-till-utredningen-dir.-2026_124.pdf"):
                return next(failures)
            if request.full_url.endswith("/bilaga.pdf"):
                return FakeResponse(b"<html>", {"Content-Type": "text/html"})
            return good(request)

        self.response = respond
        manifest = self.hamta()
        self.assertEqual([f["typ"] for f in manifest["filer"]], ["text"])
        self.assertEqual(len(manifest["hoppade_over"]), 2)
        reasons = " ".join(s["anledning"] for s in manifest["hoppade_over"])
        self.assertIn("410", reasons)
        self.assertIn("HTML", reasons)

    def test_hamta_skips_a_redirect_to_another_host(self):
        self.response = lambda request: self.http_error(302)  # what _SafeRedirects leaves behind for a disallowed target
        manifest = self.hamta(vad=["bilagor"])
        self.assertEqual(manifest["filer"], [])
        self.assertEqual(len(manifest["hoppade_over"]), 2)
        self.assertIn("omdirigering", manifest["hoppade_over"][0]["anledning"])

    def test_network_block_reports_what_was_already_saved(self):
        good = self.response
        state = {"n": 0}

        def respond(request):
            state["n"] += 1
            if state["n"] == 1:
                return good(request)
            return rg.urllib.error.URLError(OSError(8, "blocked"))

        self.response = respond
        with self.assertRaises(rg.NetworkError) as caught:
            self.hamta()
        saved = caught.exception.as_json()["fel"]["sparade_filer"]
        self.assertEqual([f["typ"] for f in saved["filer"]], ["text", "bilaga"])
        self.assertEqual(saved["mapp"], os.path.abspath(self.out))
        self.assertEqual(os.path.getsize(os.path.join(self.out, saved["filer"][1]["fil"])), len(self.PDF))

    # 4. arenden --alla
    def test_arenden_alla_returns_everything_up_to_the_cap(self):
        many = [{"title": "Ärende %d" % i, "meeting_date": "2026-01-%02d" % (i % 28 + 1)} for i in range(30)]
        self.use({"api/regeringsarenden.json": many})
        self.assertEqual(rg.search_regeringsarenden({"alla": True})["visar"], 30)
        capped = rg.search_regeringsarenden({"alla": True, "max_traffar": 7})
        self.assertEqual((capped["traffar"], capped["visar"], capped["avkortad"]), (30, 7, True))
        path = os.path.join(self.tmp, "arenden.csv")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rg.main(["arenden", "--alla", "--spara", path])
        self.assertEqual((code, json.loads(out.getvalue())["rader"]), (0, 30))

    # 5. malformed records never fail the list
    def test_malformed_records_are_skipped(self):
        junk = [None, 7, "x", ["a"], {"name": 1}, {"url": 5}, {"name": "ok", "url": "https://[::1/x"}, {"name": "ok", "url": "/contentassets/a/ok.pdf"},
                {"url": "/contentassets/a/utan-namn.pdf"}]
        item = rg._slim_item({"title": "T", "url": "/p/t/", "published": "2026-01-01", "attachments": junk, "senders": "x", "categories": [1, "2"], "chains": 5})
        self.assertEqual(item["attachments"], [["ok", "https://[::1/x"], ["ok", "/contentassets/a/ok.pdf"], ["", "/contentassets/a/utan-namn.pdf"]])
        valid, omitted = rg.split_attachments(item)
        self.assertEqual([a["namn"] for a in valid], ["ok", "utan-namn.pdf"])
        self.assertEqual(omitted, 1)
        self.assertNotIn("senders", item)
        self.assertEqual(item["categories"], ["2"])
        self.assertIsNone(rg.parse_attachment(None))
        self.use({"api/codes.json": CODES, "pressmeddelanden.json": [{"title": "T", "url": "/pressmeddelanden/t/", "published": "2026-01-01", "attachments": junk}, 5, None]})
        self.assertEqual(rg.search_regering({"typer": ["pressmeddelanden"]})["traffar"], 1)

    # 6. csv formula injection
    def test_csv_cells_that_look_like_formulas_are_quoted(self):
        for text in ("=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"):
            self.assertEqual(rg.csv_safe(text), "'" + text)
        self.assertEqual(rg.csv_safe("Vanlig text"), "Vanlig text")
        columns, data = rg.to_csv_bytes([{"titel": '=HYPERLINK("http://x")', "amnen": ["@a", "b"]}])
        import csv as _csv

        rows = list(_csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
        self.assertEqual(rows[1], ["'=HYPERLINK(\"http://x\")", "'@a | b"])
        self.assertEqual(rg.flatten_rows([{"a": "=x"}])[1], [["=x"]])  # JSON/plain path is untouched

    # 7. memory
    def test_inflate_is_bounded_and_complete(self):
        import zlib as _zlib

        payload = b"0" * (3 * rg.INFLATE_STEP + 123)
        compressor = _zlib.compressobj(wbits=31)
        blob = compressor.compress(payload) + compressor.flush()
        pieces = rg._inflate(_zlib.decompressobj(31), blob)
        self.assertTrue(all(len(p) <= rg.INFLATE_STEP for p in pieces))
        self.assertEqual(b"".join(pieces), payload)

    def test_truncated_gzip_is_neither_parsed_nor_cached(self):
        import gzip as _gzip

        full = _gzip.compress(json.dumps([{"title": "T", "url": "/tal/t/", "published": "2026-01-01"}]).encode("utf-8"))
        truncated = full[: len(full) - 12]
        rg.open_url = lambda request, timeout: FakeResponse(truncated, {"Content-Encoding": "gzip", "Content-Type": "application/json"})
        with self.assertRaises(rg.NetworkError):
            rg.load_type("tal")
        self.assertIsNone(rg.cache_get("lista-tal.json", 3600))
        rg.open_url = lambda request, timeout: FakeResponse(full, {"Content-Encoding": "gzip"})
        self.assertEqual(len(rg.load_type("tal")), 1)
        self.assertIsNotNone(rg.cache_get("lista-tal.json", 3600))

    def test_list_cap_is_separate_from_attachment_cap(self):
        saved = rg.MAX_LIST_BYTES
        rg.MAX_LIST_BYTES = 1000
        try:
            rg.open_url = lambda request, timeout: FakeResponse(b"[" + b"1," * 2000 + b"1]", {})
            with self.assertRaises(rg.UpstreamError):
                rg.fetch_json("https://g0v.se/x.json")
        finally:
            rg.MAX_LIST_BYTES = saved
        self.assertGreaterEqual(rg.MAX_LIST_BYTES, 100 * 1024 * 1024)

    # 8. port check and document cache expiry
    def test_only_the_default_https_port_is_used(self):
        for url in ("https://www.regeringen.se:8443/a.pdf", "https://www.regeringen.se:99999/a.pdf", "https://www.regeringen.se:abc/a.pdf"):
            self.assertEqual(rg.download_file(url, self.out, "a.pdf", 10 ** 6)["status"], "hoppade", url)
        self.assertEqual(self.calls, [])
        self.assertEqual(rg.download_file("https://www.regeringen.se:443/a.pdf", self.out, "a.pdf", 10 ** 6)["status"], "sparad")
        handler = rg._SafeRedirects()
        request = rg.urllib.request.Request(self.URL)
        self.assertIsNone(handler.redirect_request(request, None, 301, "Moved", {}, "https://www.regeringen.se:8443/y.pdf"))
        self.assertIsNone(handler.redirect_request(request, None, 301, "Moved", {}, "https://www.regeringen.se:x/y.pdf"))

    def test_expired_document_cache_files_are_removed(self):
        rg.cache_put("dok-old.json", "gammal")
        rg.cache_put("lista-x.json", [1])
        old = os.path.join(rg.CACHE_DIR, "dok-old.json")
        long_ago = time.time() - rg.DOC_TTL - 60
        os.utime(old, (long_ago, long_ago))
        names = [e["fil"] for e in rg.cache_entries()]  # what the "cache" command lists
        self.assertNotIn("dok-old.json", names)
        self.assertIn("lista-x.json", names)
        rg.cache_put("dok-old2.json", "gammal")
        older = os.path.join(rg.CACHE_DIR, "dok-old2.json")
        os.utime(older, (long_ago, long_ago))
        rg.cache_put("dok-new.json", "ny")  # writing a document prunes the expired ones
        self.assertEqual(sorted(n for n in os.listdir(rg.CACHE_DIR) if n.startswith("dok-")), ["dok-new.json"])


class DeadlineParsing(unittest.TestCase):
    def test_variants(self):
        p = rg.parse_sista_svarsdag
        cases = [
            ("Sista dag att svara på remissen är den den 15 januari 2027.", "2026-12-01", "2027-01-15"),
            ("Sista dag att svara på remissen är den 15 januari 2027.", None, "2027-01-15"),
            ("Sista svarsdatum är 3 mars 2027", "2026-12-01", "2027-03-03"),
            ("Sista svarsdag är fredagen den 9 april 2027.", None, "2027-04-09"),
            ("Remissvar ska lämnas senast den 5 juni 2026.", "2026-05-01", "2026-06-05"),
            ("Svar lämnas senast 5 juni 2026", None, "2026-06-05"),
            ("Sista svarsdag: 2027-02-05", None, "2027-02-05"),
            ("Sista dag att svara på remisen är den 12 mars 2027.", None, "2027-03-12"),  # upstream typo
            ("Sista gången att svara på remissen är den 22 januari 2027.", None, "2027-01-22"),
            ("Sista dag att svara på remissen är den 1 sept 2027", None, "2027-09-01"),
        ]
        for text, published, expected in cases:
            self.assertEqual(p(text, published), expected, text)

    def test_missing_year_uses_publication_year_or_the_next(self):
        p = rg.parse_sista_svarsdag
        self.assertEqual(p("Sista svarsdag är 15 januari.", "2026-12-01"), "2027-01-15")
        self.assertEqual(p("Sista svarsdag är 10 december.", "2026-11-01"), "2026-12-10")
        self.assertEqual(p("Sista dag att svara är den 2 februari", "2026-12-20"), "2027-02-02")

    def test_no_or_impossible_deadline(self):
        p = rg.parse_sista_svarsdag
        self.assertIsNone(p("Här kan du ta del av svaren från dem som har ombetts att svara.", "2026-10-01"))
        self.assertIsNone(p("", None))
        self.assertIsNone(p(None, None))
        self.assertIsNone(p("Sista svarsdag är 31 februari 2027", None))
        self.assertIsNone(p("Sista svarsdag är 5 frukost 2027", None))


class Shortcuts(unittest.TestCase):
    def test_classification_and_absolute_urls(self):
        got = {s["url"]: s for s in map(rg.parse_shortcut, [
            ["SOU 2026:68", "/rattsliga-dokument/statens-offentliga-utredningar/2026/12/sou-202668/"],
            ["Bilaga", "/globalassets/regeringen/dokument/x/bilaga.pdf"],
            ["Utan ändelse", "/contentassets/abc/fil"],
            ["Kalkyl", "/rattsliga-dokument/x/y.XLSX"],
            ["Ministerrådet", "https://www.consilium.europa.eu/sv/meetings/fac/2026/11/30/"],
            ["Absolut", "https://www.regeringen.se/pressmeddelanden/2026/06/x/"],
        ]) if s}
        slag = {u.split("/")[-2] if u.endswith("/") else u.split("/")[-1]: s["slag"] for u, s in got.items()}
        self.assertEqual(slag["sou-202668"], "sida")
        self.assertEqual(slag["bilaga.pdf"], "fil")
        self.assertEqual(slag["fil"], "fil")
        self.assertEqual(slag["y.XLSX"], "fil")
        self.assertEqual(slag["30"], "extern")
        self.assertEqual(slag["x"], "sida")
        self.assertTrue(got["https://www.regeringen.se/globalassets/regeringen/dokument/x/bilaga.pdf"]["namn"] == "Bilaga")

    def test_unsafe_or_malformed_shortcuts_are_dropped(self):
        for bad in (["x", "//evil.com/a"], ["x", "http://example.com/a"], ["x", "javascript:alert(1)"], ["x", "/a b"], ["x", "https://[::1/a"],
                    ["x", "https://example.com:notaport/a"], ["x", 5], ["x"], None, "str", ["x", "https://www.regeringen.se:8443/a"], ["x", "https://exa mple.com/"]):
            self.assertIsNone(rg.parse_shortcut(bad), bad)

    def test_external_links_keep_their_host_and_are_never_joined_onto_www(self):
        shortcut = rg.parse_shortcut(["Extern", "https://lyyti.fi/reg/x"])
        self.assertEqual((shortcut["url"], shortcut["slag"]), ("https://lyyti.fi/reg/x", "extern"))

    def test_slim_keeps_shortcuts(self):
        item = rg._slim_item({"title": "T", "url": "/p/t/", "published": "2026-01-01", "types": ["1334", "1343"],
                              "shortcuts": [{"name": "A", "url": "/x/"}, {"name": "B"}, "junk"]})
        self.assertEqual(item["shortcuts"], [["A", "/x/"]])
        self.assertEqual(item["types"], ["1334", "1343"])
        self.assertGreaterEqual(rg.CACHE_VERSION, 4)


TV_CODES = dict(NEWS_CODES, **{"1334": "Pressmeddelande", "1343": "Webb-tv", "2099": "Remiss"})
TV_NEWS = [
    {"title": "Med sändning", "url": "/pressmeddelanden/2026/12/tv/", "published": "2026-12-02", "types": ["1334", "1343"],
     "shortcuts": [{"name": "Sida", "url": "/a/"}, {"name": "Extern", "url": "https://example.org/x"}, {"name": "Fil", "url": "/globalassets/f.pdf"}]},
    {"title": "Utan sändning", "url": "/pressmeddelanden/2026/12/notv/", "published": "2026-12-01", "types": ["1334"]},
]


class WebbTvAndMetadata(BaseCase):
    def setUp(self):
        super().setUp()
        self.use({"api/codes.json": TV_CODES, "pressmeddelanden.json": TV_NEWS, "api/latest_updated.json": {"latest_updated": "x"}})
        self.saved_today = rg.stockholm_date
        rg.stockholm_date = lambda now_utc=None: "2026-12-03"

    def tearDown(self):
        rg.stockholm_date = self.saved_today
        super().tearDown()

    def test_flag_filter_and_genvagar_count(self):
        everything = rg.search_regering({"typer": ["pressmeddelanden"]})["dokument"]
        self.assertEqual([d.get("webbtv") for d in everything], [True, None])
        self.assertEqual([d.get("antal_genvagar") for d in everything], [3, None])
        only = rg.search_regering({"typer": ["pressmeddelanden"], "webbtv": True})
        self.assertEqual([d["titel"] for d in only["dokument"]], ["Med sändning"])
        news = rg.regering_nytt({"typer": ["pressmeddelanden"], "sedan": "2026-01-01", "webbtv": True})
        self.assertEqual(news["traffar"], 1)

    def test_cli_flag(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rg.main(["sok", "--typer", "pressmeddelanden", "--webbtv"])
        self.assertEqual((code, json.loads(out.getvalue())["traffar"]), (0, 1))

    def test_referens_lists_markings_and_new_commands(self):
        ref = rg.regering_referens()
        self.assertEqual(ref["markningar"], ["Webb-tv"])
        for command in ("remisser", "bilagor", "hamta", "nytt"):
            self.assertIn(command, ref["kommandon"])
        self.assertIn("inte bevis", ref["kommandon"]["arenden"])

    def test_dokument_gets_full_ingress_metadata_and_shortcuts(self):
        long_summary = "<p>Första stycket. " + "Mer text. " * 60 + "</p>"
        item = {"title": "Remiss A", "url": "/remisser/2026/12/a/", "published": "2026-12-01", "updated": "2026-12-02", "id": "Diarienummer: S2026/00001",
                "senders": ["1294", "2791"], "categories": ["2694"], "summary": long_summary, "types": ["2099", "1343"],
                "attachments": [{"name": "Svar 1 (pdf 1 kB)", "url": "/contentassets/a/1.pdf"}, {"name": "Svar 2", "url": "/contentassets/a/2.pdf"}],
                "shortcuts": [{"name": "Promemoria", "url": "/rattsliga-dokument/x/"}, {"name": "Fil", "url": "/globalassets/f.pdf"}, {"name": "E", "url": "https://example.org/"}]}
        self.use({"api/codes.json": TV_CODES, "remisser.json": [item],
                  "/remisser/2026/12/a.md": "# Remiss A\n\nSista dag att svara på remissen är den den 15 januari 2027.\n"})
        result = rg.get_regering_dokument("/remisser/2026/12/a/")
        self.assertGreater(len(result["ingress"]), 280)  # the full summary, not the excerpt
        self.assertTrue(result["ingress"].startswith("Första stycket."))
        self.assertNotIn(result["ingress"][:30], result["text"])  # differs from the Markdown start
        self.assertEqual((result["typ"], result["publicerad"], result["uppdaterad"]), ("remisser", "2026-12-01", "2026-12-02"))
        self.assertEqual((result["diarienummer"], result["departement"], result["avsandare"], result["amnen"]), ("S2026/00001", ["Utbildningsdepartementet"], ["Simona Mohamsson"], ["Skola"]))
        self.assertTrue(result["webbtv"])
        self.assertEqual([g["slag"] for g in result["genvagar"]], ["sida", "fil", "extern"])
        self.assertEqual((result["sista_svarsdag"], result["antal_remissvar"], len(result["bilagor"])), ("2027-01-15", 2, 2))
        self.assertNotIn("beteckning", result)

    def test_dokument_outside_the_lists_is_unchanged(self):
        self.use({"api/codes.json": TV_CODES, "pressmeddelanden.json": [], "/pressmeddelanden/2026/12/okand.md": "# Okänd\n\nText."})
        result = rg.get_regering_dokument("/pressmeddelanden/2026/12/okand/")
        self.assertEqual(sorted(result), ["format", "offset", "text", "titel", "total_chars", "url"])

    def test_bilagor_returns_shortcuts_and_matcha_picks_names(self):
        names = ["Svar från Boverket", "Remissvar från Boverket och SKR", "Svar från Skatteverket", "Statens energimyndighet"]
        item = {"title": "R", "url": "/remisser/2026/12/b/", "published": "2026-12-01", "shortcuts": [{"name": "S", "url": "/s/"}],
                "attachments": [{"name": n, "url": "/contentassets/a/%d.pdf" % i} for i, n in enumerate(names)]}
        self.use({"api/codes.json": TV_CODES, "remisser.json": [item]})
        full = rg.get_bilagor("/remisser/2026/12/b/")
        self.assertEqual((full["antal_bilagor"], len(full["bilagor"]), len(full["genvagar"])), (4, 4, 1))
        self.assertNotIn("antal_matchade", full)
        picked = rg.get_bilagor("/remisser/2026/12/b/", "boverket")
        self.assertEqual((picked["antal_bilagor"], picked["antal_matchade"]), (4, 2))
        both = rg.get_bilagor("/remisser/2026/12/b/", "BOVERKET skr")
        self.assertEqual([b["namn"] for b in both["bilagor"]], ["Remissvar från Boverket och SKR"])
        self.assertEqual(rg.get_bilagor("/remisser/2026/12/b/", "finns inte")["bilagor"], [])
        self.assertTrue(rg.matches_words("Allt", None))
        self.assertFalse(rg.matches_words("Allt", "annat"))


class HamtaLimits(DownloadHarness):
    def lists(self):
        names = ["Svar från Boverket", "Svar från Skatteverket", "Svar från Boverket 2", "Svar 4", "Svar 5"]
        item = {"title": "Remiss", "url": "/remisser/2026/12/r/", "published": "2026-12-01", "id": "Diarienummer: S2026/00001",
                "attachments": [{"name": n, "url": "/contentassets/a/%d.pdf" % i} for i, n in enumerate(names)],
                "shortcuts": [{"name": "Fil på sajten", "url": "/globalassets/x/y.pdf"}, {"name": "Sida", "url": "/rattsliga-dokument/z/"},
                              {"name": "Extern fil", "url": "https://example.org/a.pdf"}, {"name": "Absolut fil", "url": "https://www.regeringen.se/globalassets/q.docx"}]}
        self.use({"api/codes.json": CODES, "remisser.json": [item], "/remisser/2026/12/r.md": "# Remiss\n\nIngress."})

    def run_hamta(self, **kw):
        self.lists()
        return rg.hamta_dokument("/remisser/2026/12/r/", self.out, **kw)

    def test_max_filer_limits_downloads_and_explains(self):
        manifest = self.run_hamta(vad=["bilagor"], max_filer=2)
        self.assertEqual(len(manifest["filer"]), 2)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(manifest["ej_hamtade"]["antal"], 3)
        self.assertIn("--matcha", manifest["ej_hamtade"]["tips"])
        self.assertIn("--max-filer", manifest["ej_hamtade"]["tips"])
        everything = self.run_hamta(vad=["bilagor"], max_filer=50)
        self.assertNotIn("ej_hamtade", everything)

    def test_matcha_selects_before_the_limit_is_applied(self):
        manifest = self.run_hamta(vad=["bilagor"], matcha="boverket", max_filer=5)
        self.assertEqual(len(manifest["filer"]), 2)
        self.assertNotIn("ej_hamtade", manifest)
        self.assertEqual(sorted(c[0].rsplit("/", 1)[1] for c in self.calls), ["0.pdf", "2.pdf"])

    def test_genvagar_downloads_only_files_on_www_regeringen_se(self):
        manifest = self.run_hamta(vad=["genvagar"])
        self.assertEqual(sorted(c[0] for c in self.calls), ["https://www.regeringen.se/globalassets/q.docx", "https://www.regeringen.se/globalassets/x/y.pdf"])
        self.assertEqual({f["typ"] for f in manifest["filer"]}, {"genväg"})
        self.assertEqual(manifest["hoppade_over"], [])

    def test_limit_counts_attachments_and_shortcuts_together(self):
        manifest = self.run_hamta(vad=["bilagor", "genvagar"], max_filer=6)
        self.assertEqual(len(manifest["filer"]), 6)
        self.assertEqual(manifest["ej_hamtade"]["antal"], 1)

    def test_cli_validates_new_flags(self):
        for argv in (("hamta", "/x/y", "--max-filer", "0"), ("hamta", "/x/y", "--max-filer", "501"), ("hamta", "/x/y", "--vad", "sidor")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = rg.main(list(argv))
            self.assertEqual((code, json.loads(out.getvalue())["fel"]["typ"]), (2, "indata"), argv)


class Remisser(BaseCase):
    def setUp(self):
        super().setUp()
        self.saved_remisser = (rg.stockholm_date, rg.time.sleep, rg.MAX_REMISS_PAGES)
        rg.stockholm_date = lambda now_utc=None: "2026-12-03"
        rg.time.sleep = lambda seconds: None
        self.items = []
        self.mds = {}

    def tearDown(self):
        rg.stockholm_date, rg.time.sleep, rg.MAX_REMISS_PAGES = self.saved_remisser
        super().tearDown()

    def add(self, index, frist_text, published, attachments=1, chains=False):
        path = "/remisser/2026/11/r%d/" % index
        item = {"title": "Remiss %d" % index, "url": path, "published": published, "id": "Diarienummer: S2026/%05d" % index,
                "senders": ["1294"], "attachments": [{"name": "a%d" % i, "url": "/contentassets/a/%d-%d.pdf" % (index, i)} for i in range(attachments)]}
        if chains:
            item["chains"] = ["c"]
        self.items.append(item)
        self.mds[path.rstrip("/") + ".md"] = "# Remiss %d\n\n%s" % (index, frist_text)

    def go(self, **query):
        net = self.use(dict({"api/codes.json": CODES, "remisser.json": self.items}, **self.mds))
        self.net = net
        return rg.regering_remisser(query)

    def md_requests(self):
        return [u for u in self.net.requests if u.endswith(".md")]

    def test_deadlines_open_flag_and_row_fields(self):
        self.add(1, "Sista dag att svara på remissen är den den 15 januari 2027.", "2026-12-01", attachments=3, chains=True)
        self.add(2, "Sista dag att svara på remissen är den 2 december 2026.", "2026-11-20")
        self.add(3, "Ingen frist här.", "2026-11-10")
        result = self.go(dagar=60)
        rows = {r["titel"]: r for r in result["remisser"]}
        self.assertEqual([r["titel"] for r in result["remisser"]], ["Remiss 1", "Remiss 2", "Remiss 3"])
        self.assertEqual((rows["Remiss 1"]["sista_svarsdag"], rows["Remiss 1"]["oppen"], rows["Remiss 1"]["antal_bilagor"]), ("2027-01-15", True, 3))
        self.assertEqual((rows["Remiss 2"]["sista_svarsdag"], rows["Remiss 2"]["oppen"]), ("2026-12-02", False))
        self.assertNotIn("sista_svarsdag", rows["Remiss 3"])
        self.assertNotIn("oppen", rows["Remiss 3"])
        self.assertEqual((rows["Remiss 1"]["diarienummer"], rows["Remiss 1"]["departement"], rows["Remiss 1"]["har_lagstiftningskedja"]), ("S2026/00001", ["Utbildningsdepartementet"], True))
        self.assertEqual((result["idag"], result["traffar"], result["genomsokta"]), ("2026-12-03", 3, 3))

    def test_deadline_today_counts_as_open(self):
        self.add(1, "Sista dag att svara på remissen är den 3 december 2026.", "2026-11-01")
        self.assertTrue(self.go(dagar=60)["remisser"][0]["oppen"])

    def test_only_the_returned_page_is_fetched_and_results_are_cached(self):
        for i in range(10):
            self.add(i, "Sista dag att svara på remissen är den 1 mars 2027.", "2026-11-%02d" % (i + 1))
        result = self.go(antal=4, dagar=60)
        self.assertEqual((result["visar"], result["traffar"], len(self.md_requests())), (4, 10, 4))
        self.go(antal=4, dagar=60)
        self.assertEqual(len(self.md_requests()), 4 - 4)  # all from the dok-frist cache
        self.assertTrue(any(n.startswith("dok-frist-") for n in os.listdir(rg.CACHE_DIR)))

    def test_oppna_scans_newest_first_until_enough_open_ones(self):
        for i in range(12):  # newest first: r11 ... r0; only every third is still open
            self.add(i, "Sista dag att svara på remissen är den %s." % ("1 mars 2027" if i % 3 == 0 else "1 november 2026"), "2026-11-%02d" % (i + 1))
        result = self.go(oppna=True, antal=2, dagar=60)
        self.assertEqual([r["titel"] for r in result["remisser"]], ["Remiss 9", "Remiss 6"])
        self.assertNotIn("avbruten", result)
        self.assertLessEqual(result["genomsokta"], 8)

    def test_oppna_scan_is_cut_off_at_the_page_limit(self):
        rg.MAX_REMISS_PAGES = 5
        for i in range(20):
            self.add(i, "Sista dag att svara på remissen är den 1 november 2026.", "2026-11-%02d" % (i + 1))
        result = self.go(oppna=True, antal=3, dagar=60)
        self.assertEqual((result["visar"], result["genomsokta"], result["avbruten"]), (0, 5, True))
        self.assertIn("avbröts", result["anmarkning"])
        self.assertEqual(len(self.md_requests()), 5)

    def test_filters_and_date_range(self):
        self.add(1, "Sista dag att svara på remissen är den 1 mars 2027.", "2026-11-25")
        self.add(2, "Sista dag att svara på remissen är den 1 mars 2027.", "2026-06-01")
        self.assertEqual([r["titel"] for r in self.go(dagar=30)["remisser"]], ["Remiss 1"])
        self.assertEqual([r["titel"] for r in self.go(**{"from": "2026-05-01", "tom": "2026-06-30"})["remisser"]], ["Remiss 2"])
        self.assertEqual(self.go(departement="finans", dagar=365)["remisser"], [])

    def test_network_failure_on_every_page_is_reported_as_network_error(self):
        self.add(1, "x", "2026-11-25")
        net = self.use({"api/codes.json": CODES, "remisser.json": self.items})
        net.routes["/remisser/2026/11/r1.md"] = rg.NetworkError("blockerat", "https://g0v.se/x.md")
        net.fetch_text = lambda url, timeout=0: (_ for _ in ()).throw(rg.NetworkError("blockerat", url)) if url.endswith(".md") else None
        rg.fetch_text = net.fetch_text
        with self.assertRaises(rg.NetworkError):
            rg.regering_remisser({"dagar": 60})

    def test_cli_validation_and_export(self):
        self.add(1, "Sista dag att svara på remissen är den 1 mars 2027.", "2026-11-25")
        self.use(dict({"api/codes.json": CODES, "remisser.json": self.items}, **self.mds))
        for argv in (("remisser", "--antal", "61"), ("remisser", "--dagar", "5", "--from", "2026-01-01")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = rg.main(list(argv))
            self.assertEqual(code, 2, argv)
        out = io.StringIO()
        path = os.path.join(self.tmp, "r.csv")
        with contextlib.redirect_stdout(out):
            code = rg.main(["remisser", "--dagar", "60", "--spara", path])
        self.assertEqual((code, json.loads(out.getvalue())["rader"]), (0, 1))

    def test_deadline_cache_outlives_page_cache(self):
        rg.cache_put("dok-frist-a.json", {"frist": None})
        rg.cache_put("dok-b.json", "md")
        old = time.time() - rg.DOC_TTL - 60
        for name in ("dok-frist-a.json", "dok-b.json"):
            os.utime(os.path.join(rg.CACHE_DIR, name), (old, old))
        rg.prune_documents()
        self.assertEqual(sorted(n for n in os.listdir(rg.CACHE_DIR) if n.startswith("dok-")), ["dok-frist-a.json"])
        older = time.time() - rg.LIST_TTL - 60
        os.utime(os.path.join(rg.CACHE_DIR, "dok-frist-a.json"), (older, older))
        rg.prune_documents()
        self.assertEqual([n for n in os.listdir(rg.CACHE_DIR) if n.startswith("dok-")], [])


class ArendenYearWeek(BaseCase):
    DATA = [
        {"title": "A", "year": 2026, "week": 48, "meeting_date": "2026-11-26", "source": "/regeringsarenden/v48/"},
        {"title": "B", "year": 2025, "week": 3, "meeting_date": "2025-01-16"},
        {"title": "C", "year": "x", "week": True, "meeting_date": "2025-02-01"},
    ]

    def test_output_and_filters(self):
        self.use({"api/regeringsarenden.json": self.DATA})
        result = rg.search_regeringsarenden({})
        self.assertEqual((result["arenden"][0]["ar"], result["arenden"][0]["vecka"]), (2026, 48))
        self.assertNotIn("ar", result["arenden"][1])  # malformed year/week are dropped, not the item
        self.assertEqual([a["arende"] for a in rg.search_regeringsarenden({"ar": 2025})["arenden"]], ["B"])
        self.assertEqual([a["arende"] for a in rg.search_regeringsarenden({"ar": 2025, "vecka": 3})["arenden"]], ["B"])
        self.assertIn("inte bevis", result["anmarkning"])

    def test_cli_and_wording(self):
        self.use({"api/regeringsarenden.json": self.DATA})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rg.main(["arenden", "--ar", "2026", "--vecka", "48"])
        self.assertEqual((code, json.loads(out.getvalue())["traffar"]), (0, 1))
        parser_text = rg.build_parser().format_help() + rg.build_parser()._subparsers._group_actions[0].choices["arenden"].format_help()
        self.assertIn("PLANERADE", parser_text)
        self.assertNotIn("beslutat om", parser_text)


if __name__ == "__main__":
    unittest.main()
