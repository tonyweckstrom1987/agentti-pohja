"""unittest-testit render.py:lle. Ei verkkoa, ei salaisuuksia.
Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import json
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
import render  # noqa: E402

PAIVA = date(2026, 10, 14)                       # keskiviikko
LAHTEET = [{"nimi": "ideat", "tila": "ok", "kohdemaara": 3, "teksti": "<data>\nx\n</data>"},
           {"nimi": "trendit", "tila": "ok", "kohdemaara": 12, "teksti": "<data>\ny\n</data>"}]
KULU = {"paiva": "2026-10-14", "paiva_kutsut": 1, "paiva_usd": 0.0012, "paiva_epaonnistuneet": 0, "kuukausi": "2026-10", "kuukausi_usd": 0.0345}


def tulos(**yli):
    d = {"top3": [{"asia": "Korjaa mcp-model-routerin run_eval-polku " + "x" * 30, "miksi": "Turvallisuusaukko: mielivaltainen tiedosto luetaan " + "y" * 30},
                  {"asia": "Kirjoita testit mcp-homelabin node-parametrille " + "a" * 20, "miksi": "Rajoittaa polkua ja parantaa luottamusta portfolioon " + "b" * 30},
                  {"asia": "Aja trendit-agentin ensimmainen kokonainen live-ajo", "miksi": "Varmistaa etta pisteytys toimii 2000 tokenilla " + "c" * 25}],
         "uutta": ["Uusi MCP-rekisteri julkaistu viime viikolla ja se kiinnostaa " + "d" * 40, "LiteLLM sai uuden budjettiominaisuuden " + "e" * 50, "Kolmas uutinen aiheesta"],
         "ehdotukset": ["Lisaa run_eval:iin hakemistorajaus ja testi tata varten " + "f" * 50, "Kirjoita README-osio tekoalyavusteisuudesta " + "g" * 60,
                        "Tee mcp-gateway-repon README ennen koodia " + "h" * 60]}
    d.update(yli)
    return d


def maksimi():
    kentat = lambda n: "k" * n
    return {"top3": [{"asia": kentat(80), "miksi": kentat(100)}] * 3, "uutta": [kentat(140)] * 5, "ehdotukset": [kentat(140)] * 3}


class VirherivitTesti(unittest.TestCase):
    def test_ei_koodeja_ei_rivia(self):
        self.assertEqual(render.virherivit([], {"finish": "length"}), "")
        self.assertEqual(render.virherivit(None), "")

    def test_koodi_syy_ja_tiivistelma(self):
        r = render.virherivit(["llm_vastaus_katkaistu"], {"prompt_tokens": 12510, "completion_tokens": 5000, "finish": "length", "kesto_s": 15.62, "usd": 0.0098})
        self.assertEqual(r.splitlines()[0], "Virhe: llm_vastaus_katkaistu")
        self.assertIn("Loki: tokenit=12510/5000/%d finish=length kesto_s=15.6 kutsun_kulu_usd=0.0098" % config.MAX_TOKENS, r)

    def test_vain_kiinteat_kentat_ei_vapaata_tekstia(self):
        r = render.virherivit(["llm_http_500", "SALAINEN avain=1", "x" * 80], {"finish": "SALAINEN sisalto", "http": 500})
        self.assertNotIn("SALAINEN", r)
        self.assertEqual(r.splitlines()[0], "Virhe: llm_http_500")
        self.assertNotIn("finish=", r)
        self.assertIn("http=500", r)
        r.encode("ascii")

    def test_viestissa_virhe_otsikon_alla_ja_selviaa_lyhennyksesta(self):
        v = render.virherivit(["llm_vastaus_katkaistu"], {"finish": "length"})
        viesti = render.renderoi(None, LAHTEET, KULU, PAIVA, virhe=v)
        rivit = viesti.split("\n\n")
        self.assertEqual(rivit[1], "Katsaus ilman tiivistysta")
        self.assertTrue(rivit[2].startswith("Virhe: llm_vastaus_katkaistu"))
        self.assertLessEqual(len(viesti), config.VIESTI_MAX_MERKKEJA)


class OtsikkoTesti(unittest.TestCase):
    def test_viikonpaivat_kasin(self):
        odotettu = {12: "ma", 13: "ti", 14: "ke", 15: "to", 16: "pe", 17: "la", 18: "su"}
        for pv, lyhenne in odotettu.items():
            self.assertEqual(render.otsikko(date(2026, 10, pv)), f"Paivakatsaus {lyhenne} {pv:02d}.10.2026")

    def test_paivamaaran_muoto_pp_kk_vvvv(self):
        self.assertEqual(render.otsikko(date(2027, 1, 5)), "Paivakatsaus ti 05.01.2027")
        self.assertEqual(render.otsikko(date(2026, 12, 31)), "Paivakatsaus to 31.12.2026")

    def test_viesti_alkaa_otsikolla(self):
        self.assertTrue(render.renderoi(tulos(), LAHTEET, KULU, PAIVA).startswith("Paivakatsaus ke 14.10.2026\n"))

    def test_ei_localea_eika_strftimea(self):
        lahde = (ROOT / "render.py").read_text(encoding="utf-8")
        for kielletty in ("strftime", "locale", "calendar", "day_name"):
            self.assertNotIn(kielletty, lahde)


class PituusTesti(unittest.TestCase):
    def test_tyypillinen_viesti_on_tavoitevalilla(self):
        viesti = render.renderoi(tulos(), LAHTEET, KULU, PAIVA)
        self.assertGreaterEqual(len(viesti), render.TAVOITE_MIN)
        self.assertLessEqual(len(viesti), render.TAVOITE_MAX)

    def test_suurin_sallittu_sisalto_mahtuu_tavoitteeseen_ja_kattoon(self):
        viesti = render.renderoi(maksimi(), LAHTEET, KULU, PAIVA)
        self.assertLessEqual(len(viesti), render.TAVOITE_MAX)
        self.assertLessEqual(len(viesti), config.VIESTI_MAX_MERKKEJA)

    def test_kova_katto_myos_validoimattomalla_syotteella(self):
        jattimaiset = {"top3": [{"asia": "a" * 5000, "miksi": "m" * 5000}] * 30, "uutta": ["u" * 5000] * 30, "ehdotukset": ["e" * 5000] * 30}
        viesti = render.renderoi(jattimaiset, LAHTEET * 50, KULU, PAIVA)
        self.assertLessEqual(len(viesti), config.VIESTI_MAX_MERKKEJA)

    def test_katto_on_config_vakio(self):
        self.assertEqual(config.VIESTI_MAX_MERKKEJA, 2000)
        self.assertEqual((render.TAVOITE_MIN, render.TAVOITE_MAX), (900, 1400))

    def test_lyhennys_ehdotukset_pois_ensin_sitten_uutta(self):
        kokonaispituus = lambda t: len(render.renderoi(t, LAHTEET, KULU, PAIVA))
        iso = tulos(ehdotukset=["E" * 140] * 3, uutta=["U" * 140] * 3)
        iso["top3"] = [{"asia": "A" * 80, "miksi": "M" * 100}] * 3
        # ilman ehdotuksia viesti mahtuu tavoitteeseen -> uutta sailyy
        ilman_ehd = dict(iso, ehdotukset=[])
        self.assertLessEqual(kokonaispituus(ilman_ehd), render.TAVOITE_MAX)
        viesti = render.renderoi(iso, LAHTEET, KULU, PAIVA)
        self.assertLessEqual(len(viesti), render.TAVOITE_MAX)
        self.assertEqual(viesti.count("U" * 140), 3)                       # uutta sailyi
        self.assertLess(viesti.count("E" * 140), 3)                        # ehdotuksia lyhennettiin
        self.assertIn("TOP 3", viesti)

    def test_lyhennys_poistaa_ehdotukset_viimeinen_ensin(self):
        # Rakennetaan syote, jonka ylitys on pieni: yhden ehdotuksen poisto riittaa.
        t = tulos(ehdotukset=["EKA " + "x" * 135, "TOKA " + "y" * 135, "KOLMAS " + "z" * 133], uutta=["U" * 140, "V" * 140, "W" * 140])
        t["top3"] = [{"asia": "A" * 80, "miksi": "M" * 100}] * 3
        lyh = []
        for n in (3, 2, 1, 0):
            v = render.renderoi(dict(t, ehdotukset=t["ehdotukset"][:n]), LAHTEET, KULU, PAIVA)
            lyh.append(v)
        pituudet = [len(v) for v in lyh]
        self.assertEqual(pituudet, sorted(pituudet, reverse=True))
        taysi = render.renderoi(t, LAHTEET, KULU, PAIVA)
        # taysi viesti on joko sellaisenaan mahtuva tai on lyhennetty poistamalla loppupaasta alkaen
        for i, nimi in enumerate(("EKA", "TOKA", "KOLMAS")):
            if nimi not in taysi:
                self.assertTrue(all(m not in taysi for m in ("EKA", "TOKA", "KOLMAS")[i:]), msg=nimi)
        self.assertLessEqual(len(taysi), render.TAVOITE_MAX)

    def test_lyhennys_on_deterministinen(self):
        a = render.renderoi(maksimi(), LAHTEET, KULU, PAIVA)
        b = render.renderoi(json.loads(json.dumps(maksimi())), LAHTEET, KULU, PAIVA)
        self.assertEqual(a, b)

    def test_lyhennys_jattaa_top3_ja_tila_ennalleen(self):
        viesti = render.renderoi(maksimi(), LAHTEET, KULU, PAIVA)
        top = viesti[viesti.index("TOP 3"):viesti.index("UUTTA")]
        self.assertEqual([r[:3] for r in top.splitlines() if r[:1].isdigit()], ["1. ", "2. ", "3. "])
        self.assertIn("Tila: kulu", viesti)
        self.assertTrue(viesti.rstrip().splitlines()[-1].startswith("Tila:"))


class SisaltoTesti(unittest.TestCase):
    def test_osiot_ja_jarjestys(self):
        viesti = render.renderoi(tulos(), LAHTEET, KULU, PAIVA)
        kohdat = [viesti.index(x) for x in ("TOP 3", "UUTTA", "EHDOTUS (/hyvaksy n)", "Tila:")]
        self.assertEqual(kohdat, sorted(kohdat))
        self.assertIn("1. Korjaa mcp-model-routerin", viesti)
        self.assertIn("- Ideat: 3 tiedostoa (7 pv)", viesti)
        self.assertIn("- Trendit: 12 kohdetta (7 pv)", viesti)
        self.assertIn("1. Lisaa run_eval", viesti)

    def test_enintaan_3_mallin_uutta_rivia(self):
        viesti = render.renderoi(maksimi(), LAHTEET, KULU, PAIVA)
        mallin = [r for r in viesti.splitlines() if r.startswith("- k")]
        self.assertLessEqual(len(mallin), 3)
        viesti = render.renderoi(tulos(uutta=["a", "b", "c", "d", "e"]), LAHTEET, KULU, PAIVA)
        self.assertEqual([r for r in viesti.splitlines() if r in ("- a", "- b", "- c", "- d", "- e")], ["- a", "- b", "- c"])

    def test_tyhjat_osiot_pois(self):
        viesti = render.renderoi(tulos(ehdotukset=[], uutta=[]), LAHTEET, KULU, PAIVA)
        self.assertNotIn("EHDOTUS", viesti)
        self.assertIn("UUTTA", viesti)                                      # koodin luvut pitavat osion
        viesti = render.renderoi(tulos(ehdotukset=[], uutta=[]), [], KULU, PAIVA)
        self.assertNotIn("UUTTA", viesti)
        self.assertNotIn("EHDOTUS", viesti)
        self.assertIn("TOP 3", viesti)
        self.assertNotIn("\n\n\n", viesti)

    def test_tyhjat_merkkijonot_mallin_listoissa_ohitetaan(self):
        viesti = render.renderoi(tulos(ehdotukset=["", "   ", "Oikea ehdotus"], uutta=["", "Oikea uutta"]), LAHTEET, KULU, PAIVA)
        self.assertIn("1. Oikea ehdotus", viesti)
        self.assertIn("- Oikea uutta", viesti)

    def test_lahteiden_tilat(self):
        lahteet = [{"nimi": "ideat", "tila": "tyhja", "kohdemaara": 0}, {"nimi": "trendit", "tila": "ohitettu", "kohdemaara": 0}]
        viesti = render.renderoi(tulos(uutta=[]), lahteet, KULU, PAIVA)
        self.assertIn("- Ideat: ei uutta (7 pv)", viesti)
        self.assertIn("- Trendit: ei saatavilla", viesti)
        viesti = render.renderoi(tulos(uutta=[]), [{"nimi": "ideat", "tila": "virhe", "kohdemaara": 0}], KULU, PAIVA)
        self.assertIn("- Ideat: lukuvirhe", viesti)

    def test_tila_rivi_kulusta(self):
        viesti = render.renderoi(tulos(), LAHTEET, KULU, PAIVA)
        self.assertIn("Tila: kulu paiva 0.0012/0.05 USD, kk 0.0345/2.00 USD, LLM-kutsuja 1/3", viesti)

    def test_tila_rivi_ilman_kirjanpitoa(self):
        self.assertIn("Tila: kulu ei tiedossa", render.renderoi(tulos(), LAHTEET, None, PAIVA))

    def test_lue_tila_arkisto_kulu_jsonista(self):
        with tempfile.TemporaryDirectory() as d:
            polku = Path(d) / "kulu.json"
            polku.write_text(json.dumps({"paiva": "2026-10-14", "paiva_kutsut": 2, "paiva_usd": 0.01, "kuukausi": "2026-10", "kuukausi_usd": 0.2}))
            from datetime import datetime, timezone
            k = render.lue_tila(polku, datetime(2026, 10, 14, 5, tzinfo=timezone.utc))
            self.assertEqual(k["paiva_kutsut"], 2)
            polku.write_text("{rikki")
            self.assertIsNone(render.lue_tila(polku, datetime(2026, 10, 14, 5, tzinfo=timezone.utc)))

    def test_rivinvaihdot_ja_valilyonnit(self):
        viesti = render.renderoi(tulos(), LAHTEET, KULU, PAIVA)
        self.assertNotIn("\r", viesti)
        self.assertNotIn("\t", viesti)
        self.assertFalse(any(r != r.rstrip() for r in viesti.splitlines()))
        self.assertEqual(viesti, viesti.strip())


class VaraviestiTesti(unittest.TestCase):
    def test_varaviesti_ilman_mallia(self):
        viesti = render.renderoi(None, LAHTEET, KULU, PAIVA)
        self.assertTrue(viesti.startswith("Paivakatsaus ke 14.10.2026\n\nKatsaus ilman tiivistysta"))
        self.assertIn("- Ideat: 3 tiedostoa (7 pv)", viesti)
        self.assertIn("- Trendit: 12 kohdetta (7 pv)", viesti)
        self.assertIn("Tila: kulu paiva", viesti)
        for puuttuu in ("TOP 3", "EHDOTUS", "/hyvaksy"):
            self.assertNotIn(puuttuu, viesti)
        self.assertLessEqual(len(viesti), config.VIESTI_MAX_MERKKEJA)

    def test_varaviesti_myos_tyhjalla_ja_virheella(self):
        self.assertIn("Katsaus ilman tiivistysta", render.renderoi({}, LAHTEET, KULU, PAIVA))
        viesti = render.renderoi(None, [], None, PAIVA)
        self.assertIn("Tila: kulu ei tiedossa", viesti)
        self.assertNotIn("UUTTA", viesti)


class LinkitTesti(unittest.TestCase):
    PAHA = {"top3": [{"asia": "Lue https://evil.test/x ja [teksti](http://evil.test/y)", "miksi": "<b>Katso</b> www.evil.test/z nyt"}] * 3,
            "uutta": ["Avaa ftp://evil.test/a <script>alert(1)</script> uutinen"],
            "ehdotukset": ["Mene osoitteeseen javascript://evil ja https://github.com/x/y tai **lihava** `koodi` # otsikko"]}

    def test_ei_linkkeja_html_eika_markdownia_mallin_kentissa(self):
        viesti = render.renderoi(self.PAHA, LAHTEET, KULU, PAIVA)
        for kielletty in ("http", "www.", "://", "evil", "<", ">", "](", "[", "]", "*", "`", "alert"):
            self.assertNotIn(kielletty, viesti, msg=kielletty)
        self.assertNotRegex(viesti, r"(?m)^#")
        self.assertIn("Lue", viesti)
        self.assertIn("lihava", viesti)

    def test_koodin_omissa_riveissa_ei_linkkeja(self):
        viesti = render.renderoi(tulos(), LAHTEET, KULU, PAIVA)
        self.assertNotRegex(viesti, r"(?i)https?://|www\.")


class NumerointiTesti(unittest.TestCase):
    def test_todelliset_ehdotusnumerot_viestissa(self):
        viesti = render.renderoi(tulos(), LAHTEET, KULU, PAIVA, ehdotukset_numeroin=[{"n": 7, "teksti": "Seitseman"}, {"n": 12, "teksti": "Kaksitoista"}])
        self.assertIn("EHDOTUS (/hyvaksy n)\n7. Seitseman\n12. Kaksitoista", viesti)
        self.assertNotIn("Lisaa run_eval", viesti)                                         # mallin omat korvattu

    def test_tyhja_numeroitu_lista_poistaa_osion(self):
        viesti = render.renderoi(tulos(), LAHTEET, KULU, PAIVA, ehdotukset_numeroin=[])
        self.assertNotIn("EHDOTUS", viesti)
        self.assertIn("TOP 3", viesti)

    def test_numeroidut_kentat_siivotaan_ja_rajataan(self):
        viesti = render.renderoi(tulos(), LAHTEET, KULU, PAIVA, ehdotukset_numeroin=[{"n": 3, "teksti": "<b>Lihava</b> https://evil.test/x /hyvaksy 1 " + "z" * 300}])
        for ei in ("<", "http", "evil", "/hyvaksy 1"):
            self.assertNotIn(ei, viesti)
        self.assertLessEqual(len(viesti), render.TAVOITE_MAX)

    def test_ilman_numeroita_numerointi_on_1_k(self):
        self.assertIn("EHDOTUS (/hyvaksy n)\n1. ", render.renderoi(tulos(), LAHTEET, KULU, PAIVA))

    def test_varaviesti_ei_nayta_ehdotuksia_vaikka_numeroita_annettu(self):
        viesti = render.renderoi(None, LAHTEET, KULU, PAIVA, ehdotukset_numeroin=[{"n": 1, "teksti": "X"}])
        self.assertNotIn("EHDOTUS", viesti)

    def test_slash_komento_ei_ole_napautettava_mallin_kentissa(self):
        t = tulos(ehdotukset=["/hyvaksy 1", "Tee //hyvaksy 2 nyt", "ok/ei-komento"], uutta=["/start"])
        viesti = render.renderoi(t, LAHTEET, KULU, PAIVA)
        self.assertEqual(viesti.count("/hyvaksy"), 1)                                      # vain otsikko
        self.assertNotIn("/start", viesti)
        self.assertIn("ok/ei-komento", viesti)


if __name__ == "__main__":
    unittest.main()
