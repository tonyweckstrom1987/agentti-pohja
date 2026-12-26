"""Varausmittarin testit: kalibrointi, viikkoarvio (ok/hidasta/pysayta), kayttorajavirheen tauko, ilmoitukset ja CLI."""
import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from claudejono import kulutus, varaus

TZ = kulutus.TZ
MA = datetime(2026, 12, 21, 10, 0, tzinfo=TZ)     # maanantai
TI = datetime(2026, 12, 22, 10, 0, tzinfo=TZ)
KE = datetime(2026, 12, 23, 12, 0, tzinfo=TZ)     # "nyt"
PE = datetime(2026, 12, 25, 12, 0, tzinfo=TZ)
ENV = {"CLAUDEJONO_KAISTOJA": "3"}


def aika(paiva, tunti):
    return datetime(2026, 12, paiva, tunti, 0, tzinfo=TZ)


class Pohja(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tila = tmp.name

    def kulutus(self, malli, usd, nyt):
        self.assertIsNotNone(kulutus.kirjaa(self.tila, malli, "t", 1, "ajo", True, 1.0, {"usd": usd}, nyt=nyt))

    def kalibroi(self, pros, nyt):
        self.assertTrue(varaus.kirjaa_kalibrointi(self.tila, pros, nyt))

    def kalibroitu_viikko(self, viikon_usd):
        """Ma 10 %, ti 20 % ja 2 USD valissa -> 5 % / USD; viikon kokonais-USD = viikon_usd."""
        self.kalibroi(10, MA)
        self.kalibroi(20, TI)
        self.kulutus("opus", 2.0, aika(21, 12))
        if viikon_usd > 2.0:
            self.kulutus("sonnet", viikon_usd - 2.0, aika(22, 15))


class OsuusProsentti(unittest.TestCase):
    def test_oletus_ja_virheelliset(self):
        self.assertEqual(varaus.osuus_pros({}), 60.0)
        self.assertEqual(varaus.osuus_pros({"CLAUDEJONO_AGENTTIEN_OSUUS_PROS": "abc"}), 60.0)
        self.assertEqual(varaus.osuus_pros({"CLAUDEJONO_AGENTTIEN_OSUUS_PROS": "nan"}), 60.0)
        self.assertEqual(varaus.osuus_pros({"CLAUDEJONO_AGENTTIEN_OSUUS_PROS": None}), 60.0)

    def test_arvo_ja_rajaus(self):
        self.assertEqual(varaus.osuus_pros({"CLAUDEJONO_AGENTTIEN_OSUUS_PROS": "45.5"}), 45.5)
        self.assertEqual(varaus.osuus_pros({"CLAUDEJONO_AGENTTIEN_OSUUS_PROS": "150"}), 100.0)
        self.assertEqual(varaus.osuus_pros({"CLAUDEJONO_AGENTTIEN_OSUUS_PROS": "-5"}), 0.0)


class Kalibrointi(Pohja):
    def test_kirjaa_ja_lukee(self):
        self.assertTrue(varaus.kirjaa_kalibrointi(self.tila, 42, MA))
        rivit = kulutus.lue(self.tila, tiedosto=varaus.KALIBROINTI)
        self.assertEqual(len(rivit), 1)
        self.assertEqual(rivit[0]["pros"], 42)
        self.assertEqual(rivit[0]["_aika"], MA)

    def test_rajat_ovat_sallittuja(self):
        self.assertTrue(varaus.kirjaa_kalibrointi(self.tila, 0, MA))
        self.assertTrue(varaus.kirjaa_kalibrointi(self.tila, 100, TI))
        self.assertTrue(varaus.kirjaa_kalibrointi(self.tila, 12.5, KE))

    def test_virheelliset_hylataan_eika_kirjata(self):
        for huono in (-1, 100.1, 101, True, False, "5", None, [5]):
            with self.subTest(huono=huono):
                self.assertFalse(varaus.kirjaa_kalibrointi(self.tila, huono, MA))
        self.assertEqual(kulutus.lue(self.tila, tiedosto=varaus.KALIBROINTI), [])

    def test_kirjoitusvirhe_palauttaa_false(self):
        self.assertFalse(varaus.kirjaa_kalibrointi(str(Path(self.tila) / "ei" / "ole"), 10, MA))

    def test_ika_tunteina(self):
        self.assertIsNone(varaus.kalibrointi_aikaisin(self.tila, KE))
        self.kalibroi(10, MA)
        self.kalibroi(20, TI)
        self.assertEqual(varaus.kalibrointi_aikaisin(self.tila, KE), 26.0)


class Arvio(Pohja):
    def test_ei_kalibrointia(self):
        a = varaus.arvio(self.tila, ENV, KE)
        self.assertEqual(a["tila"], "ei_kalibroitu")
        self.assertIsNone(a["agentit_pros"])
        self.assertEqual(a["kaistoja"], 3)
        self.assertEqual(a["osuus"], 60.0)

    def test_ok(self):
        self.kalibroitu_viikko(2.0)
        a = varaus.arvio(self.tila, ENV, KE)
        self.assertEqual((a["tila"], a["agentit_pros"], a["kaistoja"]), ("ok", 10.0, 3))

    def test_hidasta_80_prosentista_rajoittaa_yhteen_kaistaan(self):
        self.kalibroitu_viikko(10.0)    # 5 %/USD * 10 USD = 50 % >= 48 %
        a = varaus.arvio(self.tila, ENV, KE)
        self.assertEqual((a["tila"], a["agentit_pros"], a["kaistoja"]), ("hidasta", 50.0, 1))

    def test_hidastus_ei_nosta_kaistamaaraa_yli_asetuksen(self):
        self.kalibroitu_viikko(10.0)
        self.assertEqual(varaus.arvio(self.tila, {}, KE)["kaistoja"], 1)

    def test_pysayta_kun_osuus_tayttyy(self):
        self.kalibroitu_viikko(12.0)    # 60 % >= raja 60 %
        a = varaus.arvio(self.tila, ENV, KE)
        self.assertEqual((a["tila"], a["agentit_pros"], a["kaistoja"]), ("pysayta", 60.0, 0))

    def test_oma_raja_asetuksesta(self):
        self.kalibroitu_viikko(2.0)     # 10 % >= raja 10 %
        a = varaus.arvio(self.tila, {**ENV, "CLAUDEJONO_AGENTTIEN_OSUUS_PROS": "10"}, KE)
        self.assertEqual((a["tila"], a["kaistoja"]), ("pysayta", 0))

    def test_openrouter_ei_lasketa_claude_kayttoon(self):
        self.kalibroitu_viikko(2.0)
        self.kulutus("openrouter:halpa", 50.0, aika(22, 15))
        a = varaus.arvio(self.tila, ENV, KE)
        self.assertEqual((a["tila"], a["agentit_pros"]), ("ok", 10.0))

    def test_tuore_kokonaisluku_pysayttaa(self):
        self.kalibroi(95, aika(23, 8))
        a = varaus.arvio(self.tila, ENV, KE)
        self.assertEqual((a["tila"], a["kaistoja"]), ("pysayta", 0))
        self.assertIn("95", a["syy"])

    def test_tasan_90_pysayttaa_mutta_89_ei(self):
        self.kalibroi(89.9, aika(23, 8))
        self.assertNotEqual(varaus.arvio(self.tila, ENV, KE)["tila"], "pysayta")
        self.kalibroi(90, aika(23, 9))
        self.assertEqual(varaus.arvio(self.tila, ENV, KE)["tila"], "pysayta")

    def test_vanha_ilmoitus_ei_pysayta(self):
        self.kalibroi(95, MA)      # yli 36 h vanha
        self.assertEqual(varaus.arvio(self.tila, ENV, KE)["tila"], "ei_kalibroitu")

    def test_edellisen_viikon_ilmoitus_ei_pysayta(self):
        self.kalibroi(95, aika(20, 23))      # sunnuntai, alle 36 h mutta ennen viikon alkua
        self.assertEqual(varaus.arvio(self.tila, ENV, aika(21, 8))["tila"], "ei_kalibroitu")

    def test_viikon_yli_ei_verrata(self):
        self.kalibroi(10, aika(20, 20))
        self.kalibroi(50, MA)
        self.kulutus("opus", 5.0, aika(21, 1))
        # parit eri viikoilla -> suhdetta ei muodostu
        self.assertEqual(varaus.arvio(self.tila, ENV, KE)["tila"], "ei_kalibroitu")

    def test_liian_pieni_usd_ohitetaan(self):
        self.kalibroi(10, MA)
        self.kalibroi(20, TI)
        self.kulutus("opus", 0.4, aika(21, 12))
        self.assertEqual(varaus.arvio(self.tila, ENV, KE)["tila"], "ei_kalibroitu")

    def test_prosentti_ei_noussut_ohitetaan(self):
        self.kalibroi(20, MA)
        self.kalibroi(20, TI)
        self.kulutus("opus", 2.0, aika(21, 12))
        self.assertEqual(varaus.arvio(self.tila, ENV, KE)["tila"], "ei_kalibroitu")

    def test_usean_parin_suhde_summataan(self):
        self.kalibroi(10, MA)
        self.kalibroi(20, TI)           # +10 % / 2 USD
        self.kalibroi(40, aika(23, 8))  # +20 % / 2 USD
        self.kulutus("opus", 2.0, aika(21, 12))
        self.kulutus("opus", 2.0, aika(22, 12))
        # (10 + 20) / (2 + 2) = 7.5 %/USD, viikon 4 USD -> 30 %
        a = varaus.arvio(self.tila, ENV, KE)
        self.assertEqual((a["tila"], a["agentit_pros"]), ("ok", 30.0))


class RajaTauko(Pohja):
    def test_tauko_oletus_ja_alaraja(self):
        self.assertEqual(varaus.raja_tauko_s({}), 3600)
        self.assertEqual(varaus.raja_tauko_s({"CLAUDEJONO_RAJA_TAUKO_S": "900"}), 900)
        self.assertEqual(varaus.raja_tauko_s({"CLAUDEJONO_RAJA_TAUKO_S": "10"}), 60)
        self.assertEqual(varaus.raja_tauko_s({"CLAUDEJONO_RAJA_TAUKO_S": "x"}), 3600)
        self.assertEqual(varaus.raja_tauko_s({"CLAUDEJONO_RAJA_TAUKO_S": None}), 3600)

    def test_ei_taukoa_ilman_tiedostoa(self):
        self.assertEqual(varaus.raja_tauolla(self.tila, 1000), 0)

    def test_tauko_kuluu_loppuun(self):
        self.assertEqual(varaus.kirjaa_raja(self.tila, 1, "t1", ENV, nyt_s=1000), (3600, 1))
        self.assertEqual(varaus.raja_tauolla(self.tila, 1000), 3600)
        self.assertEqual(varaus.raja_tauolla(self.tila, 2000), 2600)
        self.assertEqual(varaus.raja_tauolla(self.tila, 4600), 0)
        self.assertEqual(varaus.raja_tauolla(self.tila, 9999), 0)

    def test_rikkinainen_tilatiedosto_ei_tauota(self):
        (Path(self.tila) / varaus.RAJA_TILA).write_text("{rikki", encoding="utf-8")
        self.assertEqual(varaus.raja_tauolla(self.tila, 1000), 0)
        (Path(self.tila) / varaus.RAJA_TILA).write_text(json.dumps({"kaista": 1}), encoding="utf-8")
        self.assertEqual(varaus.raja_tauolla(self.tila, 1000), 0)

    def test_yritykset_kasvavat_tehtavittain(self):
        env = {"CLAUDEJONO_RAJA_TAUKO_S": "120"}
        self.assertEqual(varaus.kirjaa_raja(self.tila, 1, "a", env, nyt_s=0), (120, 1))
        self.assertEqual(varaus.kirjaa_raja(self.tila, 1, "a", env, nyt_s=0), (120, 2))
        self.assertEqual(varaus.kirjaa_raja(self.tila, 2, "b", env, nyt_s=0), (120, 1))
        self.assertEqual(varaus.kirjaa_raja(self.tila, 1, "a", env, nyt_s=0), (120, 3))
        self.assertEqual(varaus.raja_yrityksia(self.tila, "a"), 3)
        self.assertEqual(varaus.raja_yrityksia(self.tila, "b"), 1)
        self.assertEqual(varaus.raja_yrityksia(self.tila, "c"), 0)

    def test_yrityslaskuri_toipuu_rikkinaisesta_tiedostosta(self):
        for sisalto in ("{rikki", "[1, 2]"):
            with self.subTest(sisalto=sisalto):
                (Path(self.tila) / varaus.RAJA_YRITYKSET).write_text(sisalto, encoding="utf-8")
                self.assertEqual(varaus.raja_yrityksia(self.tila, "a"), 0)
                self.assertEqual(varaus.kirjaa_raja(self.tila, 1, "a", {}, nyt_s=0)[1], 1)

    def test_tila_ja_kaista_tallentuvat(self):
        varaus.kirjaa_raja(self.tila, 2, "tehtava-x", {}, nyt_s=500)
        d = json.loads((Path(self.tila) / varaus.RAJA_TILA).read_text(encoding="utf-8"))
        self.assertEqual((d["asti"], d["kaista"], d["tehtava"]), (4100, 2, "tehtava-x"))

    def test_kirjoitusvirhe_ei_kaada(self):
        puuttuva = str(Path(self.tila) / "ei" / "ole")
        self.assertEqual(varaus.kirjaa_raja(puuttuva, 1, "a", {}, nyt_s=0), (3600, 1))
        self.assertEqual(varaus.raja_tauolla(puuttuva, 0), 0)
        self.assertEqual(varaus.raja_yrityksia(puuttuva, "a"), 0)


class ClaudeEstetty(Pohja):
    def test_vapaa_ilman_kalibrointia(self):
        self.assertIsNone(varaus.claude_estetty(self.tila, ENV, 1, KE, nyt_s=0))
        self.assertIsNone(varaus.claude_estetty(self.tila, ENV, 3, KE, nyt_s=0))

    def test_kaista_yli_asetuksen_estetty(self):
        syy = varaus.claude_estetty(self.tila, {"CLAUDEJONO_KAISTOJA": "1"}, 2, KE, nyt_s=0)
        self.assertIn("ei_kalibroitu", syy)

    def test_rajavirhetauko_estaa_kaikki(self):
        varaus.kirjaa_raja(self.tila, 1, "t", ENV, nyt_s=1000)
        for kaista in (1, 2, 3):
            self.assertIn("kayttorajavirhe", varaus.claude_estetty(self.tila, ENV, kaista, KE, nyt_s=1500))
        self.assertIsNone(varaus.claude_estetty(self.tila, ENV, 1, KE, nyt_s=5000))

    def test_hidastus_sallii_vain_ensimmaisen_kaistan(self):
        self.kalibroitu_viikko(10.0)
        self.assertIsNone(varaus.claude_estetty(self.tila, ENV, 1, KE, nyt_s=0))
        syy = varaus.claude_estetty(self.tila, ENV, 2, KE, nyt_s=0)
        self.assertIn("hidasta", syy)
        self.assertIn("sallittuja Claude-kaistoja 1", syy)

    def test_pysayta_estaa_kaikki(self):
        self.kalibroitu_viikko(12.0)
        for kaista in (1, 2, 3):
            self.assertIn("pysayta", varaus.claude_estetty(self.tila, ENV, kaista, KE, nyt_s=0))


class IlmoitaMuutos(Pohja):
    def arvio(self, tila):
        return {"tila": tila, "syy": "syy-teksti"}

    def test_ok_tilasta_ei_ilmoiteta(self):
        viestit = []
        self.assertFalse(varaus.ilmoita_muutos(self.tila, self.arvio("ok"), viestit.append, nyt_s=1))
        self.assertFalse(varaus.ilmoita_muutos(self.tila, self.arvio("ei_kalibroitu"), viestit.append, nyt_s=1))
        self.assertEqual(viestit, [])

    def test_ilmoittaa_vain_tilan_vaihtuessa(self):
        viestit = []
        self.assertTrue(varaus.ilmoita_muutos(self.tila, self.arvio("hidasta"), viestit.append, nyt_s=1))
        self.assertFalse(varaus.ilmoita_muutos(self.tila, self.arvio("hidasta"), viestit.append, nyt_s=2))
        self.assertEqual(len(viestit), 1)
        self.assertIn("hidasta", viestit[0])
        self.assertIn("syy-teksti", viestit[0])
        self.assertIn("claudejono.varaus kalibroi", viestit[0])

    def test_hidastuksesta_pysaytykseen_ilmoitetaan_uudelleen(self):
        viestit = []
        varaus.ilmoita_muutos(self.tila, self.arvio("hidasta"), viestit.append, nyt_s=1)
        self.assertTrue(varaus.ilmoita_muutos(self.tila, self.arvio("pysayta"), viestit.append, nyt_s=2))
        self.assertIn("pysayta", viestit[-1])

    def test_paluu_normaaliksi_ilmoitetaan(self):
        viestit = []
        varaus.ilmoita_muutos(self.tila, self.arvio("pysayta"), viestit.append, nyt_s=1)
        self.assertTrue(varaus.ilmoita_muutos(self.tila, self.arvio("ok"), viestit.append, nyt_s=2))
        self.assertIn("normaaliksi", viestit[-1])
        self.assertFalse(varaus.ilmoita_muutos(self.tila, self.arvio("ok"), viestit.append, nyt_s=3))

    def test_ilman_laheta_funktiota_ei_tallenneta_tilaa(self):
        self.assertFalse(varaus.ilmoita_muutos(self.tila, self.arvio("pysayta"), None, nyt_s=1))
        self.assertFalse((Path(self.tila) / varaus.ILMOITETTU).exists())
        viestit = []
        self.assertTrue(varaus.ilmoita_muutos(self.tila, self.arvio("pysayta"), viestit.append, nyt_s=2))


class AamukoosteOsa(Pohja):
    def test_ilman_kalibrointia_kysyy_lukua(self):
        rivi, kysymys = varaus.aamukooste_osa(self.tila, ENV, KE)
        self.assertIn("arvio puuttuu", rivi)
        self.assertIn("60", rivi)
        self.assertIn("claudejono.varaus kalibroi", kysymys)

    def test_tuore_kalibrointi_ei_kysy(self):
        self.kalibroitu_viikko(2.0)
        rivi, kysymys = varaus.aamukooste_osa(self.tila, ENV, KE)
        self.assertEqual(rivi, "Tonyn varaus: agentit 10 % / 60 % (ok)")
        self.assertIsNone(kysymys)

    def test_yli_48h_vanha_kalibrointi_kysyy_uudelleen(self):
        self.kalibroitu_viikko(2.0)
        rivi, kysymys = varaus.aamukooste_osa(self.tila, ENV, PE)    # viimeisin ilmoitus ti 10:00 -> 74 h
        self.assertIn("(ok)", rivi)
        self.assertIsNotNone(kysymys)


class Cli(Pohja):
    def aja(self, *argv):
        ulos, virhe = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(ulos), contextlib.redirect_stderr(virhe):
            try:
                koodi = varaus.main(list(argv))
            except SystemExit as e:
                koodi = e.code
        return koodi, ulos.getvalue(), virhe.getvalue()

    def test_kalibroi_kirjaa_luvun(self):
        koodi, ulos, _ = self.aja("kalibroi", "42", "--tila", self.tila)
        self.assertEqual(koodi, 0)
        self.assertIn("kirjattu 42 %", ulos)
        self.assertEqual([r["pros"] for r in kulutus.lue(self.tila, tiedosto=varaus.KALIBROINTI)], [42.0])

    def test_kalibroi_ilman_lukua_tai_virheellisella_luvulla(self):
        for argv in (("kalibroi",), ("kalibroi", "150")):
            with self.subTest(argv=argv):
                koodi, ulos, virhe = self.aja(*argv, "--tila", self.tila)
                self.assertEqual(koodi, 2)
                self.assertEqual(ulos, "")
                self.assertIn("0..100", virhe)
        self.assertEqual(kulutus.lue(self.tila, tiedosto=varaus.KALIBROINTI), [])

    def test_tila_tulostaa_jsonin(self):
        koodi, ulos, _ = self.aja("tila", "--tila", self.tila)
        self.assertEqual(koodi, 0)
        d = json.loads(ulos)
        self.assertEqual(d["tila"], "ei_kalibroitu")
        self.assertIsNone(d["agentit_pros"])

    def test_tuntematon_komento_hylataan(self):
        koodi, _, _ = self.aja("poista", "--tila", self.tila)
        self.assertEqual(koodi, 2)


if __name__ == "__main__":
    unittest.main()
