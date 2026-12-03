"""Offline tests for skills/riksdagen/scripts/riksdagen.py (standard library only, no network)."""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
import zipfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "skills" / "riksdagen" / "scripts" / "riksdagen.py"
spec = importlib.util.spec_from_file_location("riksdagen_script", SCRIPT)
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


def run_cli(argv):
    """Run main() and return (exit code, parsed JSON on stdout)."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        try:
            code = r.main(argv)
        except SystemExit as exit_:
            code = exit_.code
    return code, json.loads(buffer.getvalue())


class TextHelpers(unittest.TestCase):
    def test_as_array_wraps_single_object(self):
        self.assertEqual(r.as_array({"a": 1}), [{"a": 1}])
        self.assertEqual(r.as_array([1, 2]), [1, 2])
        self.assertEqual(r.as_array(None), [])

    def test_compact_drops_empties_but_keeps_zero_and_false(self):
        value = {"a": None, "b": "", "d": {}, "e": 0, "f": False, "g": [{"x": None}, {"y": 1}], "h": []}
        self.assertEqual(r.compact(value), {"e": 0, "f": False, "g": [{"y": 1}], "h": []})

    def test_compact_keeps_top_level_empty_list_only(self):
        self.assertEqual(r.compact({"dokument": [], "inner": {"lista": []}}), {"dokument": []})

    def test_slice_text_windows_and_next_offset(self):
        text = "Första stycket.\n" + "x" * 100
        first = r.slice_text(text, 0, 50)
        self.assertEqual(first["offset"], 0)
        self.assertEqual(first["total_chars"], len(text))
        self.assertIn("next_offset", first)
        last = r.slice_text(text, first["next_offset"], 5000)
        self.assertNotIn("next_offset", last)
        self.assertEqual(first["text"] + last["text"], text)

    def test_slice_text_offset_beyond_end(self):
        self.assertEqual(r.slice_text("abc", 99, 10)["text"], "")

    def test_html_to_text(self):
        html = "<p>Riksdagen godk&auml;nner&nbsp;f&ouml;rslaget.</p><p>Andra<br/>raden &#8211; &#x41;</p><style>p{}</style>"
        self.assertEqual(r.html_to_text(html), "Riksdagen godkänner förslaget.\nAndra\nraden – A")
        self.assertEqual(r.html_to_text(None), "")

    def test_excerpt(self):
        self.assertEqual(r.excerpt("Motion till <mark>riksdagen</mark>\n 2025/26:39"), "Motion till riksdagen 2025/26:39")
        self.assertIsNone(r.excerpt("  "))
        cut = r.excerpt("ord " * 200, 50)
        self.assertTrue(cut.endswith("…"))
        self.assertLessEqual(len(cut), 51)

    def test_to_int(self):
        self.assertEqual(r.to_int("62"), 62)
        self.assertEqual(r.to_int(""), 0)
        self.assertEqual(r.to_int(None, 7), 7)


class Dates(unittest.TestCase):
    def test_stockholm_summer_and_winter_time(self):
        self.assertEqual(r.today(datetime(2026, 7, 1, 22, 30, tzinfo=timezone.utc)), "2026-07-02")
        self.assertEqual(r.today(datetime(2026, 12, 1, 22, 30, tzinfo=timezone.utc)), "2026-12-01")
        self.assertEqual(r.today(datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc)), "2026-12-02")

    def test_dst_switch_dates_2026(self):
        # DST 2026: starts Sunday 29 March 01:00 UTC, ends Sunday 25 October 01:00 UTC.
        self.assertEqual(r.stockholm_now(datetime(2026, 3, 29, 0, 59, tzinfo=timezone.utc)).hour, 1)
        self.assertEqual(r.stockholm_now(datetime(2026, 3, 29, 1, 0, tzinfo=timezone.utc)).hour, 3)
        self.assertEqual(r.stockholm_now(datetime(2026, 10, 25, 0, 59, tzinfo=timezone.utc)).hour, 2)
        self.assertEqual(r.stockholm_now(datetime(2026, 10, 25, 1, 0, tzinfo=timezone.utc)).hour, 2)

    def test_riksmote_for(self):
        self.assertEqual(r.riksmote_for(datetime(2026, 12, 3, tzinfo=timezone.utc)), "2026/27")
        self.assertEqual(r.riksmote_for(datetime(2026, 8, 31, 12, tzinfo=timezone.utc)), "2025/26")
        self.assertEqual(r.riksmote_for(datetime(2026, 9, 1, 12, tzinfo=timezone.utc)), "2026/27")
        self.assertEqual(r.riksmote_for(datetime(2099, 10, 1, tzinfo=timezone.utc)), "2099/00")

    def test_normalize_riksmote(self):
        for raw in ("2025/26", "2025/2026", "202526", "2025-26", " 2025 / 26 "):
            self.assertEqual(r.normalize_riksmote(raw), "2025/26")


class Validation(unittest.TestCase):
    def test_datum(self):
        self.assertEqual(r.v_datum("2025-09-01"), "2025-09-01")
        for bad in ("2025-9-1", "2025-13-01", "2025-02-30", "idag"):
            with self.assertRaises(argparse.ArgumentTypeError):
                r.v_datum(bad)

    def test_riksmote(self):
        self.assertEqual(r.v_riksmote("2025-2026"), "2025/26")
        with self.assertRaises(argparse.ArgumentTypeError):
            r.v_riksmote("25/26")

    def test_parti(self):
        self.assertEqual(r.v_parti("kd"), "KD")
        with self.assertRaises(argparse.ArgumentTypeError):
            r.v_parti("XX")

    def test_int_range(self):
        check = r.v_int(1, 100)
        self.assertEqual(check("20"), 20)
        for bad in ("0", "101", "x"):
            with self.assertRaises(argparse.ArgumentTypeError):
                check(bad)

    def test_split_codes_flattens_commas_and_repeats(self):
        self.assertEqual(r.split_codes(["mot,prop", "bet"], "--doktyp", 10, 20), ["mot", "prop", "bet"])
        self.assertIsNone(r.split_codes(None, "--doktyp", 10, 20))
        with self.assertRaises(r.RiksdagError) as ctx:
            r.split_codes([",".join(["a"] * 11)], "--doktyp", 10, 20)
        self.assertEqual(ctx.exception.typ, "indata")

    def test_cli_usage_errors_are_json_with_exit_2(self):
        for argv in (["sok-dokument", "--from", "2025-13-01"], ["sok-dokument", "--antal", "500"], ["nej"], []):
            code, out = run_cli(argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(out["fel"]["typ"], "indata")
            self.assertTrue(out["fel"]["atgard"])

    def test_inkludera_tidigare_requires_a_filter(self):
        with self.assertRaises(r.RiksdagError) as ctx:
            r.search_ledamoter({"inkludera_tidigare": True})
        self.assertEqual(ctx.exception.typ, "indata")


class UrlBuilding(unittest.TestCase):
    def test_skips_empty_repeats_arrays_and_asks_for_json(self):
        url = r.build_url("kalender/", {"org": ["kamm", "FiU"], "akt": None, "sz": 5, "tom": ""})
        self.assertEqual(url, "https://data.riksdagen.se/kalender/?org=kamm&org=FiU&sz=5&utformat=json")

    def test_utf8_is_percent_encoded(self):
        self.assertIn("sok=k%C3%A4rnkraft", r.build_url("dokumentlista/", {"sok": "kärnkraft"}))

    def test_search_dokument_maps_to_the_parameter_names_the_api_honours(self):
        page = {"dokumentlista": {"@traffar": "0", "@sida": "1", "@sidor": "0"}}
        with mock.patch.object(r, "fetch_json", return_value=page) as fetch:
            r.search_dokument({"sok": "kärnkraft", "doktyp": ["mot", "prop"], "rm": "2025/2026", "utskott": "UbU",
                               "beteckning": "UbU3", "nummer": "39", "intressent_id": "123", "from": "2025-09-01",
                               "tom": "2025-12-31", "sida": 2, "antal": 5})
        query = dict(__import__("urllib.parse").parse.parse_qsl(fetch.call_args[0][0].split("?", 1)[1]))
        self.assertEqual(query, {
            "sok": "kärnkraft", "doktyp": "mot,prop", "rm": "2025/26", "org": "UbU", "bet": "UbU3", "nr": "39",
            "iid": "123", "from": "2025-09-01", "tom": "2025-12-31", "sort": "rel", "sortorder": "desc",
            "p": "2", "sz": "5", "utformat": "json"})

    def test_search_dokument_sorts_by_date_without_search_text(self):
        page = {"dokumentlista": {"@traffar": "0"}}
        with mock.patch.object(r, "fetch_json", return_value=page) as fetch:
            r.search_dokument({"doktyp": ["bet"], "ordning": "stigande"})
        url = fetch.call_args[0][0]
        self.assertIn("sort=datum", url)
        self.assertIn("sortorder=asc", url)

    def test_http_get_refuses_other_hosts(self):
        with self.assertRaises(r.RiksdagError):
            r.http_get("https://example.com/x")


class SearchResults(unittest.TestCase):
    def test_search_dokument_result_shape_and_single_object_quirk(self):
        page = {"dokumentlista": {"@traffar": "62", "@sida": "1", "@sidor": "13", "dokument": {
            "dok_id": "HD0239", "titel": "T", "doktyp": "mot", "subtyp": "Enskild motion", "rm": "2025/26",
            "beteckning": "39", "datum": "2025-09-10 00:00:00", "organ": "UbU", "notis": "Motion till <mark>riksdagen</mark>"}}}
        with mock.patch.object(r, "fetch_json", return_value=page):
            result = r.search_dokument({"sok": "x"})
        self.assertEqual((result["traffar"], result["sida"], result["sidor"], result["nasta_sida"]), (62, 1, 13, 2))
        doc = result["dokument"][0]
        self.assertEqual(doc["datum"], "2025-09-10")
        self.assertEqual(doc["sammanfattning"], "Motion till riksdagen")
        self.assertEqual(doc["url"], "https://www.riksdagen.se/sv/dokument-och-lagar/dokument/_HD0239/")

    def test_unparsable_answer_is_a_kalla_error(self):
        with mock.patch.object(r, "fetch_json", return_value=None):
            with self.assertRaises(r.RiksdagError) as ctx:
                r.search_dokument({"sok": "x"})
        self.assertEqual(ctx.exception.typ, "kalla")
        self.assertIn("utformat=json", ctx.exception.url)

    def test_get_dokument_missing_is_saknas(self):
        with mock.patch.object(r, "fetch_json", return_value=None):
            with self.assertRaises(r.RiksdagError) as ctx:
                r.get_dokument("FINNSINTE")
        self.assertEqual(ctx.exception.typ, "saknas")

    def test_get_dokument_text_window_and_decisions(self):
        status = {"dokumentstatus": {
            "dokument": {"dok_id": "HC01FiU1", "titel": "Budget", "doktyp": "bet", "subtyp": "bet",
                         "datum": "2024-11-22 00:00:00", "html": "<p>" + "Text. " * 300 + "</p>"},
            "dokutskottsforslag": {"utskottsforslag": {
                "punkt": "1", "forslag": "Riksdagen godk&auml;nner.<BR/>", "beslutstyp": "röstning",
                "votering_id": "f465", "motforslag_partier": '"S"'}}}}
        with mock.patch.object(r, "fetch_json", return_value=status):
            result = r.get_dokument("HC01FiU1", True, 0, 500)
        self.assertNotIn("subtyp", result)
        self.assertEqual(result["utskottsforslag"], [{"punkt": "1", "forslag": "Riksdagen godkänner.", "beslutstyp": "röstning",
                                                      "votering_id": "f465", "reservation_partier": "S"}])
        self.assertLessEqual(len(result["text"]["text"]), 500)
        self.assertIn("next_offset", result["text"])
        with mock.patch.object(r, "fetch_json", return_value=status):
            self.assertNotIn("text", r.get_dokument("HC01FiU1", False))

    def test_search_anforanden_next_page_only_when_full(self):
        speech = lambda n: {"dok_id": "HD1", "anforande_nummer": n, "replik": "Y" if n == "2" else "N"}
        with mock.patch.object(r, "fetch_json", return_value={"anforandelista": {"anforande": [speech("1"), speech("2")]}}):
            full = r.search_anforanden({"antal": 2})
            partial = r.search_anforanden({"antal": 5})
        self.assertEqual(full["nasta_sida"], 2)
        self.assertEqual([a["replik"] for a in full["anforanden"]], [False, True])
        self.assertNotIn("nasta_sida", partial)

    def test_search_ledamoter_surname_filter_and_sort(self):
        person = lambda first, last: {"intressent_id": first + last, "tilltalsnamn": first, "efternamn": last,
                                      "sorteringsnamn": "%s,%s" % (last, first), "parti": "S"}
        people = {"personlista": {"person": [person("Örjan", "Öberg"), person("Zeke", "Ahl"), person("Anna", "Ahl")]}}
        with mock.patch.object(r, "fetch_json", return_value=people):
            result = r.search_ledamoter({})
        self.assertEqual([p["namn"] for p in result["ledamoter"]], ["Anna Ahl", "Zeke Ahl", "Örjan Öberg"])
        with mock.patch.object(r, "fetch_json", return_value=people):
            result = r.search_ledamoter({"namn": "Anna Ahl"})
        self.assertEqual([p["namn"] for p in result["ledamoter"]], ["Anna Ahl"])


class Voteringar(unittest.TestCase):
    def test_grouping_reads_empty_counts_as_zero(self):
        rows = {"voteringlista": {"votering": [
            {"parti": "C", "Ja": "", "Nej": "", "Frånvarande": "6", "Avstår": "42"},
            {"parti": "M", "Ja": "118", "Nej": "", "Frånvarande": "18", "Avstår": ""}]}}
        with mock.patch.object(r, "fetch_json", return_value=rows) as fetch:
            result = r.search_voteringar({"rm": "2024/25", "beteckning": "FiU1", "gruppering": "parti"})
        self.assertEqual(result["grupper"], [
            {"parti": "C", "ja": 0, "nej": 0, "avstar": 42, "franvarande": 6},
            {"parti": "M", "ja": 118, "nej": 0, "avstar": 0, "franvarande": 18}])
        self.assertIn("sz=500", fetch.call_args[0][0])
        self.assertIn("gruppering=parti", fetch.call_args[0][0])

    def test_individual_votes_single_object(self):
        row = {"votering_id": "V1", "rm": "2024/25", "beteckning": "FiU1", "punkt": "1", "namn": "Kenneth",
               "parti": "S", "rost": "Frånvarande", "systemdatum": "2024-11-27 16:18:18"}
        with mock.patch.object(r, "fetch_json", return_value={"voteringlista": {"votering": row}}):
            result = r.search_voteringar({"intressent_id": "1"})
        self.assertEqual(result["roster"][0]["datum"], "2024-11-27")
        self.assertEqual(result["visar"], 1)

    def test_get_votering_totals_per_party_and_optional_members(self):
        ballot = lambda parti, rost, namn="X": {"dok_id": "HC01FiU1", "votering_id": "F465", "punkt": "1", "rm": "2024/25",
                                               "beteckning": "FiU1", "avser": "sakfrågan", "datum": "2024-11-27 00:00:00",
                                               "parti": parti, "rost": rost, "namn": namn}
        data = {"votering": {"dokument": {"titel": "Budget"}, "dokvotering": {"votering": [
            ballot("M", "Ja"), ballot("M", "Ja"), ballot("S", "Nej"), ballot("C", "Avstår"), ballot("S", "Frånvarande")]}}}
        with mock.patch.object(r, "fetch_json", return_value=data):
            result = r.get_votering("f465")
            with_members = r.get_votering("f465", True)
        self.assertEqual(result["utfall"], "Ja")
        self.assertEqual(result["totalt"], {"ja": 2, "nej": 1, "avstar": 1, "franvarande": 1})
        self.assertEqual([p["parti"] for p in result["per_parti"]], ["C", "M", "S"])
        self.assertNotIn("ledamoter", result)
        self.assertEqual(len(with_members["ledamoter"]), 5)

    def test_get_votering_without_report_reads_ballots_from_the_vote_list(self):
        # A vote outside a committee report (e.g. on a proposed prime minister) has a document but no ballots.
        bare = {"votering": {"dokument": {"titel": "Omröstning: Prövning", "rm": "2026/27", "beteckning": "1015-1",
                                          "dok_id": "HE191015-1", "datum": "2026-10-15 00:00:00"}}}
        row = lambda vid, parti, rost: {"votering_id": vid, "rm": "2026/27", "beteckning": "1015-1", "punkt": "0",
                                        "avser": "frågan", "parti": parti, "rost": rost, "namn": "X"}
        lst = {"voteringlista": {"votering": [row("3C26", "M", "Ja"), row("3C26", "S", "Nej"), row("3C26", "S", "Nej"), row("OTHER", "S", "Ja")]}}
        with mock.patch.object(r, "fetch_json", side_effect=[bare, lst]) as fetch:
            result = r.get_votering("3c26", True)
        self.assertIn("bet=1015-1", fetch.call_args_list[1][0][0])
        self.assertEqual(result["totalt"], {"ja": 1, "nej": 2, "avstar": 0, "franvarande": 0})
        self.assertEqual((result["utfall"], result["titel"], result["datum"]), ("Nej", "Omröstning: Prövning", "2026-10-15"))
        self.assertEqual(result["behandlat_dok_id"], "HE191015-1")
        self.assertEqual(len(result["ledamoter"]), 3)

    def test_ledamot_accepts_uuid_ids_of_historical_members(self):
        args = r.build_parser().parse_args(["ledamot", "d4526171-7191-479c-946d-b7d2c0c1b278"])
        self.assertEqual(args.intressent_id, "d4526171-7191-479c-946d-b7d2c0c1b278")

    def test_contradictory_arguments_are_input_errors_and_unknown_codes_get_a_note(self):
        parse = r.build_parser().parse_args
        for argv in (["sok-dokument", "--from", "2026-12-01", "--tom", "2026-01-01"],
                     ["nytt", "--sedan", "2999-01-01"],
                     ["sok-anforanden", "--exkludera-repliker", "--bara-repliker"]):
            with self.assertRaises(r.RiksdagError) as ctx:
                r.check_args(parse(argv))
            self.assertEqual(ctx.exception.typ, "indata", argv)
        self.assertIn("--doktyp foo", r.check_args(parse(["sok-dokument", "--doktyp", "mot,foo"])))
        self.assertIn("--organ XXX", r.check_args(parse(["kalender", "--organ", "XXX"])))
        self.assertIsNone(r.check_args(parse(["sok-dokument", "--doktyp", "mot,bet", "--utskott", "mju"])))
        self.assertIsNone(r.check_args(parse(["kalender", "--organ", "MjU", "--aktivitet", "vo"])))
        self.assertTrue(r.is_empty_answer({"traffar": 0, "dokument": []}))
        self.assertTrue(r.is_empty_answer({"per_doktyp": {"foo": 0}, "dokument": [], "kommande": []}))
        self.assertFalse(r.is_empty_answer({"traffar": 1535, "dokument": [{}]}))  # a valid code missing from the local list
        odd = parse(["sok-dokument", "--sok", 'a"b'])
        r.check_args(odd)
        self.assertEqual(odd.sok, "a b")
        with self.assertRaises(r.RiksdagError):
            r.parse_grupper("S,V;S,M")
        with self.assertRaises(r.RiksdagError):
            r.check_download_url(r.BASE + "/../etc/passwd")
        self.assertEqual(r.summarise_person({"valkrets": "Fyrstadskretsen\r\nLedamot av Andra ka"})["valkrets"], "Fyrstadskretsen")

    def test_get_votering_unknown_is_saknas(self):
        with mock.patch.object(r, "fetch_json", return_value={"votering": {"dokvotering": None}}):
            with self.assertRaises(r.RiksdagError) as ctx:
                r.get_votering("0" * 36)
        self.assertEqual(ctx.exception.typ, "saknas")


class Kalender(unittest.TestCase):
    EVENT = lambda self, start, title: {"DTSTART": start, "DTEND": start, "SUMMARY": title, "LOCATION": "Kammaren",
                                        "DESCRIPTION": ["Efter debattens slut", "Rad ett\\nStatssekreterare A\\, Finansdep"]}

    def test_filters_dates_itself_and_sorts(self):
        data = {"kalenderlista": {"kalender": [self.EVENT("20261210T090000", "Senare"), self.EVENT("20261101T090000", "Passerad"),
                                               self.EVENT("20261202T143000", "Tidigare")]}}
        with mock.patch.object(r, "fetch_json", return_value=data) as fetch:
            result = r.get_kalender({"from": "2026-12-01"})
            narrowed = r.get_kalender({"from": "2026-11-01", "tom": "2026-12-05", "antal": 1})
        self.assertEqual([e["titel"] for e in result["handelser"]], ["Tidigare", "Senare"])
        self.assertEqual(result["handelser"][0]["start"], "2026-12-02 14:30")
        self.assertEqual(result["handelser"][0]["beskrivning"], "Efter debattens slut Rad ett Statssekreterare A, Finansdep")
        self.assertEqual((narrowed["traffar"], narrowed["visar"]), (2, 1))
        self.assertEqual(narrowed["handelser"][0]["titel"], "Passerad")
        # Without organ/aktivitet every organ code is requested, otherwise the API answers with an HTML form.
        self.assertIn("org=kamm&org=AU", fetch.call_args_list[0][0][0])

    def test_aktivitet_alone_does_not_send_default_organ(self):
        with mock.patch.object(r, "fetch_json", return_value={"kalenderlista": {}}) as fetch:
            r.get_kalender({"aktivitet": ["vo"]})
        self.assertNotIn("org=", fetch.call_args[0][0])
        self.assertIn("akt=vo", fetch.call_args[0][0])


class Network(unittest.TestCase):
    def setUp(self):
        sleep = mock.patch.object(r.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def http_error(self, code, body=b""):
        return urllib.error.HTTPError(r.BASE + "/x", code, "err", {}, io.BytesIO(body))

    def test_unreachable_host_is_natverk_with_url_and_hint(self):
        with mock.patch.object(r.urllib.request, "urlopen", side_effect=urllib.error.URLError(ConnectionRefusedError())):
            code, out = run_cli(["referens"] if False else ["dokument", "HD0239"])
        self.assertEqual(code, 4)
        self.assertEqual(out["fel"]["typ"], "natverk")
        self.assertIn("data.riksdagen.se", out["fel"]["atgard"])
        self.assertTrue(out["fel"]["url"].startswith("https://data.riksdagen.se/dokumentstatus/HD0239"))

    def test_proxy_403_is_natverk(self):
        with mock.patch.object(r.urllib.request, "urlopen", side_effect=self.http_error(403, b"blocked by proxy")):
            code, out = run_cli(["dokument", "HD0239"])
        self.assertEqual((code, out["fel"]["typ"]), (4, "natverk"))

    def test_upstream_5xx_is_kalla_after_retries(self):
        with mock.patch.object(r.urllib.request, "urlopen", side_effect=lambda *a, **k: (_ for _ in ()).throw(self.http_error(503))) as opener:
            code, out = run_cli(["dokument", "HD0239"])
        self.assertEqual((code, out["fel"]["typ"]), (5, "kalla"))
        self.assertEqual(opener.call_count, r.RETRIES + 1)

    def test_404_gives_saknas(self):
        with mock.patch.object(r.urllib.request, "urlopen", side_effect=self.http_error(404)):
            code, out = run_cli(["dokument", "HD0239"])
        self.assertEqual((code, out["fel"]["typ"]), (3, "saknas"))

    def test_retry_then_success(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({"dokumentlista": {"@traffar": "0"}}).encode()
        with mock.patch.object(r.urllib.request, "urlopen", side_effect=[self.http_error(500), response]):
            code, out = run_cli(["sok-dokument", "--sok", "x"])
        self.assertEqual((code, out["traffar"]), (0, 0))

    def test_unexpected_exception_never_prints_traceback(self):
        with mock.patch.object(r, "referens", side_effect=RuntimeError("boom")):
            code, out = run_cli(["referens"])
        self.assertEqual((code, out["fel"]["typ"]), (5, "kalla"))


class Commands(unittest.TestCase):
    def test_referens_has_codes_and_dates(self):
        code, out = run_cli(["referens"])
        self.assertEqual(code, 0)
        self.assertRegex(out["idag"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertRegex(out["aktuellt_riksmote"], r"^\d{4}/\d{2}$")
        self.assertIn("mot", out["riksdagen"]["dokumenttyper"])
        self.assertIn("FiU", out["riksdagen"]["utskott"])

    def test_partioversikt_runs_once_per_party(self):
        calls = []

        def fake(query):
            calls.append(query["parti"])
            return {"traffar": 1, "dokument": [{"dok_id": "D" + query["parti"]}]}

        with mock.patch.object(r, "search_dokument", side_effect=fake):
            result = r.partioversikt("kärnkraft", "2025/2026", ["mot"], 3)
        self.assertEqual(sorted(calls), sorted(["S", "M", "SD", "C", "V", "KD", "L", "MP"]))
        self.assertEqual(list(result["partier"]), ["S", "M", "SD", "C", "V", "KD", "L", "MP"])
        self.assertEqual(result["rm"], "2025/26")
        self.assertEqual(result["partier"]["SD"], {"traffar": 1, "dokument": [{"dok_id": "DSD"}]})

    def test_partioversikt_keeps_other_parties_when_one_fails_upstream(self):
        def fake(query):
            if query["parti"] == "L":
                raise r.RiksdagError("kalla", "trasig", "försök igen", "https://data.riksdagen.se/x")
            return {"traffar": 0, "dokument": []}

        with mock.patch.object(r, "search_dokument", side_effect=fake):
            result = r.partioversikt("x", None, ["mot"], 5)
        self.assertEqual(result["partier"]["L"]["fel"]["typ"], "kalla")
        self.assertEqual(result["partier"]["S"], {"traffar": 0, "dokument": []})

    def test_partioversikt_network_error_aborts(self):
        with mock.patch.object(r, "search_dokument", side_effect=r.RiksdagError("natverk", "nere", "x", "u")):
            code, out = run_cli(["partioversikt", "--sok", "x"])
        self.assertEqual((code, out["fel"]["typ"]), (4, "natverk"))


class FakeResponse:
    """Minimal urlopen() result: context manager with headers and read()."""

    def __init__(self, data, length=True):
        self.data = data
        self.pos = 0
        self.headers = {"Content-Length": str(len(data))} if length else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        chunk = self.data[self.pos:self.pos + n] if n >= 0 else self.data[self.pos:]
        self.pos += len(chunk)
        return chunk


class Filenames(unittest.TestCase):
    def test_example_name(self):
        name = r.safe_filename(["2024-25", "FiU1", "HC01FiU1", "Statens budget 2025"], "pdf")
        self.assertEqual(name, "2024-25_FiU1_HC01FiU1_statens-budget-2025.pdf")

    def test_swedish_letters_are_transliterated_not_dropped(self):
        self.assertEqual(r.slug("Försvaret & kärnkraften – Åre"), "forsvaret-karnkraften-are")

    def test_length_cap_and_no_separators(self):
        name = r.safe_filename(["2024-25", "a/b\\c", "../ID", "x" * 400], "pdf")
        self.assertLessEqual(len(name), 120)
        self.assertTrue(name.endswith(".pdf"))
        for bad in ("/", "\\", ".."):
            self.assertNotIn(bad, name)

    def test_unique_name(self):
        used = set()
        self.assertEqual(r.unique_name("a.pdf", used), "a.pdf")
        self.assertEqual(r.unique_name("a.pdf", used), "a_2.pdf")

    def test_download_url_must_be_on_the_declared_host(self):
        for bad in ("https://example.com/x", "http://data.riksdagen.se/x", "https://data.riksdagen.se.evil.test/x", "file:///etc/passwd"):
            with self.assertRaises(r.RiksdagError):
                r.check_download_url(bad)
        self.assertTrue(r.check_download_url(r.BASE + "/fil/ABC"))


class Downloads(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = r.Path(self.tmp.name)

    def test_announced_size_over_cap_is_skipped_without_any_request(self):
        with mock.patch.object(r.urllib.request, "urlopen") as opener:
            out = r.download_file(r.BASE + "/fil/X", self.dir, "a.pdf", 5 * 1024 * 1024, expected=39671814)
        self.assertEqual((out["status"], out["byte"]), ("hoppad", 39671814))
        opener.assert_not_called()
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_content_length_over_cap_is_skipped_before_reading(self):
        response = FakeResponse(b"x" * 100)
        with mock.patch.object(r.urllib.request, "urlopen", return_value=response):
            out = r.download_file(r.BASE + "/fil/X", self.dir, "a.bin", 10)
        self.assertEqual(out["status"], "hoppad")
        self.assertEqual(response.pos, 0)

    def test_streaming_overflow_without_content_length_removes_partial_file(self):
        with mock.patch.object(r.urllib.request, "urlopen", return_value=FakeResponse(b"x" * 200000, length=False)):
            out = r.download_file(r.BASE + "/fil/X", self.dir, "a.bin", 70000)
        self.assertEqual(out["status"], "hoppad")
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_saves_then_reports_existing_file_of_same_size(self):
        with mock.patch.object(r.urllib.request, "urlopen", return_value=FakeResponse(b"abc")):
            first = r.download_file(r.BASE + "/fil/X", self.dir, "a.bin", 1000)
        self.assertEqual((first["status"], first["byte"]), ("sparad", 3))
        self.assertEqual((self.dir / "a.bin").read_bytes(), b"abc")
        self.assertEqual(os.listdir(self.tmp.name), ["a.bin"])
        with mock.patch.object(r.urllib.request, "urlopen") as opener:
            second = r.download_file(r.BASE + "/fil/X", self.dir, "a.bin", 1000, expected=3)
        self.assertEqual(second["status"], "fanns_redan")
        opener.assert_not_called()

    def test_redirect_to_other_host_is_refused(self):
        handler = r._GuardedRedirect()
        request = urllib.request.Request(r.BASE + "/fil/X")
        with self.assertRaises(r.RiksdagError) as ctx:
            handler.redirect_request(request, None, 302, "Found", {}, "https://cdn.example.com/file")
        self.assertEqual(ctx.exception.typ, "kalla")

    def test_hamta_falls_back_to_text_without_attachments(self):
        status = {"dokumentstatus": {"dokument": {"dok_id": "sfs-1", "rm": "2026", "beteckning": "2026:1", "titel": "Förordning om test",
                                                  "html": "<p>Hej</p><p>Värld</p>"}}}
        with mock.patch.object(r, "fetch_json", return_value=status):
            out = r.hamta("sfs-1", self.tmp.name, None, 100)
        self.assertEqual([f["typ"] for f in out["filer"]], ["text"])
        saved = (self.dir / out["filer"][0]["fil"]).read_text(encoding="utf-8")
        self.assertEqual(saved, "Hej\nVärld")
        self.assertEqual(out["mapp"], str(self.dir.resolve()))

    def test_hamta_lists_oversized_attachment_under_hoppade_over(self):
        status = {"dokumentstatus": {"dokument": {"dok_id": "HC01FiU1", "rm": "2024/25", "beteckning": "FiU1", "titel": "Budget"},
                                     "dokbilaga": {"bilaga": {"filnamn": "x.pdf", "filstorlek": "39671814", "filtyp": "pdf",
                                                              "fil_url": r.BASE + "/fil/GUID"}}}}
        with mock.patch.object(r, "fetch_json", return_value=status), mock.patch.object(r.urllib.request, "urlopen") as opener:
            out = r.hamta("HC01FiU1", self.tmp.name, None, 5)
        opener.assert_not_called()
        self.assertEqual(out["filer"], []) if "filer" in out else None
        self.assertEqual(out["hoppade_over"][0]["byte"], 39671814)
        self.assertEqual(out["hoppade_over"][0]["url"], r.BASE + "/fil/GUID")

    def test_hamta_rejects_unknown_vad(self):
        with self.assertRaises(r.RiksdagError):
            r.hamta("X", self.tmp.name, ["video"], 10)


class Datasets(unittest.TestCase):
    XML = """<datasetlista>
<dataset><namn>anforande</namn><typ>anforande</typ><samling>anforande-202526</samling><rm>2025/26</rm><filnamn>anforande-202526.csv.zip</filnamn>
<storlek>1234</storlek><format>csv</format><filformat>zip</filformat><uppdaterad>2026-12-02 08:46:08</uppdaterad>
<url>/dataset/anforande/anforande-202526.csv.zip</url><description>Anföranden i kammaren.</description><beskrivning></beskrivning></dataset>
<dataset><namn>votering</namn><typ>votering</typ><samling>votering-201213</samling><rm>201213</rm><filnamn>votering-201213.json.zip</filnamn>
<storlek>99</storlek><format>json</format><filformat>zip</filformat><uppdaterad>2020-01-01 00:00:00</uppdaterad>
<url>/dataset/votering/votering-201213.json.zip</url><description></description><beskrivning>Voteringar.</beskrivning></dataset>
</datasetlista>"""

    def test_parse_catalogue(self):
        entries = r.parse_catalogue(self.XML)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["url"], "https://data.riksdagen.se/dataset/anforande/anforande-202526.csv.zip")
        self.assertEqual((entries[0]["storlek"], entries[0]["period"], entries[0]["beskrivning"]), (1234, "2025/26", "Anföranden i kammaren."))
        self.assertEqual(entries[1]["beskrivning"], "Voteringar.")

    def test_filters(self):
        entries = r.parse_catalogue(self.XML)
        self.assertEqual([e["namn"] for e in r.filter_datasets(entries, sok="anföranden")], ["anforande"])
        self.assertEqual([e["namn"] for e in r.filter_datasets(entries, typ=["VOTERING"])], ["votering"])
        self.assertEqual([e["namn"] for e in r.filter_datasets(entries, fmt="json")], ["votering"])
        self.assertEqual([e["namn"] for e in r.filter_datasets(entries, rm="2012/13")], ["votering"])
        self.assertEqual([e["namn"] for e in r.filter_datasets(entries, rm="2025-26")], ["anforande"])

    def test_bad_xml_is_kalla(self):
        with self.assertRaises(r.RiksdagError) as ctx:
            r.parse_catalogue("<html")
        self.assertEqual(ctx.exception.typ, "kalla")

    def test_hamta_dataset_by_name_and_ambiguity(self):
        entries = r.parse_catalogue(self.XML)
        with mock.patch.object(r, "load_catalogue", return_value=entries), tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(r.urllib.request, "urlopen", return_value=FakeResponse(b"PK")):
                out = r.hamta_dataset("votering-201213.json.zip", tmp, 10, False, None)
            self.assertEqual(out["fil"]["fil"], "votering-201213.json.zip")
            with self.assertRaises(r.RiksdagError):
                r.hamta_dataset("https://example.com/a.zip", tmp, 10, False, None)


class ZipGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = r.Path(self.tmp.name)

    def make_zip(self, members):
        path = self.root / "t.zip"
        with zipfile.ZipFile(str(path), "w") as zf:
            for name, data in members:
                zf.writestr(name, data)
        return path

    def test_extracts_normal_archive(self):
        path = self.make_zip([("a.txt", "hej"), ("sub/b.txt", "då")])
        out = r.safe_extract(path, self.root / "out", 1000)
        self.assertEqual(out["antal_filer"], 2)
        self.assertEqual((self.root / "out" / "sub" / "b.txt").read_text(encoding="utf-8"), "då")

    def test_rejects_path_traversal_and_writes_nothing(self):
        path = self.make_zip([("ok.txt", "x"), ("../evil.txt", "boom")])
        with self.assertRaises(r.RiksdagError):
            r.safe_extract(path, self.root / "out", 1000)
        self.assertFalse((self.root / "evil.txt").exists())
        self.assertFalse((self.root / "out" / "ok.txt").exists())

    def test_rejects_absolute_and_backslash_traversal(self):
        for name in ("/etc/evil", "..\\evil.txt", "C:/evil"):
            path = self.make_zip([(name, "boom")])
            with self.assertRaises(r.RiksdagError, msg=name):
                r.safe_extract(path, self.root / "out", 1000)

    def test_rejects_expansion_bomb_and_too_many_files(self):
        path = self.make_zip([("big.txt", "a" * 5000)])
        with self.assertRaises(r.RiksdagError):
            r.safe_extract(path, self.root / "out", 1000)
        many = self.make_zip([("%d.txt" % i, "x") for i in range(5)])
        with self.assertRaises(r.RiksdagError):
            r.safe_extract(many, self.root / "out2", 1000, max_files=3)

    def test_rejects_non_zip(self):
        path = self.root / "t.zip"
        path.write_bytes(b"not a zip")
        with self.assertRaises(r.RiksdagError):
            r.safe_extract(path, self.root / "out", 1000)


class Export(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = r.Path(self.tmp.name)

    def test_cell_flattening(self):
        self.assertEqual(r.cell(None), "")
        self.assertEqual(r.cell(True), "true")
        self.assertEqual(r.cell(["a", "b"]), "a | b")
        self.assertEqual(r.cell({"å": [1, {"x": "ö"}]}), '{"å": [1, {"x": "ö"}]}')
        self.assertEqual(r.cell([{"a": 1}]), '[{"a": 1}]')

    def test_csv_has_bom_unicode_nested_values_and_union_of_columns(self):
        columns, payload = r.to_csv([{"titel": "Kärnkraft, del 1", "tags": ["a", "b"], "n": 1}, {"titel": "Å", "extra": {"k": "v"}}])
        self.assertEqual(columns, ["titel", "tags", "n", "extra"])
        self.assertTrue(payload.startswith(b"\xef\xbb\xbf"))
        text = payload.decode("utf-8-sig")
        import csv as csv_module
        rows = list(csv_module.reader(io.StringIO(text)))
        self.assertEqual(rows[0], columns)
        self.assertEqual(rows[1], ["Kärnkraft, del 1", "a | b", "1", ""])
        self.assertEqual(rows[2], ["Å", "", "", '{"k": "v"}'])

    def test_export_csv_summary_and_file(self):
        result = {"traffar": 5, "nasta_sida": 2, "dokument": [{"dok_id": "A", "titel": "ä"}] * 4}
        path = self.root / "ny" / "mapp" / "x.csv"
        summary = r.export_result("sok-dokument", result, str(path))
        self.assertEqual((summary["format"], summary["rader"], summary["traffar"], summary["nasta_sida"]), ("csv", 4, 5, 2))
        self.assertEqual(len(summary["forhandsvisning"]), 3)
        self.assertEqual(summary["sparad"], str(path.resolve()))
        self.assertNotIn("dokument", summary)
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))

    def test_export_json_is_the_full_result(self):
        result = {"traffar": 1, "dokument": [{"dok_id": "Å"}]}
        path = self.root / "x.json"
        r.export_result("sok-dokument", result, str(path))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), result)

    def test_partioversikt_rows_and_votering_requirements(self):
        result = {"partier": {"S": {"traffar": 2, "dokument": [{"dok_id": "1"}]}, "M": {"fel": {"typ": "kalla"}}}}
        rows = r.export_rows("partioversikt", result)
        self.assertEqual(rows[0], {"parti": "S", "dok_id": "1"})
        self.assertEqual(rows[1]["parti"], "M")
        with self.assertRaises(r.RiksdagError):
            r.check_spara("votering", str(self.root / "v.csv"), ledamoter=False)
        with self.assertRaises(r.RiksdagError):
            r.check_spara("utskott", str(self.root / "u.csv"))
        with self.assertRaises(r.RiksdagError):
            r.check_spara("sok-dokument", str(self.root / "x.txt"))

    def test_cli_alla_requires_spara(self):
        code, out = run_cli(["sok-dokument", "--sok", "x", "--alla"])
        self.assertEqual((code, out["fel"]["typ"]), (2, "indata"))


class Alla(unittest.TestCase):
    def test_fetch_all_paginates_and_reports_cut_off(self):
        pages = {1: {"traffar": 5, "nasta_sida": 2, "dokument": [1, 2]}, 2: {"traffar": 5, "nasta_sida": 3, "dokument": [3, 4]},
                 3: {"traffar": 5, "dokument": [5]}}
        calls = []

        def fn(query):
            calls.append((query["sida"], query["antal"]))
            return pages[query["sida"]]

        with mock.patch.object(r.time, "sleep"):
            full = r.fetch_all(fn, {}, "dokument", 100, page_size=2)
            cut = r.fetch_all(fn, {}, "dokument", 3, page_size=2)
        self.assertEqual(full, {"traffar": 5, "hamtade": 5, "avkortad": False, "dokument": [1, 2, 3, 4, 5]})
        self.assertEqual(calls[:3], [(1, 2), (2, 2), (3, 2)])
        self.assertEqual((cut["hamtade"], cut["avkortad"], cut["dokument"]), (3, True, [1, 2, 3]))

    def test_alla_with_stubbed_fetch_json(self):
        def fake(url):
            page = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["p"][0])
            docs = [{"dok_id": "D%d" % i} for i in range((page - 1) * 200, min(page * 200, 450))]
            return {"dokumentlista": {"@traffar": "450", "@sida": str(page), "@sidor": "3", "dokument": docs}}

        with mock.patch.object(r, "fetch_json", side_effect=fake), mock.patch.object(r.time, "sleep"):
            out = r.fetch_all(r.search_dokument, {"sok": "x"}, "dokument", 2000)
        self.assertEqual((out["traffar"], out["hamtade"], out["avkortad"]), (450, 450, False))


class Overviews(unittest.TestCase):
    def test_committee_code_mapping(self):
        self.assertEqual(r.committee("mju")["kod"], "MJU")
        self.assertEqual(r.committee("MjU")["kalender"], "MjU")
        self.assertEqual(r.committee("fiu")["kod"], "FiU")
        self.assertEqual(r.committee("eun")["kalender"], "eun")
        self.assertEqual(r.committee("UFÖU")["kod"], "UFöU")
        with self.assertRaises(r.RiksdagError) as ctx:
            r.committee("XYZ")
        self.assertEqual(ctx.exception.typ, "indata")

    def test_nytt_date_defaults_and_filters(self):
        urls = []

        def fake(url):
            urls.append(url)
            if "kalender" in url:
                return {"kalenderlista": {}}
            return {"dokumentlista": {"@traffar": "2", "@sida": "1", "@sidor": "1", "dokument": [{"dok_id": "A", "doktyp": "ip"}]}}

        with mock.patch.object(r, "today", return_value="2026-12-03"), mock.patch.object(r, "fetch_json", side_effect=fake):
            out = r.nytt({"utskott": "mju", "doktyp": ["ip", "fr"]})
        self.assertEqual((out["sedan"], out["tom"]), ("2026-11-26", "2026-12-03"))
        self.assertEqual(sorted(out["per_doktyp"]), ["fr", "ip"])
        main = [u for u in urls if "sz=50" in u][0]
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(main).query)
        self.assertEqual((query["from"], query["org"], query["sort"], query["sortorder"]), (["2026-11-26"], ["MJU"], ["datum"], ["desc"]))
        self.assertEqual(query["doktyp"], ["ip,fr"])
        self.assertTrue(any("org=MjU" in u for u in urls if "kalender" in u))

    def test_nytt_explicit_since_default_types_and_kammaren(self):
        urls = []

        def fake(url):
            urls.append(url)
            return {"kalenderlista": {}} if "kalender" in url else {"dokumentlista": {"@traffar": "0"}}

        with mock.patch.object(r, "today", return_value="2026-12-03"), mock.patch.object(r, "fetch_json", side_effect=fake):
            out = r.nytt({"sedan": "2026-12-01", "dagar": None})
        self.assertEqual(out["sedan"], "2026-12-01")
        self.assertEqual(list(out["per_doktyp"]), r.NYTT_DOKTYP)
        self.assertTrue(any("org=kamm" in u for u in urls if "kalender" in u))
        self.assertEqual(out["dokument"], [])

    def test_utskott_part_failure_does_not_fail_the_overview(self):
        def fake(url):
            if "personlista" in url:
                raise r.RiksdagError("kalla", "trasig", "försök igen", url)
            if "kalender" in url:
                return {"kalenderlista": {}}
            return {"dokumentlista": {"@traffar": "0"}}

        with mock.patch.object(r, "fetch_json", side_effect=fake):
            out = r.utskott("MJU", "2025/2026", 5)
        self.assertEqual(out["ledamoter"]["typ"], "kalla")
        self.assertEqual(out["rm"], "2025/26")
        self.assertEqual(out["betankanden"], {"traffar": 0, "dokument": []})

    def test_committee_members_pick_active_role(self):
        person = {"tilltalsnamn": "A", "efternamn": "B", "parti": "S", "personuppdrag": {"uppdrag": [
            {"organ_kod": "MJU", "roll_kod": "Ledamot", "from": "2020-01-01", "tom": "2021-01-01"},
            {"organ_kod": "MJU", "roll_kod": "Ordförande", "from": "2026-10-01", "tom": "2030-01-01 10:00:00"},
            {"organ_kod": "FiU", "roll_kod": "Ledamot", "from": "2026-10-01"}]}}
        gone = {"tilltalsnamn": "C", "efternamn": "D", "personuppdrag": {"uppdrag": {"organ_kod": "MJU", "roll_kod": "Ledamot", "from": "2010-01-01", "tom": "2014-01-01"}}}
        with mock.patch.object(r, "today", return_value="2026-12-03"), \
                mock.patch.object(r, "fetch_json", return_value={"personlista": {"person": [person, gone]}}):
            members = r.committee_members("MJU")
        self.assertEqual([(m["namn"], m["roll"]) for m in members], [("A B", "Ordförande")])

    def test_referens_lists_download_and_monitoring_commands(self):
        keys = " ".join(r.referens()["kommandon"])
        for word in ("hamta", "dataset", "--spara", "--alla", "utskott", "nytt"):
            self.assertIn(word, keys)


class ReviewFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = r.Path(self.tmp.name)
        sleep = mock.patch.object(r.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def test_1_truncated_download_is_retried_then_kalla_and_never_saved(self):
        class Short(FakeResponse):
            def __init__(self):
                super().__init__(b"abc")
                self.headers = {"Content-Length": "10"}

        with mock.patch.object(r.urllib.request, "urlopen", side_effect=lambda *a, **k: Short()) as opener:
            with self.assertRaises(r.RiksdagError) as ctx:
                r.download_file(r.BASE + "/fil/X", self.dir, "a.bin", 1000)
        self.assertEqual(ctx.exception.typ, "kalla")
        self.assertEqual(opener.call_count, r.RETRIES + 1)
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_1_truncated_then_complete_succeeds(self):
        class Short(FakeResponse):
            def __init__(self):
                super().__init__(b"ab")
                self.headers = {"Content-Length": "3"}

        with mock.patch.object(r.urllib.request, "urlopen", side_effect=[Short(), FakeResponse(b"abc")]):
            out = r.download_file(r.BASE + "/fil/X", self.dir, "a.bin", 1000)
        self.assertEqual((out["status"], out["byte"]), ("sparad", 3))

    def test_2_local_os_error_is_indata_without_retry_or_network_hint(self):
        with mock.patch.object(r.urllib.request, "urlopen", side_effect=lambda *a, **k: FakeResponse(b"abc")) as opener, \
                mock.patch.object(r.os, "replace", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(r.RiksdagError) as ctx:
                r.download_file(r.BASE + "/fil/X", self.dir, "a.bin", 1000)
        self.assertEqual(ctx.exception.typ, "indata")
        self.assertEqual(opener.call_count, 1)
        self.assertIn("a.bin", ctx.exception.meddelande)
        self.assertNotIn("data.riksdagen.se", ctx.exception.atgard)
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_2_dataset_filename_is_capped_and_bad_names_rejected(self):
        long_url = r.BASE + "/dataset/x/" + "a" * 300 + ".zip"
        with mock.patch.object(r.urllib.request, "urlopen", return_value=FakeResponse(b"PK")):
            out = r.hamta_dataset(long_url, self.tmp.name, 10, False, None)
        self.assertLessEqual(len(out["fil"]["fil"]), 100)
        for bad in (r.BASE + "/dataset/..", r.BASE + "/dataset/.", r.BASE + "/dataset/"):
            with self.assertRaises(r.RiksdagError) as ctx:
                r.hamta_dataset(bad, self.tmp.name, 10, False, None)
            self.assertEqual(ctx.exception.typ, "indata")

    def test_3_surrogate_entities_stay_undecoded_and_output_survives(self):
        self.assertEqual(r.decode_entities("a&#xD800;b&#55357;c&#65;"), "a&#xD800;b&#55357;cA")
        r.export_result("sok-dokument", {"dokument": [{"titel": "x\ud800y"}]}, str(self.dir / "s.csv"))
        r.export_result("sok-dokument", {"dokument": [{"titel": "x\ud800y"}]}, str(self.dir / "s.json"))
        self.assertIn("x?y", (self.dir / "s.json").read_text(encoding="utf-8"))
        status = {"dokumentstatus": {"dokument": {"dok_id": "D", "titel": "t", "html": "<p>a\ud800b</p>"}}}
        with mock.patch.object(r, "fetch_json", return_value=status):
            out = r.hamta("D", str(self.dir / "h"), ["text", "json"], 10)
        self.assertEqual(len(out["filer"]), 2)
        buffer = io.StringIO()
        raw = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", errors="replace")
        with contextlib.redirect_stdout(raw):
            r.emit({"x": "\ud800"})
            raw.flush()
        del buffer

    def test_4_oversized_body_is_kalla_with_url(self):
        with mock.patch.object(r, "MAX_BODY", 10), mock.patch.object(r.urllib.request, "urlopen", return_value=FakeResponse(b"x" * 50)):
            with self.assertRaises(r.RiksdagError) as ctx:
                r.http_get(r.BASE + "/dokumentstatus/X.json")
        self.assertEqual(ctx.exception.typ, "kalla")
        self.assertEqual(ctx.exception.url, r.BASE + "/dokumentstatus/X.json")

    def test_5_bom_is_stripped_before_json(self):
        with mock.patch.object(r.urllib.request, "urlopen", return_value=FakeResponse(b"\xef\xbb\xbf" + '{"a": "å"}'.encode("utf-8"))):
            self.assertEqual(r.fetch_json(r.BASE + "/x"), {"a": "å"})

    def test_9_csv_formula_injection_is_neutralised_in_csv_only(self):
        rows = [{"titel": "=HYPERLINK(\"x\")", "b": "+1", "c": "-2", "d": "@SUM", "e": "\tx", "f": "\rx", "g": -5, "h": "normal",
                 "i": ["=a", "b"]}]
        _, payload = r.to_csv(rows)
        import csv as csv_module
        out = list(csv_module.reader(io.StringIO(payload.decode("utf-8-sig"))))[1]
        self.assertEqual(out, ["'=HYPERLINK(\"x\")", "'+1", "'-2", "'@SUM", "'\tx", "'\rx", "-5", "normal", "'=a | b"])
        r.export_result("sok-dokument", {"dokument": [{"titel": "=1+1"}]}, str(self.dir / "f.json"))
        self.assertEqual(json.loads((self.dir / "f.json").read_text(encoding="utf-8"))["dokument"][0]["titel"], "=1+1")

    def test_6_partioversikt_spara_prints_short_summary(self):
        result = {"sok": "x", "doktyp": ["mot"], "partier": {
            "S": {"traffar": 7, "dokument": [{"dok_id": "1", "titel": "a"}, {"dok_id": "2", "titel": "b"}]},
            "M": {"fel": {"typ": "kalla", "meddelande": "trasig"}}}}
        summary = r.export_result("partioversikt", result, str(self.dir / "p.csv"))
        self.assertEqual(summary["partier"], {"S": {"traffar": 7, "sparade_rader": 2}, "M": {"fel": "kalla"}})
        self.assertEqual(summary["rader"], 3)
        self.assertNotIn("dokument", json.dumps(summary["partier"]))
        header = (self.dir / "p.csv").read_text(encoding="utf-8-sig").splitlines()[0]
        self.assertTrue(header.startswith("parti,"))

    def test_7_text_files_compare_content_not_size(self):
        status = {"dokumentstatus": {"dokument": {"dok_id": "D", "rm": "2026", "beteckning": "1", "titel": "T", "html": "<p>aaa</p>"}}}
        with mock.patch.object(r, "fetch_json", return_value=status):
            first = r.hamta("D", str(self.dir), ["text"], 10)
            again = r.hamta("D", str(self.dir), ["text"], 10)
            (self.dir / first["filer"][0]["fil"]).write_text("bbb", encoding="utf-8")  # same size, other content
            third = r.hamta("D", str(self.dir), ["text"], 10)
        self.assertNotIn("fanns_redan", first["filer"][0])
        self.assertTrue(again["filer"][0]["fanns_redan"])
        self.assertNotIn("fanns_redan", third["filer"][0])
        self.assertEqual((self.dir / third["filer"][0]["fil"]).read_text(encoding="utf-8"), "aaa")

    def test_8_scheme_relative_urls_are_normalised_others_rejected(self):
        self.assertEqual(r.check_download_url("//data.riksdagen.se/fil/X"), r.BASE + "/fil/X")
        for bad in ("//evil.example/fil/X", "///data.riksdagen.se/x", "/fil/X"):
            with self.assertRaises(r.RiksdagError):
                r.check_download_url(bad)
        with mock.patch.object(r.urllib.request, "urlopen", return_value=FakeResponse(b"abc")):
            out = r.download_file("//data.riksdagen.se/fil/X", self.dir, "a.bin", 1000)
        self.assertEqual(out["kalla"], r.BASE + "/fil/X")


class CoverageAudit(unittest.TestCase):
    STATUS = {"dokumentstatus": {
        "dokument": {"dok_id": "HC01FiU1", "titel": "Budget", "doktyp": "bet", "rm": "2024/25", "beteckning": "FiU1",
                     "publicerad": "2024-05-06 09:32:43", "systemdatum": "2025-02-21 15:57:35", "dokumentnamn": "Betänkande"},
        "dokmotforslag": {"motforslag": [
            {"nummer": "1", "partier": '"S"', "typ": "reservation", "utskottsforslag_punkt": "1"},
            {"nummer": "2", "partier": '"V","MP"', "typ": "reservation", "utskottsforslag_punkt": "1"},
            {"nummer": "3", "partier": ["\"C\""], "typ": "reservation", "utskottsforslag_punkt": "1"},
            {"nummer": "4", "partier": '"S"', "typ": "reservation", "utskottsforslag_punkt": "2"}]},
        "dokutskottsforslag": {"utskottsforslag": [
            {"punkt": "1", "rubrik": "R", "forslag": "x", "beslutstyp": "röstning", "motforslag_partier": '"S"', "vinnare": "utskottet",
             "voteringskrav": "Enkel majoritet", "motforslag_nummer": "1", "votering_id": "abc",
             "votering_sammanfattning_html": {"table": {
                 "caption": {"b": "Omröstning i sakfrågan", "br": None, "#text": "Utskottets förslag mot reservation 1 (S)"},
                 "thead": {"tr": {"th": ["Parti", "Ja", "Nej", "Avstående", "Frånvarande"]}},
                 "tbody": {"tr": [{"th": "S", "td": ["0", "92", "0", "14"]}, {"th": "M", "td": ["59", "0", "0", "9"]}]},
                 "tfooter": {"tr": {"th": "Totalt", "td": ["59", "92", "0", "23"]}}}}},
            {"punkt": "3", "rubrik": "T", "motforslag_partier": '"KD"'}]},
        "dokuppgift": {"uppgift": [
            {"kod": "beslutssammanfattningusk", "namn": "Utskottets förslag till beslut", "text": "A" * 1500},
            {"kod": "utsknotis", "namn": "Utskottets förslag till beslut", "text": "B"}]},
        "dokintressent": {"intressent": [
            {"intressent_id": "1", "namn": "Eva", "partibet": "S", "roll": "undertecknare"},
            {"intressent_id": "2", "namn": "Minister", "partibet": "M", "roll": "besvaradav"},
            {"intressent_id": "2", "namn": "Minister", "partibet": "M", "roll": "stalldtill"}]},
        "dokaktivitet": {"aktivitet": {"kod": "SISVA", "namn": "Sista svarsdatum", "datum": "2026-08-11 00:00:00", "status": "inträffat",
                                       "process": "behandling"}},
        "dokreferens": {"referens": [{"referenstyp": "protokolldebatt", "ref_dok_id": "X%d" % i, "ref_dok_rm": "2024/25",
                                      "ref_dok_bet": str(i)} for i in range(120)]},
    }}
    DEBATE_ROW = {"dokumentlista": {"dokument": {
        "dok_id": "HC01FiU1", "debattdag": "2024-11-27", "beslutsdag": "2024-11-27", "debattsekunder": "19943",
        "audio": "https://mhdownload.riksdagen.se/a.mp3",
        "debatt": {"anforande": [{"anf_nummer": "1", "talare": "Edward Riedl (M)", "parti": "M", "anf_klockslag": "09:06:43",
                                  "anf_sekunder": "696", "video_url": "VID-1#33"}]}}}}

    def fake(self, url):
        return self.DEBATE_ROW if "dokumentlista" in url else self.STATUS

    def dokument(self, **kw):
        with mock.patch.object(r, "fetch_json", side_effect=self.fake):
            return r.get_dokument("HC01FiU1", False, **kw)

    def test_1_reservations_union_per_punkt_and_quoted_party_formats(self):
        d = self.dokument()
        self.assertEqual([x["partier"] for x in d["reservationer"]], [["S"], ["V", "MP"], ["C"], ["S"]])
        self.assertEqual(d["reservationer"][1]["punkt"], "1")
        points = {u["punkt"]: u for u in d["utskottsforslag"]}
        self.assertEqual(points["1"]["reservation_partier"], "S, C, V, MP")
        self.assertEqual(points["3"]["reservation_partier"], "KD")  # fallback to motforslag_partier

    def test_1_proposal_fields_and_rostning_table(self):
        u = self.dokument()["utskottsforslag"][0]
        self.assertEqual((u["vinnare"], u["voteringskrav"], u["motforslag_nummer"]), ("utskottet", "Enkel majoritet", "1"))
        self.assertEqual(u["rostning"][0], {"parti": "S", "ja": 0, "nej": 92, "avstar": 0, "franvarande": 14})
        self.assertEqual(u["rostning_totalt"], {"ja": 59, "nej": 92, "avstar": 0, "franvarande": 23})
        self.assertEqual(u["rostning_avser"], "Omröstning i sakfrågan – Utskottets förslag mot reservation 1 (S)")
        self.assertNotIn("votering_sammanfattning_html", u)

    def test_1_rostning_from_html_string(self):
        html = ("<table><caption>Omröstning</caption><tr><th>Parti</th><th>Ja</th></tr>"
                "<tr><th>S</th><td>1</td><td>2</td><td>3</td><td>4</td></tr><tr><th>Totalt</th><td>1</td><td>2</td><td>3</td><td>4</td></tr></table>")
        out = r.parse_rostning(html)
        self.assertEqual(out["rostning"], [{"parti": "S", "ja": 1, "nej": 2, "avstar": 3, "franvarande": 4}])
        self.assertEqual(out["rostning_totalt"]["franvarande"], 4)
        self.assertEqual(r.parse_rostning(None)["rostning"], [])

    def test_1_uppgifter_collision_keeps_both_and_longer_limit(self):
        d = self.dokument()
        self.assertEqual(len(d["uppgifter"]["Utskottets förslag till beslut"]), 1500)
        self.assertEqual(d["uppgifter"]["Utskottets förslag till beslut (utsknotis)"], "B")

    def test_1_intressenter_roles_and_signatories_only(self):
        d = self.dokument()
        self.assertEqual([p["roll"] for p in d["intressenter"]], ["undertecknare", "besvaradav", "stalldtill"])
        self.assertEqual([p["namn"] for p in d["undertecknare"]], ["Eva"])

    def test_1_activities_references_and_metadata(self):
        d = self.dokument()
        self.assertEqual((d["aktiviteter"][0]["kod"], d["aktiviteter"][0]["process"]), ("SISVA", "behandling"))
        self.assertEqual(len(d["relaterade_dokument"]), 100)
        self.assertEqual((d["relaterade_dokument"][0]["typ"], d["relaterade_dokument"][0]["rm"], d["relaterade_dokument"][0]["beteckning"]),
                         ("protokolldebatt", "2024/25", "0"))
        self.assertEqual((d["publicerad"], d["dokumentnamn"]), ("2024-05-06 09:32:43", "Betänkande"))

    def test_1_debatt_block_mapping_and_opt_out(self):
        d = self.dokument()
        self.assertEqual(d["debatt"]["debattsekunder"], 19943)
        self.assertEqual(d["debatt"]["anforanden"][0], {"nummer": "1", "talare": "Edward Riedl (M)", "parti": "M", "klockslag": "09:06:43", "sekunder": 696})
        self.assertEqual((d["debatt"]["video_id"], d["debatt"]["ljud"]), ("VID-1", "https://mhdownload.riksdagen.se/a.mp3"))
        with mock.patch.object(r, "fetch_json", side_effect=self.fake) as fetch:
            self.assertNotIn("debatt", r.get_dokument("HC01FiU1", False, med_debatt=False))
        self.assertEqual(fetch.call_count, 1)
        with mock.patch.object(r, "fetch_json", return_value=self.STATUS):  # nothing usable comes back: skipped silently
            self.assertNotIn("debatt", r.get_dokument("HC01FiU1", False))

    def test_9_media_links_only_on_https_riksdagen_hosts(self):
        self.assertEqual(r.link_ok("https://x.riksdagen.se/a.mp3"), "https://x.riksdagen.se/a.mp3")
        self.assertEqual(r.link_ok("//x.riksdagen.se/a"), "https://x.riksdagen.se/a")
        for bad in ("http://x.riksdagen.se/a", "https://riksdagen.se.evil.test/a", "https://evilriksdagen.se/a", "", None):
            self.assertIsNone(r.link_ok(bad))

    def test_2_calendar_year_rm_validation_and_hint(self):
        self.assertEqual(r.v_rm_multi("2024/25, 2026,2025-2026"), "2024/25,2026,2025/26")
        with self.assertRaises(argparse.ArgumentTypeError):
            r.v_rm_multi("25/26")
        self.assertEqual(r.v_partier("s, m"), "S,M")
        self.assertIn("kalenderår", r.year_hint({"rm": "2025/26", "doktyp": ["sou"]}))
        self.assertIn("riksmöte", r.year_hint({"rm": "2026", "doktyp": ["bet"]}))
        self.assertIsNone(r.year_hint({"rm": "2026", "doktyp": ["sou"]}))
        with mock.patch.object(r, "fetch_json", return_value={"dokumentlista": {"@traffar": "0"}}):
            self.assertIn("2026", r.search_dokument({"doktyp": ["sou"], "rm": "2025/26"})["notering"])

    def test_2_new_parameters_sort_codes_and_row_fields(self):
        row = {"dok_id": "A", "doktyp": "bet", "debattdag": "2025-09-17 00:00:00", "beslutsdag": "2025-09-17", "reservationer": "8", "beslutad": "1",
               "audio": "https://mhdownload.riksdagen.se/x.mp3",
               "debatt": {"anforande": [{"talare": "A (S)"}, {"talare": "B (M)"}]}, "debattsekunder": "520"}
        page = {"dokumentlista": {"@traffar": "1", "@sida": "1", "@sidor": "1", "dokument": row}}
        with mock.patch.object(r, "fetch_json", return_value=page) as fetch:
            out = r.search_dokument({"talare": "Kristersson", "exakt": True, "webbtv": True, "uppdaterad_sedan": "2026-11-30", "facetter": True,
                                     "sortering": "beteckning", "rm": "2024/25,2025/26", "parti": "S,M", "antal": 200})
        q = dict(urllib.parse.parse_qsl(fetch.call_args[0][0].split("?", 1)[1]))
        self.assertEqual((q["talare"], q["exakt"], q["avd"], q["ts"], q["facets"], q["sort"], q["rm"], q["parti"], q["sz"]),
                         ("Kristersson", "1", "webbtv", "2026-11-30", "1", "bet", "2024/25,2025/26", "S,M", "200"))
        doc = out["dokument"][0]
        self.assertEqual((doc["debattdag"], doc["reservationer"], doc["beslutad"]), ("2025-09-17", 8, True))
        self.assertEqual(doc["debatt"], {"debattsekunder": 520, "antal_anforanden": 2, "talare": ["A (S)", "B (M)"],
                                         "ljud": "https://mhdownload.riksdagen.se/x.mp3"})

    def test_2_facets_mapping(self):
        page = {"dokumentlista": {"@traffar": "9", "facettlista": {"facett": [
            {"namn": "avd", "uppgift": "Webb-tv", "uppgift_kod": "webbtv", "antal": "127"},
            {"namn": "typ", "uppgift": "Bet", "uppgift_kod": "bet", "antal": "57"}]}}}
        with mock.patch.object(r, "fetch_json", return_value=page):
            out = r.search_dokument({"sok": "x", "facetter": True})
        self.assertEqual(out["facetter"], {"avd": [{"kod": "webbtv", "namn": "Webb-tv", "antal": 127}], "typ": [{"kod": "bet", "namn": "Bet", "antal": 57}]})

    def test_3_reference_tables_and_live(self):
        for code in ("kam-vo", "votering", "f-lista", "t-lista", "uprotokoll", "frsrdg", "sam-ou", "kal-vi", "komm", "vpnbeslut"):
            self.assertIn(code, r.DOKUMENTTYPER)
        self.assertIn("LU", r.HISTORISKA_ORGAN)
        self.assertIn("CKrU", r.KALENDER_ORGAN)
        self.assertEqual(r.KALENDER_AKTIVITETER["at"], "Avtackning")
        pages = {"doktyp": {"typer": {"typ": [{"typ": "bet", "doktyp": "bet", "namn": "Betänkande", "pluralnamn": "Betänkanden", "grupp": "dokument"}]}},
                 "organ": {"organ": {"organ": {"kod": "FiU", "namn": "Finansutskottet", "typ": "utskott"}}},
                 "roll": {"roller": {"roll": [{"kod": "O", "namn": "Ordförande"}]}},
                 "riksmote": {"riksmoten": {"riksmote": [{"riksmote": "2025/26"}]}}}
        urls = []

        def fake(url):
            urls.append(url)
            return pages[urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["typ"][0]]

        with mock.patch.object(r, "fetch_json", side_effect=fake):
            out = r.referens(live=True)
        self.assertTrue(all("/sv/koder/?typ=" in u for u in urls))
        self.assertEqual((out["doktyper"][0]["namn"], out["organ"][0]["kod"], out["roller"][0]["namn"], out["riksmoten"]), ("Betänkande", "FiU", "Ordförande", ["2025/26"]))

    def test_4_kalender_d_param_xrddata_uid_full_and_category_filter(self):
        ev = lambda start, cats, data="": {"DTSTART": start, "DTEND": start, "SUMMARY": "S", "CATEGORIES": cats, "UID": "U" + start,
                                          "XRDDATA": data, "DESCRIPTION": ["x" * 600]}
        page = {"kalenderlista": {"kalender": [ev("20261210T090000", "kammaren,votering,Debatt och beslut,kamm", "dok_id{A,B};X-RD-TLISTA:"),
                                               ev("20261211T090000", "kammaren,arbetsplenum,Debatt och beslut,kamm")]}}
        with mock.patch.object(r, "fetch_json", return_value=page) as fetch:
            out = r.get_kalender({"from": "2026-12-01", "organ": ["kamm"], "aktivitet": ["vo"], "full": True})
            brief = r.get_kalender({"from": "2026-12-01"})
            odd = r.get_kalender({"from": "2026-12-01", "organ": ["kamm"], "aktivitet": ["qq"]})
        self.assertIn("d=2026-12-01", fetch.call_args_list[0][0][0])
        self.assertEqual(out["traffar"], 1)
        self.assertEqual((out["handelser"][0]["dok_id"], out["handelser"][0]["uid"]), (["A", "B"], "U20261210T090000"))
        self.assertEqual(len(out["handelser"][0]["beskrivning"]), 600)
        self.assertLessEqual(len(brief["handelser"][0]["beskrivning"]), 401)
        self.assertEqual(odd["traffar"], 2)
        self.assertIn("ignoreras", odd["notering"])

    DAGORDNING = """<?xml version="1.0" encoding="utf-8" ?>
<aktivitetlista datum="2026-12-03 00:00:00"><aktivitet><datum>2026-11-25</datum><aktivitetgrupp><tidpunkt noggrannhet="Exakt">09:00</tidpunkt>
<rubrik>Arbetsplenum</rubrik><dokumentlista><dokument><dok_id>HE01SoU3</dok_id><vot_dok_id>HEC3SoU3</vot_dok_id><typ>bet</typ><rm>2026/27</rm>
<beteckning>SoU3</beteckning><organ>SoU</organ><organnamn>Socialutskottet</organnamn><titel>En förändrad abortlag</titel>
<sammantradesrubrik>Förslag som debatteras</sammantradesrubrik><antalreservationer>4</antalreservationer>
<behandladedokument><dokument><dok_id>HD03271</dok_id><typ>prop</typ><rm>2025/26</rm><beteckning>271</beteckning><titel>P</titel></dokument></behandladedokument>
<antalmotioner>4</antalmotioner><uppskattadtalartid>02:00</uppskattadtalartid></dokument></dokumentlista>
<uppskattadtalartidtotalt>06:20</uppskattadtalartidtotalt></aktivitetgrupp></aktivitet></aktivitetlista>"""

    def test_5_dagordning_parsing_and_empty_day(self):
        groups = r.parse_dagordning(self.DAGORDNING)
        self.assertEqual((groups[0]["tid"], groups[0]["rubrik"], groups[0]["uppskattad_talartid_totalt"]), ("09:00", "Arbetsplenum", "06:20"))
        item = groups[0]["punkter"][0]
        self.assertEqual((item["dok_id"], item["vot_dok_id"], item["antal_reservationer"], item["antal_motioner"], item["uppskattad_talartid"]),
                         ("HE01SoU3", "HEC3SoU3", 4, 4, "02:00"))
        self.assertEqual(item["behandlade_dokument"][0]["dok_id"], "HD03271")
        with mock.patch.object(r, "http_get", return_value=self.DAGORDNING) as get:
            out = r.dagordning("2026-11-25", "arbetsplenum")
        self.assertEqual(get.call_args[0][0], r.BASE + "/aktivitetlista/arbetsplenum/2026-11-25")
        self.assertEqual(out["antal_punkter"], 1)
        rows = r.export_rows("dagordning", out)
        self.assertEqual((rows[0]["dok_id"], rows[0]["tid"]), ("HE01SoU3", "09:00"))
        with mock.patch.object(r, "http_get", return_value='<aktivitetlista datum="x"></aktivitetlista>'):
            self.assertIn("notering", r.dagordning("2026-11-26", "votering"))
        with self.assertRaises(r.RiksdagError):
            r.parse_dagordning("<html")

    def test_6_blockrostning_mapping_and_group_parsing(self):
        self.assertEqual(r.parse_grupper("s,v,mp; M,KD,L,SD"), [["S", "V", "MP"], ["M", "KD", "L", "SD"]])
        for bad in ("", "S,XX", ";".join(["S"] * 9)):
            with self.assertRaises(r.RiksdagError):
                r.parse_grupper(bad)
        page = {"voteringlista": {"votering": {
            "votering_id": "V1", "forslagspunkt": "2024/25:FiU1p1", "avser": "sakfrågan", "Ja": "153", "Nej": "93", "Frånvarande": "47", "Avstår": "56",
            "Grupp1-Ja": "0", "Grupp1-Nej": "92", "Grupp1-Frånvarande": "21", "Grupp1-Avstår": "35",
            "Grupp2-Ja": "152", "Grupp2-Nej": "0", "Grupp2-Frånvarande": "23", "Grupp2-Avstår": ""}}}
        with mock.patch.object(r, "fetch_json", return_value=page) as fetch:
            out = r.blockrostning("2024/25", "FiU1", [["S", "V", "MP"], ["M", "KD", "L", "SD"]], "1")
        q = dict(urllib.parse.parse_qsl(fetch.call_args[0][0].split("?", 1)[1]))
        self.assertEqual((q["grupp1"], q["grupp2"], q["bet"], q["punkt"], q["rm"]), ("S,V,MP", "M,KD,L,SD", "FiU1", "1", "2024/25"))
        vote = out["voteringar"][0]
        self.assertEqual(vote["totalt"], {"ja": 153, "nej": 93, "avstar": 56, "franvarande": 47})
        self.assertEqual(vote["grupper"][0], {"grupp": "S, V, MP", "ja": 0, "nej": 92, "avstar": 35, "franvarande": 21})
        self.assertEqual(vote["grupper"][1]["avstar"], 0)
        self.assertEqual(r.export_rows("blockrostning", out)[0]["S+V+MP_nej"], 92)

    def test_6_iid_grouping_and_votering_type(self):
        rows = {"voteringlista": {"votering": [{"intressent_id": "7", "Ja": "", "Nej": "1", "Frånvarande": "", "Avstår": ""}]}}
        with mock.patch.object(r, "fetch_json", return_value=rows):
            out = r.search_voteringar({"rm": "2024/25,2025/26", "gruppering": "iid"})
        self.assertEqual(out["grupper"], [{"intressent_id": "7", "ja": 0, "nej": 1, "avstar": 0, "franvarande": 0}])
        data = {"votering": {"dokvotering": {"votering": [{"votering_id": "V", "rost": "Ja", "parti": "S", "votering": "huvud", "punkttyp": "x"}]}}}
        with mock.patch.object(r, "fetch_json", return_value=data):
            vote = r.get_votering("V" * 36)
        self.assertEqual((vote["typ"], vote["punkttyp"]), ("huvud", "x"))

    def test_7_speech_and_member_filters_sorting_statistics(self):
        with mock.patch.object(r, "fetch_json", return_value={"anforandelista": {}}) as fetch:
            r.search_anforanden({"efter": "2026-08-12", "bara_repliker": True})
        q = dict(urllib.parse.parse_qsl(fetch.call_args[0][0].split("?", 1)[1]))
        self.assertEqual((q["d"], q["replik"]), ("2026-08-12", "Y"))
        person = lambda n, y, kon, parti: {"intressent_id": n, "tilltalsnamn": n, "efternamn": "X", "sorteringsnamn": "X," + n, "fodd_ar": y,
                                           "kon": kon, "parti": parti, "valkrets": "V"}
        people = {"personlista": {"person": [person("A", "1990", "man", "M"), person("B", "1967", "kvinna", "S"), person("C", "1970", "man", "M")]}}
        with mock.patch.object(r, "fetch_json", return_value=people) as fetch:
            by_year = r.search_ledamoter({"sortera": "fodelsear", "fodelsear": 1967, "kon": "kvinna"})
            by_party = r.search_ledamoter({"sortera": "parti"})
            stats = r.search_ledamoter({"statistik": "parti"})
            years = r.search_ledamoter({"statistik": "fodelsear"})
        first = dict(urllib.parse.parse_qsl(fetch.call_args_list[0][0][0].split("?", 1)[1]))
        self.assertEqual((first["f_ar"], first["kn"]), ("1967", "kvinna"))
        self.assertEqual([p["namn"] for p in by_year["ledamoter"]], ["B X", "C X", "A X"])
        self.assertEqual([p["parti"] for p in by_party["ledamoter"]], ["M", "M", "S"])
        self.assertEqual(stats["statistik"]["grupper"], [{"namn": "M", "antal": 2}, {"namn": "S", "antal": 1}])
        self.assertNotIn("ledamoter", stats)
        self.assertEqual([g["namn"] for g in years["statistik"]["grupper"]], ["1967", "1970", "1990"])

    def test_8_contact_details_candidate_flag_and_order_number(self):
        person = {"personuppgift": {"uppgift": [
            {"kod": "Utbildning", "typ": "biografi", "uppgift": ["Civilekonom."]},
            {"kod": "Officiell e-postadress", "typ": "eadress", "uppgift": ["magdalena.andersson[på]riksdagen.se"]},
            {"kod": "Telefon", "typ": "telefon", "uppgift": ["08-1"]},
            {"kod": "Titlar", "typ": "titel", "uppgift": ["Partiledare", "Ledamot"]},
            {"kod": "KandiderarINastaVal", "typ": "val", "uppgift": ["true"]},
            {"kod": "HarBild", "typ": "bilder", "uppgift": ["true"]}]}}
        details = r.person_details(person)
        self.assertEqual(details["biografi"], {"Utbildning": "Civilekonom."})
        self.assertEqual(details["kontakt"], {"e_post": "magdalena.andersson@riksdagen.se", "telefon": "08-1", "titlar": ["Partiledare", "Ledamot"]})
        self.assertTrue(details["kandiderar_i_nasta_val"])
        full = {"personlista": {"person": dict(person, intressent_id="1", tilltalsnamn="A", efternamn="B", personuppdrag={"uppdrag": {
            "organ_kod": "KD", "roll_kod": "Ledamot", "ordningsnummer": "7", "from": "2026-10-13", "tom": "2099-01-01"}})}}
        with mock.patch.object(r, "fetch_json", return_value=full):
            out = r.get_ledamot("12345")
        self.assertEqual(out["uppdrag"][0]["ordningsnummer"], "7")
        self.assertEqual(out["kontakt"]["e_post"], "magdalena.andersson@riksdagen.se")
        self.assertIs(out["kandiderar_i_nasta_val"], True)

    def test_nytt_uppdaterad_sedan_uses_ts_and_system_date_sort(self):
        urls = []

        def fake(url):
            urls.append(url)
            return {"kalenderlista": {}} if "kalender" in url else {"dokumentlista": {"@traffar": "3"}}

        with mock.patch.object(r, "today", return_value="2026-12-03"), mock.patch.object(r, "fetch_json", side_effect=fake):
            out = r.nytt({"uppdaterad_sedan": "2026-12-02", "doktyp": ["mot"]})
        main = [u for u in urls if "sz=50" in u][0]
        q = dict(urllib.parse.parse_qsl(main.split("?", 1)[1]))
        self.assertEqual((q["ts"], q["sort"]), ("2026-12-02", "systemdatum"))
        self.assertNotIn("from", q)
        self.assertEqual((out["sedan"], out["avser"][:10]), ("2026-12-02", "systemdatu"))


if __name__ == "__main__":
    unittest.main()
