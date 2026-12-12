#!/usr/bin/env python3
"""Test offline del convertitore M3U e del validatore (nessuna rete)."""

import unittest

from update_m3u import convert_playlist_text
from validate_m3u import coverage_report, format_coverage, validate_lines

SOURCE = "﻿" + "\r\n".join([
    '#EXTM3U url-tvg="https://example.com/epg.xml"',
    # durata standard -1 (non LCN): deve essere accettata comunque
    '#EXTINF:-1 tvg-id="rai-1" tvg-name="Rai 1" tvg-shift="" group-title="rai", Rai 1',
    "#EXTVLCOPT:http-user-agent=TestAgent/1.0",
    "https://example.com/rai1/stream.m3u8",
    # virgola dentro un attributo quotato: nome e gruppo non si devono rompere
    '#EXTINF:5 tvg-id="canale-5" tvg-name="Canale 5" group-title="News, Sport", Canale 5',
    "https://example.com/c5/stream.m3u8",
    # nome visualizzato vuoto + gruppo mancante + attributo vuoto generico
    '#EXTINF:7 tvg-id="la7" tvg-name="La7" tvg-logo="" , ',
    "https://example.com/la7/stream.m3u8",
    # stesso tvg-id, URL diversa: entrambi i canali devono sopravvivere
    '#EXTINF:8 tvg-id="dup" group-title="rai", Dup Uno',
    "https://example.com/dup1/stream.m3u8",
    '#EXTINF:9 tvg-id="dup" group-title="rai", Dup Due',
    "https://example.com/dup2/stream.m3u8",
    # duplicato esatto (stesso tvg-id "dup" e stesso URL di Dup Due): scartato
    '#EXTINF:9 tvg-id="dup" group-title="rai", Dup Due Clone',
    "https://example.com/dup2/stream.m3u8",
    # EXTINF senza URL: scartato con motivo
    '#EXTINF:99 tvg-id="senza-url" group-title="rai", Senza URL',
    # URL con spazio: corretto, non scartato
    '#EXTINF:10 tvg-id="spazio" group-title="rai", Con Spazio',
    "https://example.com/con spazio/stream.m3u8",
    # URL orfana: scartata
    "https://example.com/orfana/stream.m3u8",
    "",
])


class ConvertTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.list_lines, cls.simple_lines, cls.stats = convert_playlist_text(SOURCE)
        cls.text = "\n".join(cls.list_lines)

    def test_counts_and_reasons(self):
        # Input validi con URL: rai1, c5, la7(via tvg-name), dup1, dup2, spazio = 6
        # (il duplicato esatto ha URL valida in input ma viene scartato dopo)
        self.assertEqual(self.stats["canali_scritti"], 6)
        self.assertEqual(self.stats.get("extinf_senza_url"), 1)
        self.assertEqual(self.stats.get("url_orfana"), 1)
        self.assertEqual(self.stats.get("duplicato_esatto"), 1)
        self.assertEqual(self.stats.get("tvg_id_univocato"), 1)

    def test_header_is_first_line(self):
        self.assertTrue(self.list_lines[0].startswith("#EXTM3U"))
        self.assertIn('url-tvg="https://example.com/epg.xml"', self.list_lines[0])
        # stesso XMLTV anche come x-tvg-url (compatibilita' player alternativi)
        self.assertIn('x-tvg-url="https://example.com/epg.xml"', self.list_lines[0])

    def test_dash_one_duration_accepted(self):
        self.assertIn('tvg-id="rai-1"', self.text)
        self.assertIn(",Rai 1", self.text)

    def test_quoted_comma_does_not_break_name_or_group(self):
        self.assertIn('group-title="News, Sport"', self.text)
        self.assertIn(",Canale 5", self.text)

    def test_missing_name_and_group_have_fallbacks(self):
        self.assertIn(",La7", self.text)  # nome recuperato da tvg-name
        self.assertIn('group-title="Italia"', self.text)  # gruppo mancante -> default
        self.assertNotIn('tvg-logo=""', self.text)
        self.assertNotIn("tvg-shift", self.text)

    def test_conflicting_ids_both_kept_and_uniquified(self):
        self.assertIn('tvg-id="dup"', self.text)
        self.assertIn('tvg-id="dup-2"', self.text)
        self.assertIn("Dup Uno", self.text)
        self.assertIn("Dup Due", self.text)
        self.assertNotIn("Dup Due Clone", self.text)

    def test_url_with_space_is_encoded_not_dropped(self):
        self.assertIn("https://example.com/con%20spazio/stream.m3u8", self.text)
        self.assertEqual(self.stats.get("url_con_spazi_corretti"), 1)

    def test_simple_playlist_complete(self):
        simple_text = "\n".join(self.simple_lines)
        self.assertEqual(simple_text.count("#EXTINF"), 6)
        self.assertIn("https://example.com/rai1/stream.m3u8", simple_text)
        self.assertNotIn("EXTVLCOPT", simple_text)

    def test_same_url_different_ids_both_kept(self):
        # Dedup non restrittiva: stesso URL ma tvg-id diverso = canali
        # distinti (es. simulcast), nessuno dei due deve essere scartato.
        src = "\n".join([
            "#EXTM3U",
            '#EXTINF:1 tvg-id="a" group-title="g", Canale A',
            "https://example.com/shared.m3u8",
            '#EXTINF:2 tvg-id="b" group-title="g", Canale B',
            "https://example.com/shared.m3u8",
        ])
        lines, _simple, stats = convert_playlist_text(src)
        self.assertEqual(stats["canali_scritti"], 2)
        self.assertNotIn("duplicato_esatto", stats)
        errors, _ = validate_lines(lines, "list.m3u")
        self.assertEqual(errors, [])

    def test_epg_alignment_and_logo_from_epg(self):
        # XMLTV con id in stile "Rai1.it": il tvg-id sorgente diverso viene
        # riscritto con l'id EPG esatto e il logo arriva dall'icona EPG.
        epg = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<tv>"
            '<channel id="Rai1.it"><display-name>Rai 1</display-name>'
            '<icon src="https://example.com/logo/rai1.png"/></channel>'
            '<channel id="Canale5.it"><display-name>Canale 5</display-name>'
            '<icon src="https://example.com/logo/c5.png"/></channel>'
            "</tv>"
        )
        src = "\n".join([
            '#EXTM3U url-tvg="https://example.com/epg.xml"',
            '#EXTINF:1 tvg-id="rai-1" tvg-name="Rai 1" group-title="rai", Rai 1',
            "https://example.com/rai1.m3u8",
            '#EXTINF:5 tvg-id="sbagliato" tvg-name="Canale 5" group-title="mediaset", Canale 5',
            "https://example.com/c5.m3u8",
            '#EXTINF:99 tvg-id="mistero" group-title="x", Mistero',
            "https://example.com/mistero.m3u8",
        ])
        lines, _simple, stats = convert_playlist_text(src, epg)
        text = "\n".join(lines)
        self.assertIn('tvg-id="Rai1.it"', text)
        self.assertIn('tvg-id="Canale5.it"', text)
        self.assertIn('tvg-logo="https://example.com/logo/rai1.png"', text)
        self.assertIn('tvg-logo="https://example.com/logo/c5.png"', text)
        self.assertEqual(stats.get("tvg_id_allineato_epg"), 2)
        self.assertEqual(stats.get("logo_da_epg"), 2)
        self.assertEqual(stats.get("canali_con_logo"), 2)
        self.assertEqual(stats.get("canali_con_tvg_id"), 3)
        # il canale fuori EPG resta, ma viene elencato come scoperto
        self.assertEqual(stats.get("id_senza_epg_nomi"), ["Mistero"])
        self.assertEqual(stats.get("senza_logo_nomi"), ["Mistero"])
        errors, _ = validate_lines(lines, "list.m3u")
        self.assertEqual(errors, [])

    def test_logo_fallback_table_and_non_https_logo(self):
        src = "\n".join([
            "#EXTM3U",
            '#EXTINF:1 tvg-id="rai-1" group-title="rai", Rai 1',
            "https://example.com/rai1.m3u8",
            '#EXTINF:2 tvg-id="rai-2" tvg-logo="logo-relativo.png" group-title="rai", Rai 2',
            "https://example.com/rai2.m3u8",
        ])
        lines, _simple, stats = convert_playlist_text(src)
        text = "\n".join(lines)
        self.assertIn("channels/217/logo", text)  # fallback per rai-1
        self.assertIn("channels/218/logo", text)  # fallback per rai-2 (logo relativo scartato)
        self.assertNotIn("logo-relativo", text)
        self.assertEqual(stats.get("logo_da_fallback"), 2)
        self.assertEqual(stats.get("logo_non_https_scartato"), 1)
        self.assertEqual(stats.get("senza_logo_nomi"), [])

    def test_outputs_pass_validation(self):
        for label, lines in (("list.m3u", self.list_lines), ("simple.m3u", self.simple_lines)):
            errors, _warnings = validate_lines(lines, label)
            self.assertEqual(errors, [], f"{label}: {errors}")


class ValidatorTests(unittest.TestCase):
    def test_rejects_broken_playlist(self):
        broken = [
            "#EXTM3U",
            '#EXTINF:-1 tvg-id="x" tvg-shift="",',  # nome vuoto + attributo vuoto
            "#EXTINF:-1 tvg-id=\"y\",Secondo Senza URL proprio",
        ]
        errors, _ = validate_lines(broken, "list.m3u")
        self.assertTrue(errors)

    def test_accepts_extinf_without_attributes(self):
        # Forma "#EXTINF:-1,Nome" (simple.m3u senza tvg-chno): valida.
        ok = ["#EXTM3U", "#EXTINF:-1,Canale", "https://e.com/a.m3u8"]
        errors, _ = validate_lines(ok, "simple.m3u")
        self.assertEqual(errors, [])

    def test_rejects_header_without_epg(self):
        # Playlist completa senza url-tvg: TiviMate non caricherebbe l'EPG.
        no_epg = [
            "#EXTM3U",
            '#EXTINF:-1 tvg-id="x" tvg-logo="https://e.com/x.png",Canale X',
            "https://e.com/a.m3u8",
        ]
        errors, _ = validate_lines(no_epg, "list.m3u")
        self.assertTrue(any("url-tvg" in e for e in errors))
        with_epg = [
            '#EXTM3U url-tvg="https://e.com/epg.xml" x-tvg-url="https://e.com/epg.xml"',
            '#EXTINF:-1 tvg-id="x" tvg-logo="https://e.com/x.png",Canale X',
            "https://e.com/a.m3u8",
        ]
        errors, _ = validate_lines(with_epg, "list.m3u")
        self.assertEqual(errors, [])

    def test_coverage_report(self):
        lines = [
            '#EXTM3U url-tvg="https://e.com/epg.xml"',
            '#EXTINF:-1 tvg-id="a" tvg-logo="https://e.com/a.png" group-title="g",Canale A',
            "https://e.com/a.m3u8",
            '#EXTINF:-1 group-title="g",Canale B',
            "https://e.com/b.m3u8",
        ]
        cov = coverage_report(lines)
        self.assertEqual(cov["totale"], 2)
        self.assertEqual(cov["con_logo"], 1)
        self.assertEqual(cov["con_tvg_id"], 1)
        self.assertEqual(cov["senza_logo"], ["Canale B"])
        self.assertEqual(cov["senza_tvg_id"], ["Canale B"])
        report = format_coverage(cov)
        self.assertIn("50.0%", report)
        self.assertIn("Canale B", report)

    def test_rejects_missing_header(self):
        errors, _ = validate_lines(['#EXTINF:-1,Canale', "https://e.com/a.m3u8"], "list.m3u")
        self.assertTrue(any("#EXTM3U" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
