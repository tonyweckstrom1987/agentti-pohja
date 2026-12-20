"""Mallien tyonjako: mallin valinta, kulutusmittari, Tonyn varaus ja kayttorajan pysaytys (tehtava 2026-11-03 doc 71)."""
import json
import subprocess
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta
from pathlib import Path

from claudejono import ajuri, kulutus, litellm_ajo, malli, varaus
from claudejono.test_ajuri import Pohja

TZ = kulutus.TZ
# Oikea `claude -p --output-format json` -tuloste (3.11.2026, lyhennetty): kentat ovat samat kuin oikeassa ajossa.
CLAUDE_JSON = json.dumps({
    "type": "result", "subtype": "success", "is_error": False, "result": "ok", "total_cost_usd": 0.0498512, "duration_api_ms": 1400,
    "usage": {"input_tokens": 2, "cache_creation_input_tokens": 12124, "cache_read_input_tokens": 13112, "output_tokens": 4},
    "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 2, "outputTokens": 4, "costUSD": 0.0498512}}})


def ajo(kom_lista, teksti="valmis\nTodennettu k\u00e4yt\u00f6ss\u00e4: testiajo", **lisa):
    def suorita(kom, **kw):
        kom_lista.append(kom)
        return subprocess.CompletedProcess(kom, 0, json.dumps({"subtype": "success", "result": teksti, **lisa}), "")
    return suorita


class MallinValinta(unittest.TestCase):
    def test_kentta_voittaa_tyypin(self):
        m = malli.valitse("2026-11-03-01-suunnittelu-x.md", "Malli: sonnet\nteksti")
        self.assertEqual((m.reitti, m.nimi, m.lahde), ("claude", "sonnet", "kentta"))
        m = malli.valitse("2026-11-03-01-x.md", "Malli: openrouter:deepseek-flash\nTiivista tama.")
        self.assertEqual((m.reitti, m.nimi, m.tunniste), ("openrouter", "deepseek-flash", "openrouter:deepseek-flash"))
        self.assertEqual(malli.valitse("a", "  malli:  OPUS  \n").tunniste, "opus")

    def test_tyyppi_antaa_mallin_ja_oletus_on_sonnet(self):
        self.assertEqual(malli.valitse("2026-11-03-02-arkkitehtuuri-lukko.md", "").tunniste, "opus")
        self.assertEqual(malli.valitse("2026-11-03-03-paivakatsaus-teksti.md", "Tiivista.").tunniste, "openrouter:deepseek-flash")
        m = malli.valitse("2026-11-03-04-korjaa-bugi.md", "")
        self.assertEqual((m.tunniste, m.lahde), ("sonnet", "oletus"))

    def test_halpa_reitti_ei_kaiken_tyokaluja_vaativan_tehtavan_tyyppiin(self):
        m = malli.valitse("2026-11-03-03-tarkkailu-x.md", "Avaa PR claudejono-pr:lla.")
        self.assertEqual(m.tunniste, "sonnet")

    def test_sallitun_listan_ulkopuolinen_malli_hylataan(self):
        for huono in ("gpt-5", "openrouter:posti-zdr", "openrouter:../x", "opus; rm", "openrouter:", "haiku"):
            m = malli.valitse("2026-11-03-04-korjaa.md", f"Malli: {huono}\n")
            self.assertEqual((m.tunniste, m.lahde), ("sonnet", "kentta-hylatty"), huono)

    def test_maininta_tekstin_seassa_ei_laukaise(self):
        self.assertEqual(malli.valitse("a", "kirjoita rivi `Malli: opus` tiedostoon").lahde, "oletus")

    def test_aivo_tehtava_aina_opus(self):
        """A1064: Tavoite: Aivo -> opus riippumatta Malli-rivista tai tyypista; lahde kertoo syyn."""
        for teksti in ("Tavoite: Aivo\ntee", "Malli: sonnet\nTavoite: Aivo\ntee", "Malli: openrouter:deepseek-flash\nTavoite: Aivo\n",
                       "Tavoite: aivo\nMalli: gpt-5\n", "Malli: opus\nTavoite: Aivo.\n"):
            m = malli.valitse("2026-11-22-01-korjaa-x.md", teksti)
            self.assertEqual((m.reitti, m.nimi, m.tunniste, m.lahde), ("claude", "opus", "opus", "aivo-opus"), teksti)
        # tyyppitaulukon halpa reitti ei pada Aivoa
        self.assertEqual(malli.valitse("2026-11-22-02-paivakatsaus-x.md", "Tavoite: Aivo\nTiivista.").lahde, "aivo-opus")

    def test_muut_tavoitteet_ennallaan(self):
        m = malli.valitse("2026-11-22-01-korjaa-x.md", "Tavoite: yllapito\ntee")
        self.assertEqual((m.tunniste, m.lahde), ("sonnet", "oletus"))
        self.assertEqual(malli.valitse("2026-11-22-01-x.md", "Tavoite: portfolio\nMalli: openrouter:qwen-coder\n").tunniste,
                         "openrouter:qwen-coder")
        self.assertEqual(malli.valitse("2026-11-22-02-paivakatsaus-x.md", "Tavoite: yllapito\nTiivista.").tunniste,
                         "openrouter:deepseek-flash")
        self.assertEqual(malli.valitse("2026-11-22-03-arkkitehtuuri-x.md", "Tavoite: ansainta\n").lahde, "tyyppi")
        # maininta tekstin seassa (ei rivin alussa) ei tee tehtavasta Aivo-tehtavaa
        self.assertEqual(malli.valitse("a", "Tavoite: yllapito\nkirjoita `Tavoite: Aivo` mallipohjaan").tunniste, "sonnet")

    def test_claude_komento_lisaa_mallin_ja_hylkaa_vieraan(self):
        self.assertEqual(ajuri.claude_komento("k", {}, "opus")[-2:], ["--model", "opus"])
        self.assertNotIn("--model", ajuri.claude_komento("k", {}))
        with self.assertRaises(ajuri.JonoVirhe):
            ajuri.claude_komento("k", {}, "gpt-5")


class AvainEiAgentille(unittest.TestCase):
    def test_litellm_avain_ei_valu_lapsen_ymparistoon(self):
        env = {"CLAUDEJONO_LITELLM_KEY": "x", "CLAUDEJONO_LITELLM_URL": "u", "PATH": "/bin", "CLAUDEJONO_AGENTTIEN_OSUUS_PROS": "60"}
        _kom, alaenv, _cwd = ajuri.lapsen_ajo("k", env, "/opt/agentscope", 1, "sonnet")
        self.assertNotIn("CLAUDEJONO_LITELLM_KEY", alaenv)
        self.assertNotIn("CLAUDEJONO_LITELLM_URL", alaenv)
        _kom, alaenv, _cwd = ajuri.lapsen_ajo("k", {**env, "CLAUDEJONO_KAYTTAJA": "claudejono"}, "/opt/agentscope", 1, "sonnet")
        self.assertNotIn("CLAUDEJONO_LITELLM_KEY", alaenv)


class Kulutus(unittest.TestCase):
    def setUp(self):
        self.tila = Path(tempfile.mkdtemp())
        self.nyt = datetime(2026, 11, 4, 8, 0, tzinfo=TZ)   # keskiviikko

    def test_claude_luvut_oikeasta_tulosteesta(self):
        l = kulutus.claude_luvut(CLAUDE_JSON)
        self.assertEqual((l["tokenit_in"], l["tokenit_out"], l["cache_luku"], l["cache_kirjoitus"]), (2, 4, 13112, 12124))
        self.assertEqual((l["usd"], l["api_ms"], l["malli_todellinen"]), (0.049851, 1400, "claude-sonnet-5-5"))
        self.assertEqual(kulutus.claude_luvut("ei jsonia"), {"jasennysvirhe": "ei_tulosta"})
        self.assertEqual(kulutus.claude_luvut("[1]"), {"jasennysvirhe": "ei_tulosta"})
        self.assertEqual(kulutus.claude_luvut(""), {"jasennysvirhe": "tyhja"})
        self.assertEqual(kulutus.claude_luvut(None), {"jasennysvirhe": "tyhja"})

    def test_jasennysvirhe_kirjataan_riville_ja_nakyy_rivilla(self):
        luvut = kulutus.claude_luvut("{rikki, salainen-sisalto")
        kulutus.kirjaa(self.tila, "sonnet", "t", 1, "tehtava", True, 1.0, luvut, self.nyt)
        r = kulutus.lue(self.tila)[0]
        self.assertEqual(r["jasennysvirhe"], "ei_tulosta")
        self.assertNotIn("salainen", json.dumps({k: v for k, v in r.items() if k != "_aika"}))  # vain vakiosanasto, ei tulosteen sisaltoa
        self.assertEqual(kulutus.malleittain([r])["sonnet"]["jasennysvirheita"], 1)
        self.assertIn("1 ajon luvut puuttuvat", kulutus.kulutusrivi(self.tila, self.nyt + timedelta(days=1)))

    def test_stdoutin_koko_rajataan(self):
        raja = 1000
        with mock.patch.object(kulutus, "STDOUT_MAX", raja):
            loppu = json.dumps({"type": "result", "usage": {"input_tokens": 7}})
            virta = "\n".join(['{"type":"assistant","x":"' + "a" * 400 + '"}'] * 20 + [loppu])
            self.assertGreater(len(virta), raja)
            self.assertEqual(kulutus.claude_luvut(virta), {"tokenit_in": 7})      # loppuolio loytyy lopusta
            # yksittainen iso JSON-olio (vanha --output-format json) jasentyy kuten ennen, vaikka ylittaisi rajan
            iso = json.dumps({"type": "result", "x": "a" * 3000, "usage": {"input_tokens": 9}})
            self.assertGreater(len(iso), raja)
            self.assertEqual(kulutus.claude_luvut(iso), {"tokenit_in": 9})
            # rivipohjainen virta ilman loppuoliota rajan ylittyessa: vakiosyy liian_suuri
            self.assertEqual(kulutus.claude_luvut("\n".join(['{"type":"assistant","x":"' + "a" * 400 + '"}'] * 20)),
                             {"jasennysvirhe": "liian_suuri"})

    def test_kirjaus_ja_malleittain_ja_rivi(self):
        k = lambda malli_, usd, ok=True, paivia=1: kulutus.kirjaa(
            self.tila, malli_, "t", 1, "tehtava", ok, 5.0, {"usd": usd, "tokenit_in": 10, "tokenit_out": 5}, self.nyt - timedelta(days=paivia))
        k("sonnet", 1.0); k("sonnet", 0.5, ok=False); k("opus", 2.0); k("openrouter:deepseek-flash", 0.01)
        k("sonnet", 4.0, paivia=2)   # maanantai: mukana viikossa, ei eilisessa
        rivi = kulutus.kulutusrivi(self.tila, self.nyt)
        self.assertIn("Mallikulutus eilen: ", rivi)
        eilen, viikko = rivi.split("Viikko:")
        self.assertIn("sonnet 2 ajoa 1.50 USD", eilen)
        self.assertIn("opus 1 ajoa 2.00 USD", eilen)
        self.assertIn("openrouter:deepseek-flash 1 ajoa 0.01 USD", eilen)
        self.assertIn("sonnet 3 ajoa 5.50 USD", viikko)
        m = kulutus.malleittain(kulutus.lue(self.tila))
        self.assertEqual((m["sonnet"]["ajoja"], m["sonnet"]["epaonnistui"], m["sonnet"]["tokenit_in"]), (3, 1, 30))

    def test_tyhja_loki_ei_kaada(self):
        self.assertIn("ei ajoja", kulutus.kulutusrivi(self.tila, self.nyt))
        (self.tila / kulutus.KULUTUS).write_text("rikki\n{\"aika\": 1}\n")
        self.assertEqual(kulutus.lue(self.tila), [])

    def test_laatu_malleittain_ja_siirtoehdotus(self):
        for malli_, otos, virheet in (("sonnet", 20, 2), ("openrouter:deepseek-flash", 20, 8), ("opus", 5, 0)):
            self.assertTrue(kulutus.kirjaa_laatu(self.tila, malli_, otos, virheet, self.nyt))
        p = kulutus.virheprosentit(self.tila)
        self.assertEqual(p["sonnet"], (20, 2, 10.0))
        self.assertIn("openrouter:deepseek-flash virheprosentti 40.0 %", kulutus.siirtoehdotus(self.tila))
        self.assertFalse(kulutus.kirjaa_laatu(self.tila, "x", 3, 5))   # virheita > otos
        self.assertFalse(kulutus.kirjaa_laatu(self.tila, "x", 0, 0))
        # bool on int-aliluokka: True/False ei saa kelvata otokseksi tai virhemaaraksi (vrt. _luku-bool-suojaus)
        self.assertFalse(kulutus.kirjaa_laatu(self.tila, "x", True, False))
        self.assertFalse(kulutus.kirjaa_laatu(self.tila, "x", 5, True))
        self.assertFalse(kulutus.kirjaa_laatu(self.tila, "x", True, 0))

    def test_ei_ehdotusta_pienella_otoksella_tai_pienella_erolla(self):
        kulutus.kirjaa_laatu(self.tila, "sonnet", 20, 2, self.nyt)
        kulutus.kirjaa_laatu(self.tila, "openrouter:deepseek-flash", 5, 5, self.nyt)
        self.assertIsNone(kulutus.siirtoehdotus(self.tila))
        uusi = Path(tempfile.mkdtemp())
        kulutus.kirjaa_laatu(uusi, "sonnet", 20, 2, self.nyt)
        kulutus.kirjaa_laatu(uusi, "openrouter:deepseek-flash", 20, 3, self.nyt)   # 15 % vs 10 %: ero alle 15 prosenttiyksikkoa
        self.assertIsNone(kulutus.siirtoehdotus(uusi))


class TononVaraus(unittest.TestCase):
    def setUp(self):
        self.tila = Path(tempfile.mkdtemp())
        self.ma = datetime(2026, 11, 2, 9, 0, tzinfo=TZ)   # maanantai
        self.nyt = self.ma + timedelta(days=2)

    def claude_kulutus(self, usd, aika):
        kulutus.kirjaa(self.tila, "sonnet", "t", 1, "tehtava", True, 1.0, {"usd": usd}, aika)

    def kalibroi(self, pros, aika):
        self.assertTrue(varaus.kirjaa_kalibrointi(self.tila, pros, aika))

    def test_osuus_oletus_60_ja_yksi_asetus(self):
        self.assertEqual(varaus.osuus_pros({}), 60.0)
        self.assertEqual(varaus.osuus_pros({"CLAUDEJONO_AGENTTIEN_OSUUS_PROS": "40"}), 40.0)
        for huono in ("x", "nan", "-5", "500", ""):
            self.assertIn(varaus.osuus_pros({"CLAUDEJONO_AGENTTIEN_OSUUS_PROS": huono}), (60.0, 0.0, 100.0), huono)

    def test_ilman_kalibrointia_ei_hidastusta_mutta_kysytaan(self):
        a = varaus.arvio(self.tila, {}, self.nyt)
        self.assertEqual((a["tila"], a["agentit_pros"], a["kaistoja"]), ("ei_kalibroitu", None, 1))
        rivi, kysymys = varaus.aamukooste_osa(self.tila, {}, self.nyt)
        self.assertIn("ei kalibroitu", rivi)
        self.assertIn("T\u00e4ll\u00e4 viikolla", kysymys)

    def test_kalibrointi_antaa_arvion_ja_hidastaa_ja_pysayttaa(self):
        env = {"CLAUDEJONO_KAISTOJA": "3"}
        self.kalibroi(10, self.ma)
        self.claude_kulutus(10.0, self.ma + timedelta(hours=5))
        self.kalibroi(20, self.ma + timedelta(days=1))          # 10 % / 10 USD = 1 % per USD
        a = varaus.arvio(self.tila, env, self.ma + timedelta(days=1, hours=1))
        self.assertEqual((a["tila"], a["agentit_pros"], a["kaistoja"]), ("ok", 10.0, 3))
        self.claude_kulutus(40.0, self.ma + timedelta(days=1, hours=2))   # yhteensa 50 USD -> 50 % >= 48 % (80 % rajasta 60)
        a = varaus.arvio(self.tila, env, self.nyt)
        self.assertEqual((a["tila"], a["agentit_pros"], a["kaistoja"]), ("hidasta", 50.0, 1))
        self.claude_kulutus(15.0, self.ma + timedelta(days=1, hours=3))   # 65 % >= 60 %
        a = varaus.arvio(self.tila, env, self.nyt)
        self.assertEqual((a["tila"], a["kaistoja"]), ("pysayta", 0))
        self.assertIsNotNone(varaus.claude_estetty(self.tila, env, 1, self.nyt))

    def test_raja_muuttuu_yhdesta_asetuksesta(self):
        self.kalibroi(0, self.ma); self.claude_kulutus(10.0, self.ma + timedelta(hours=1)); self.kalibroi(10, self.ma + timedelta(days=1))
        self.claude_kulutus(30.0, self.ma + timedelta(days=1, hours=1))   # 40 %
        self.assertEqual(varaus.arvio(self.tila, {}, self.nyt)["tila"], "ok")
        self.assertEqual(varaus.arvio(self.tila, {"CLAUDEJONO_AGENTTIEN_OSUUS_PROS": "40"}, self.nyt)["tila"], "pysayta")

    def test_openrouter_kulutus_ei_laske_tilauksen_osuutta(self):
        self.kalibroi(0, self.ma); self.claude_kulutus(10.0, self.ma + timedelta(hours=1)); self.kalibroi(10, self.ma + timedelta(days=1))
        kulutus.kirjaa(self.tila, "openrouter:deepseek-flash", "t", 1, "tehtava", True, 1.0, {"usd": 500.0}, self.nyt)
        self.assertEqual(varaus.arvio(self.tila, {}, self.nyt)["agentit_pros"], 10.0)

    def test_kokonaiskaytto_yli_rajan_pysayttaa(self):
        self.kalibroi(93, self.nyt - timedelta(hours=2))
        a = varaus.arvio(self.tila, {}, self.nyt)
        self.assertEqual((a["tila"], a["kaistoja"]), ("pysayta", 0))

    def test_viikon_yli_ei_verrata_ja_virheelliset_luvut_hylataan(self):
        for huono in (-1, 101, True, "x", None):
            self.assertFalse(varaus.kirjaa_kalibrointi(self.tila, huono))
        self.kalibroi(80, self.ma - timedelta(days=1)); self.claude_kulutus(10.0, self.ma - timedelta(hours=10))
        self.kalibroi(5, self.ma + timedelta(hours=2))   # uusi viikko: nollautuminen, ei kelpaa laskentaan
        self.assertEqual(varaus.arvio(self.tila, {}, self.nyt)["tila"], "ei_kalibroitu")

    def test_ilmoitus_vain_tilan_vaihtuessa(self):
        viestit = []
        a = {"tila": "hidasta", "syy": "s"}
        self.assertTrue(varaus.ilmoita_muutos(self.tila, a, viestit.append, 1.0))
        self.assertFalse(varaus.ilmoita_muutos(self.tila, a, viestit.append, 2.0))
        self.assertTrue(varaus.ilmoita_muutos(self.tila, {"tila": "pysayta", "syy": "s"}, viestit.append, 3.0))
        self.assertTrue(varaus.ilmoita_muutos(self.tila, {"tila": "ok", "syy": "s"}, viestit.append, 4.0))
        self.assertEqual(len(viestit), 3)

    def test_raja_tauko_ja_yritysten_lasku(self):
        self.assertEqual(varaus.raja_tauolla(self.tila, 1000.0), 0)
        tauko, n = varaus.kirjaa_raja(self.tila, 1, "t.md", {}, 1000.0)
        self.assertEqual((tauko, n), (3600, 1))
        self.assertEqual(varaus.raja_tauolla(self.tila, 1500.0), 3100)
        self.assertEqual(varaus.raja_tauolla(self.tila, 5000.0), 0)
        self.assertEqual(varaus.kirjaa_raja(self.tila, 1, "t.md", {"CLAUDEJONO_RAJA_TAUKO_S": "x"}, 1.0)[1], 2)


class AjuriReitit(Pohja):
    ENV = {"CLAUDEJONO_ITSESUUNNITTELU": "0"}

    def test_claude_reitti_valitsee_mallin_kirjaa_kulutuksen_ja_mallin_tulokseen(self):
        self.lisaa_tehtava("2026-11-03-01-x.md", "Malli: opus\ntee")
        self.lisaa_tehtava("2026-11-03-02-y.md", "tee")
        komennot = []
        suorita = ajo(komennot, usage={"input_tokens": 3, "output_tokens": 4}, total_cost_usd=0.5)
        self.assertEqual(ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=suorita), "claude-jono: 2026-11-03-01-x.md VALMIS")
        self.assertEqual(ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=suorita), "claude-jono: 2026-11-03-02-y.md VALMIS")
        self.assertEqual([k[k.index("--model") + 1] for k in komennot], ["opus", "sonnet"])
        rivit = kulutus.lue(self.tmp)
        self.assertEqual([(r["malli"], r["tehtava"], r["tokenit_in"], r["usd"]) for r in rivit],
                         [("opus", "2026-11-03-01-x.md", 3, 0.5), ("sonnet", "2026-11-03-02-y.md", 3, 0.5)])
        self.assertIn("- Malli: opus\n", (self.repo / ajuri.JONO / "tulokset" / "2026-11-03-01-x.md").read_text())

    def test_aivo_tehtava_ajetaan_opuksella_ja_opuksen_rajoilla(self):
        self.lisaa_tehtava("2026-11-22-01-x.md", "Malli: sonnet\nTavoite: Aivo\ntee")
        komennot, ajat = [], []

        def suorita(kom, **kw):
            komennot.append(kom)
            ajat.append(kw.get("timeout"))
            return subprocess.CompletedProcess(kom, 0, json.dumps({"subtype": "success", "result": "valmis\nTodennettu k\u00e4yt\u00f6ss\u00e4: testi"}), "")
        def ei_saa(*a, **kw):
            raise AssertionError("openrouteria ei pida kutsua")
        self.assertEqual(ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=suorita, litellm=ei_saa),
                         "claude-jono: 2026-11-22-01-x.md VALMIS")
        k = komennot[0]
        self.assertEqual(k[k.index("--model") + 1], "opus")
        self.assertEqual(k[k.index("--max-turns") + 1], str(ajuri.OPUS_MAX_KIERROKSET))
        self.assertEqual(ajat[0], ajuri.aikaraja_s({}, "opus"))
        self.assertIn("- Malli: opus\n", (self.repo / ajuri.JONO / "tulokset" / "2026-11-22-01-x.md").read_text())

    def test_openrouter_reitti_ei_kayta_claudea(self):
        self.lisaa_tehtava("2026-11-03-01-x.md", "Malli: openrouter:deepseek-flash\nTiivista.")
        kutsut = []

        def litellm(alias, teksti, env):
            kutsut.append(alias)
            return True, "Tiivistelma.", {"tokenit_in": 50, "tokenit_out": 9, "usd": 0.0004}
        def ei_saa(*a, **kw):
            raise AssertionError("claudea ei pida kutsua")
        v = ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=ei_saa, litellm=litellm)
        self.assertEqual(v, "claude-jono: 2026-11-03-01-x.md VALMIS")
        self.assertEqual(kutsut, ["deepseek-flash"])
        r = kulutus.lue(self.tmp)[0]
        self.assertEqual((r["malli"], r["tokenit_out"], r["usd"]), ("openrouter:deepseek-flash", 9, 0.0004))
        teksti = (self.repo / ajuri.JONO / "tulokset" / "2026-11-03-01-x.md").read_text()
        self.assertIn("- Malli: openrouter:deepseek-flash", teksti)
        self.assertIn("Tiivistelma.", teksti)

    def test_openrouter_ilman_avainta_jaa_jonoon_eika_jumita_muita(self):
        self.lisaa_tehtava("2026-11-03-01-x.md", "Malli: openrouter:deepseek-flash\nTiivista.")
        self.lisaa_tehtava("2026-11-03-02-y.md", "tee")
        komennot = []
        v = ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=ajo(komennot))
        self.assertEqual(v, "claude-jono: 2026-11-03-02-y.md VALMIS")
        v = ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=ajo(komennot))
        self.assertTrue(v.startswith("jono odottaa"), v)
        self.assertFalse((self.repo / ajuri.JONO / "tulokset" / "2026-11-03-01-x.md").exists())

    def test_varaus_pysayttaa_claude_mutta_ei_openrouteria(self):
        self.lisaa_tehtava("2026-11-03-01-x.md", "tee")
        self.lisaa_tehtava("2026-11-03-02-y.md", "Malli: openrouter:qwen-coder\nluokittele")
        nyt = datetime.now(TZ)
        ma = kulutus.viikon_alku(nyt)
        # Kalibrointi: 1 % / USD, agenttien kulutus 70 USD -> 70 % >= 60 %
        kulutus.kirjaa(self.tmp, "sonnet", "a", 1, "tehtava", True, 1.0, {"usd": 70.0}, ma + timedelta(seconds=2))
        (self.tmp / varaus.KALIBROINTI).write_text(
            json.dumps({"aika": (ma + timedelta(seconds=1)).isoformat(), "pros": 0}) + "\n"
            + json.dumps({"aika": (nyt - timedelta(seconds=1)).isoformat(), "pros": 70}) + "\n")
        komennot = []
        v = ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=ajo(komennot),
                      litellm=lambda a, t, e: (True, "luokiteltu\nTodennettu k\u00e4yt\u00f6ss\u00e4: testiajo", {}))
        self.assertEqual(v, "claude-jono: 2026-11-03-02-y.md VALMIS")
        self.assertEqual(komennot, [])
        v = ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=ajo(komennot))
        self.assertIn("jono odottaa", v)
        self.assertEqual(komennot, [])
        self.assertFalse((self.repo / ajuri.JONO / "tulokset" / "2026-11-03-01-x.md").exists())

    def test_kayttorajavirhe_pysayttaa_kaistat_eika_uusi_silmukassa(self):
        self.lisaa_tehtava("2026-11-03-01-x.md", "tee")
        kutsut = []

        def raja(kom, **kw):
            kutsut.append(1)
            return subprocess.CompletedProcess(kom, 1, json.dumps({"subtype": "error_during_execution", "is_error": True,
                                                                     "result": "Claude usage limit reached"}), "")
        viestit = []
        v = ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=raja, laheta=viestit.append)
        self.assertIn("KAYTTORAJA", v)
        self.assertFalse((self.repo / ajuri.JONO / "tulokset" / "2026-11-03-01-x.md").exists())   # tehtava jaa jonoon
        self.assertTrue(any("kayttoraja" in m for m in viestit))
        for _ in range(5):   # taukon aikana ei yhtaan uutta Claude-kutsua
            v = ajuri.aja(self.repo, self.tmp, env=dict(self.ENV), suorita=raja)
            self.assertIn("jono odottaa", v)
        self.assertEqual(len(kutsut), 1)
        self.assertEqual(ajuri.aktiiviset_varaukset(self.tmp), [])

    def test_toistuva_rajaosuma_kirjataan_lopulta_epaonnistuneeksi(self):
        self.lisaa_tehtava("2026-11-03-01-x.md", "tee")

        def raja(kom, **kw):
            return subprocess.CompletedProcess(kom, 1, json.dumps({"subtype": "error", "is_error": True, "result": "rate limit"}), "")
        env = {**self.ENV, "CLAUDEJONO_RAJA_TAUKO_S": "60"}
        tulos = self.repo / ajuri.JONO / "tulokset" / "2026-11-03-01-x.md"
        for n in range(varaus.RAJA_YRITYKSIA):
            (self.tmp / varaus.RAJA_TILA).unlink(missing_ok=True)   # simuloi tauon kulumista
            ajuri.aja(self.repo, self.tmp, env=dict(env), suorita=raja)
            self.assertEqual(tulos.exists(), n == varaus.RAJA_YRITYKSIA - 1)
        self.assertIn("EPAONNISTUI", tulos.read_text())

    def test_suunnittelu_ajetaan_opuksella(self):
        komennot = []
        ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "1"}, suorita=ajo(komennot, '{"tehtavat": [], "tonylle": ""}'))
        self.assertEqual(komennot[0][komennot[0].index("--model") + 1], "opus")
        self.assertEqual(kulutus.lue(self.tmp)[0]["laji"], "suunnittelu")


class LiteLLM(unittest.TestCase):
    class Otsakkeet(dict):
        pass

    def vastaus(self, teksti="hei", syy="stop", kustannus="0.0003"):
        def laheta(url, avain, payload):
            self.pyynto = (url, avain, payload)
            return ({"choices": [{"message": {"content": teksti}, "finish_reason": syy}],
                     "usage": {"prompt_tokens": 11, "completion_tokens": 7}}, {"x-litellm-response-cost": kustannus})
        return laheta

    def test_onnistunut_kutsu_antaa_luvut_ja_ei_tyokaluja(self):
        env = {"CLAUDEJONO_LITELLM_KEY": "avain-testi", "CLAUDEJONO_LITELLM_URL": "http://litellm.test:4000/v1"}
        ok, teksti, luvut = litellm_ajo.aja("deepseek-flash", "Tiivista", env, self.vastaus())
        self.assertEqual((ok, teksti, luvut), (True, "hei", {"tokenit_in": 11, "tokenit_out": 7, "usd": 0.0003}))
        url, _avain, payload = self.pyynto
        self.assertEqual(url, "http://litellm.test:4000/v1/chat/completions")
        self.assertEqual(payload["model"], "deepseek-flash")
        self.assertNotIn("tools", payload)

    def test_virheet_ovat_tyyppeja_eika_vuoda_avainta(self):
        self.assertEqual(litellm_ajo.aja("a", "t", {})[:2], (False, "litellm_asetus: avainta ei ole asetettu"))
        env = {"CLAUDEJONO_LITELLM_KEY": "salainen-arvo", "CLAUDEJONO_LITELLM_URL": "http://litellm.test:4000/v1"}

        def http_virhe(*a):
            raise RuntimeError("litellm_http_429")
        ok, teksti, _ = litellm_ajo.aja("a", "t", env, http_virhe)
        self.assertEqual((ok, teksti), (False, "litellm_http_429"))
        ok, teksti, _ = litellm_ajo.aja("a", "t", env, self.vastaus(syy="length"))
        self.assertEqual((ok, teksti), (False, "litellm_vastaus_katkaistu"))
        ok, teksti, _ = litellm_ajo.aja("a", "t", env, self.vastaus(teksti="  "))
        self.assertEqual((ok, teksti), (False, "litellm_vastaus_tyhja"))
        self.assertNotIn("salainen-arvo", teksti)
        self.assertEqual(litellm_ajo.aja("a", "t", {**env, "CLAUDEJONO_LITELLM_URL": "file:///x"})[1], "litellm_asetus: osoite ei kelpaa")


class Aamukooste(Pohja):
    def test_koosteen_kulutusrivi_nayttaa_mallit_ja_varauksen(self):
        from claudejono import aamukooste
        nyt = datetime(2026, 11, 4, 8, 0, tzinfo=TZ)
        kulutus.kirjaa(self.tmp, "sonnet", "t", 1, "tehtava", True, 1.0, {"usd": 1.25}, nyt - timedelta(days=1, hours=2))
        kulutus.kirjaa(self.tmp, "openrouter:deepseek-flash", "t", 1, "tehtava", True, 1.0, {"usd": 0.002}, nyt - timedelta(days=1, hours=3))
        t = aamukooste.keraa(str(self.repo), str(self.tmp / "yojono"), nyt, hae=lambda url: [], yksikot=lambda: [])
        rivi = aamukooste.rivit(t)[6]
        self.assertIn("Mallikulutus eilen: ", rivi)
        self.assertIn("sonnet 1 ajoa 1.25 USD", rivi)
        self.assertIn("Tonyn varaus:", rivi)
        self.assertIn("T\u00e4ll\u00e4 viikolla", aamukooste.rivit(t)[0])


if __name__ == "__main__":
    unittest.main()
