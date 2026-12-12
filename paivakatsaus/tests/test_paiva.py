"""Paiva yhteen paikkaan: config.paiva() ja sen kaytto kaikissa moduuleissa (run, send, llm, proposals, collectors, profiili, render).
Paiva lasketaan config.PAIVA_TZ (Europe/Helsinki) mukaan jarjestelman aikavyohykkeesta (TZ) riippumatta.
Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import contextlib
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ymparisto import HYVA, Mock, Ymparisto, llm_vastaus  # noqa: E402
import collectors  # noqa: E402
import config  # noqa: E402
import llm  # noqa: E402
import profiili  # noqa: E402
import proposals  # noqa: E402
import render  # noqa: E402
import send  # noqa: E402

UTC = timezone.utc
TZ_LISTA = ("UTC", "America/New_York", "Asia/Tokyo", "Europe/Helsinki", "Pacific/Auckland")


@contextlib.contextmanager
def jarjestelman_tz(nimi):
    """Asettaa prosessin aikavyohykkeen (TZ) vain testin ajaksi."""
    vanha = os.environ.get("TZ")
    os.environ["TZ"] = nimi
    time.tzset()
    try:
        yield
    finally:
        if vanha is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = vanha
        time.tzset()


def utc(*a):
    return datetime(*a, tzinfo=UTC)


class ConfigPaivaTesti(unittest.TestCase):
    def test_vakio(self):
        self.assertEqual(config.PAIVA_TZ, "Europe/Helsinki")

    def test_talvi_utc_2330_ja_0030(self):
        # talvella Helsinki = UTC+2: 23:30Z = 01:30 seuraava paiva, 00:30Z = 02:30 sama paiva
        self.assertEqual(config.paiva(utc(2027, 1, 14, 23, 30)), date(2027, 1, 15))
        self.assertEqual(config.paiva(utc(2027, 1, 15, 0, 30)), date(2027, 1, 15))

    def test_kesa_utc_2330_ja_0030(self):
        # kesalla Helsinki = UTC+3
        self.assertEqual(config.paiva(utc(2026, 7, 14, 23, 30)), date(2026, 7, 15))
        self.assertEqual(config.paiva(utc(2026, 7, 15, 0, 30)), date(2026, 7, 15))

    def test_paivan_raja_talvella_ja_kesalla(self):
        self.assertEqual(config.paiva(utc(2027, 1, 14, 21, 59)), date(2027, 1, 14))      # 23:59 paikallista
        self.assertEqual(config.paiva(utc(2027, 1, 14, 22, 0)), date(2027, 1, 15))       # 00:00 paikallista
        self.assertEqual(config.paiva(utc(2026, 7, 14, 20, 59)), date(2026, 7, 14))      # 23:59 paikallista
        self.assertEqual(config.paiva(utc(2026, 7, 14, 21, 0)), date(2026, 7, 15))       # 00:00 paikallista

    def test_dst_vaihteet_2026(self):
        # kevat: siirtyminen EET -> EEST su 29.3.2026 klo 03:00 (01:00Z)
        self.assertEqual(config.paiva(utc(2026, 3, 28, 21, 59)), date(2026, 3, 28))
        self.assertEqual(config.paiva(utc(2026, 3, 28, 22, 0)), date(2026, 3, 29))
        self.assertEqual(config.paiva(utc(2026, 3, 29, 20, 59)), date(2026, 3, 29))     # nyt UTC+3
        self.assertEqual(config.paiva(utc(2026, 3, 29, 21, 0)), date(2026, 3, 30))
        # syksy: siirtyminen EEST -> EET su 25.10.2026 klo 04:00 (01:00Z)
        self.assertEqual(config.paiva(utc(2026, 10, 24, 20, 59)), date(2026, 10, 24))
        self.assertEqual(config.paiva(utc(2026, 10, 24, 21, 0)), date(2026, 10, 25))
        self.assertEqual(config.paiva(utc(2026, 10, 25, 21, 59)), date(2026, 10, 25))   # nyt UTC+2
        self.assertEqual(config.paiva(utc(2026, 10, 25, 22, 0)), date(2026, 10, 26))

    def test_ei_riipu_jarjestelman_aikavyohykkeesta(self):
        hetket = [utc(2026, 10, 14, 22, 30), utc(2027, 1, 14, 23, 30), utc(2026, 7, 15, 0, 30), utc(2026, 3, 28, 22, 0)]
        odotettu = [config.paiva(h) for h in hetket]
        self.assertEqual(odotettu, [date(2026, 10, 15), date(2027, 1, 15), date(2026, 7, 15), date(2026, 3, 29)])
        for tz in TZ_LISTA:
            with jarjestelman_tz(tz):
                self.assertEqual([config.paiva(h) for h in hetket], odotettu, msg=tz)

    def test_oletus_nyt_ei_riipu_tz_ymparistomuuttujasta(self):
        for tz in TZ_LISTA:
            with jarjestelman_tz(tz):
                self.assertEqual(config.paiva(), datetime.now(ZoneInfo(config.PAIVA_TZ)).date(), msg=tz)

    def test_toisen_aikavyohykkeen_aware_arvo(self):
        tokio = datetime(2027, 1, 15, 6, 30, tzinfo=ZoneInfo("Asia/Tokyo"))               # = 21:30Z 14.1.
        self.assertEqual(config.paiva(tokio), date(2027, 1, 14))
        new_york = datetime(2027, 1, 14, 17, 30, tzinfo=ZoneInfo("America/New_York"))     # = 22:30Z -> Helsinki 00:30 15.1.
        self.assertEqual(config.paiva(new_york), date(2027, 1, 15))

    def test_naivi_aika_hylataan(self):
        with self.assertRaises(ValueError):
            config.paiva(datetime(2027, 1, 14, 12, 0))

    def test_palauttaa_date_olion(self):
        t = config.paiva(utc(2026, 10, 14, 5))
        self.assertIs(type(t), date)

    def test_lahdekoodissa_ei_kayteta_jarjestelman_aikaa_paivaan(self):
        for nimi in ("run.py", "send.py", "llm.py", "proposals.py", "collectors.py", "profiili.py", "render.py"):
            lahde = (Path(__file__).resolve().parent.parent / nimi).read_text(encoding="utf-8")
            self.assertNotIn(".astimezone()", lahde, msg=nimi)                              # ilman argumenttia = jarjestelman tz
            self.assertNotIn("date.today()", lahde, msg=nimi)
            self.assertNotIn("datetime.now()", lahde, msg=nimi)
            self.assertNotIn("datetime.today()", lahde, msg=nimi)
            self.assertNotIn("fromtimestamp(os.stat(polku).st_mtime, timezone.utc).date()", lahde, msg=nimi)


class RunPaivaTesti(Ymparisto, unittest.TestCase):
    """Koko ketju: otsikko, lukko, kirjanpito ja ehdotustiedostot kayttavat samaa (paikallista) paivaa."""
    RAJA = utc(2026, 10, 14, 22, 30)                    # UTC ke 14.10. 22:30 = Helsinki to 15.10. 01:30

    def uusi_tila(self):
        self.tearDown()
        self.setUp()

    def aja_raja(self):
        self.normaali_data()
        koodi = self.ajo(laheta=True, nyt=self.RAJA)
        return koodi

    def tarkista(self):
        self.assertEqual(self.lukot(), ["2026-10-15.sent"])
        self.assertEqual(json.loads((self.arkisto / "kulu.json").read_text(encoding="utf-8"))["paiva"], "2026-10-15")
        self.assertEqual(sorted(p.name for p in self.ehd.glob("PENDING-*.md")), ["PENDING-2026-10-15-1.md", "PENDING-2026-10-15-2.md"])
        teksti = self.tg.kutsut[0][1]["text"]
        self.assertTrue(teksti.startswith("Paivakatsaus to 15.10.2026\n"), msg=teksti[:40])
        self.assertTrue(self.loki_teksti().startswith("2026-10-15T01:30:00+03:00 "), msg=self.loki_teksti()[:40])

    def test_kaikki_samaa_paivaa_riippumatta_jarjestelman_tz_stailta(self):
        for tz in TZ_LISTA:
            with self.subTest(tz=tz):
                self.uusi_tila()
                with jarjestelman_tz(tz):
                    self.assertEqual(self.aja_raja(), 0)
                    self.tarkista()

    def test_talvi_raja(self):
        self.normaali_data()
        self.assertEqual(self.ajo(laheta=True, nyt=utc(2027, 1, 14, 22, 30)), 0)              # 00:30 Helsinki 15.1.2027
        self.assertEqual(self.lukot(), ["2027-01-15.sent"])
        self.assertTrue(self.tg.kutsut[0][1]["text"].startswith("Paivakatsaus pe 15.01.2027\n"))

    def test_toinen_ajo_samana_paikallisena_paivana_estyy_vaikka_utc_paiva_vaihtuu(self):
        self.normaali_data()
        self.assertEqual(self.ajo(laheta=True, nyt=utc(2026, 10, 14, 22, 30)), 0)             # 01:30 paikallista
        mallikutsut = len(self.llm.kutsut)
        self.assertEqual(self.ajo(laheta=True, nyt=utc(2026, 10, 15, 4, 30), llm=self.llm, tg=self.tg), 0)   # 07:30 paikallista, sama paiva
        self.assertEqual(len(self.llm.kutsut), mallikutsut)                                    # lukko esti ennen mallikutsua
        self.assertEqual(len(self.tg.kutsut), 1)

    def test_kutsuraja_ja_lukko_nollautuvat_samalla_hetkella(self):
        self.normaali_data()
        self.ajo(laheta=True, nyt=utc(2026, 10, 14, 20, 59))                                   # 23:59 paikallista 14.10.
        self.assertEqual(json.loads((self.arkisto / "kulu.json").read_text(encoding="utf-8"))["paiva_kutsut"], 1)
        self.assertEqual(self.lukot(), ["2026-10-14.sent"])
        self.ajo(laheta=True, nyt=utc(2026, 10, 14, 21, 0), llm=Mock(fn=lambda n: llm_vastaus()), tg=Mock(fn=lambda n: {"ok": True}))   # 00:00 paikallista 15.10.
        kulu = json.loads((self.arkisto / "kulu.json").read_text(encoding="utf-8"))
        self.assertEqual((kulu["paiva"], kulu["paiva_kutsut"]), ("2026-10-15", 1))             # laskuri nollautui, uusi lukko
        self.assertEqual(self.lukot(), ["2026-10-14.sent", "2026-10-15.sent"])


class LlmPaivaTesti(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kulu = Path(self.tmp.name) / "kulu.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_kirjanpidon_paiva_ja_kuukausi_paikallisesta_ajasta(self):
        k = llm.lue_kulu(self.kulu, utc(2026, 9, 30, 21, 30))                                  # 00:30 Helsinki 1.10.
        self.assertEqual((k["paiva"], k["kuukausi"]), ("2026-10-01", "2026-10"))
        k = llm.lue_kulu(self.kulu, utc(2026, 10, 31, 21, 59))                                 # 23:59 Helsinki (EET) 31.10.
        self.assertEqual((k["paiva"], k["kuukausi"]), ("2026-10-31", "2026-10"))
        k = llm.lue_kulu(self.kulu, utc(2026, 10, 31, 22, 0))                                  # 00:00 Helsinki 1.11.
        self.assertEqual((k["paiva"], k["kuukausi"]), ("2026-11-01", "2026-11"))

    def test_kirjanpito_nollautuu_paikallisessa_keskiyossa(self):
        self.kulu.write_text(json.dumps({"paiva": "2026-10-14", "paiva_kutsut": 3, "paiva_usd": 0.04, "paiva_epaonnistuneet": 0,
                                         "kuukausi": "2026-10", "kuukausi_usd": 0.5}), encoding="utf-8")
        ennen = llm.lue_kulu(self.kulu, utc(2026, 10, 14, 20, 59))                              # 23:59 paikallista
        self.assertEqual((ennen["paiva_kutsut"], ennen["paiva_usd"]), (3, 0.04))
        jalkeen = llm.lue_kulu(self.kulu, utc(2026, 10, 14, 21, 0))                             # 00:00 paikallista
        self.assertEqual((jalkeen["paiva"], jalkeen["paiva_kutsut"], jalkeen["paiva_usd"]), ("2026-10-15", 0, 0.0))
        self.assertEqual(jalkeen["kuukausi_usd"], 0.5)

    def test_render_lue_tila_valittaa_ajan_paikalliseen_paivaan(self):
        self.kulu.write_text(json.dumps({"paiva": "2026-10-14", "paiva_kutsut": 2, "paiva_usd": 0.01, "kuukausi": "2026-10", "kuukausi_usd": 0.2}),
                             encoding="utf-8")
        self.assertEqual(render.lue_tila(self.kulu, utc(2026, 10, 14, 20, 59))["paiva_kutsut"], 2)
        self.assertEqual(render.lue_tila(self.kulu, utc(2026, 10, 14, 22, 30))["paiva_kutsut"], 0)

    def test_eri_jarjestelman_tz_ei_vaikuta(self):
        for tz in TZ_LISTA:
            with jarjestelman_tz(tz):
                k = llm.lue_kulu(self.kulu, utc(2026, 9, 30, 21, 30))
                self.assertEqual(k["paiva"], "2026-10-01", msg=tz)


class SendPaivaTesti(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.arkisto = Path(self.tmp.name)
        self.sleep = mock.patch.object(send.time, "sleep")
        self.sleep.start()

    def tearDown(self):
        self.sleep.stop()
        self.tmp.cleanup()

    ENV = {"TELEGRAM_TOKEN": "1:T", "TELEGRAM_CHAT_ID": "42", "PROFIILI_POLKU": "/opt/agentscope/paivakatsaus/profiili/p.md",
           "LLM_BASE_URL": "http://x.test/v1", "LLM_API_KEY": "k"}

    def test_lukko_paikallisen_paivan_mukaan(self):
        for tz in TZ_LISTA:
            with self.subTest(tz=tz), jarjestelman_tz(tz):
                for p in self.arkisto.glob("*.sent"):
                    p.write_text("", encoding="utf-8")
                    p.rename(p.with_suffix(".bak"))
                send.laheta("viesti", env=self.ENV, http=lambda u, r: {"ok": True}, arkisto=self.arkisto, nyt=utc(2026, 10, 14, 22, 30))
                self.assertTrue((self.arkisto / "2026-10-15.sent").exists(), msg=tz)
                self.assertFalse((self.arkisto / "2026-10-14.sent").exists(), msg=tz)
                (self.arkisto / "2026-10-15.sent").rename(self.arkisto / f"vanha-{tz.replace('/', '_')}.bak")

    def test_onko_lahetetty_samalla_paivalla_kuin_lukko(self):
        (self.arkisto / "2026-10-15.sent").write_text("x", encoding="utf-8")
        self.assertTrue(send.onko_lahetetty(self.arkisto, utc(2026, 10, 14, 22, 30)))
        self.assertFalse(send.onko_lahetetty(self.arkisto, utc(2026, 10, 14, 20, 59)))


class ProposalsPaivaTesti(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ehd = Path(self.tmp.name) / "ehdotukset"
        self.ehd.mkdir()
        self.paikka = mock.patch.object(config, "SALLITUT_POLUT", [str(self.ehd)])
        self.paikka.start()

    def tearDown(self):
        self.paikka.stop()
        self.tmp.cleanup()

    def tila(self, nimi):
        return next(r[6:] for r in (self.ehd / nimi).read_text(encoding="utf-8").splitlines() if r.startswith("tila: "))

    def test_tiedoston_paiva_on_paikallinen(self):
        for tz in TZ_LISTA:
            with self.subTest(tz=tz), jarjestelman_tz(tz):
                tmp = Path(self.tmp.name) / ("e-" + tz.replace("/", "_"))
                tmp.mkdir()
                with mock.patch.object(config, "SALLITUT_POLUT", [str(tmp)]):
                    luodut = proposals.luo_ehdotukset(["Tee X"], nyt=utc(2026, 10, 14, 22, 30), hakemisto=tmp)
                self.assertEqual(luodut[0]["nimi"], "PENDING-2026-10-15-1.md", msg=tz)

    def test_vanheneminen_paikallisina_paivina(self):
        proposals.luo_ehdotukset(["Vanha"], nyt=utc(2026, 10, 1, 20, 30), hakemisto=self.ehd)   # 23:30 paikallista 1.10.
        self.assertEqual(sorted(p.name for p in self.ehd.glob("PENDING-*.md")), ["PENDING-2026-10-01-1.md"])
        self.assertEqual(proposals.vanhenna(utc(2026, 10, 8, 20, 59), self.ehd), [])            # 23:59 paikallista 8.10. -> 7 pv
        self.assertEqual(proposals.vanhenna(utc(2026, 10, 8, 21, 0), self.ehd), [1])            # 00:00 paikallista 9.10. -> 8 pv
        self.assertEqual(self.tila("PENDING-2026-10-01-1.md"), "EXPIRED")

    def test_suunnittelu_ja_luonti_samat_numerot_ja_nimet_rajalla(self):
        suunnitelma = proposals.suunnittele(["A", "B"], nyt=utc(2026, 10, 14, 22, 30), hakemisto=self.ehd)
        luodut = proposals.luo_ehdotukset(["A", "B"], nyt=utc(2026, 10, 14, 22, 30), hakemisto=self.ehd)
        self.assertEqual([e["nimi"] for e in suunnitelma], [e["nimi"] for e in luodut])
        self.assertEqual([e["nimi"] for e in luodut], ["PENDING-2026-10-15-1.md", "PENDING-2026-10-15-2.md"])


class CollectorsPaivaTesti(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.r = Path(self.tmp.name)
        self.ideat, self.out = self.r / "ideat", self.r / "out"
        self.ideat.mkdir()
        self.out.mkdir()
        self.paikka = mock.patch.object(config, "SALLITUT_POLUT", [str(self.ideat), str(self.out)])
        self.paikka.start()

    def tearDown(self):
        self.paikka.stop()
        self.tmp.cleanup()

    def test_muokkausaika_tulkitaan_paikallisena_paivana(self):
        p = self.ideat / "muistio.md"
        p.write_text("MUISTIO", encoding="utf-8")
        mtime = utc(2026, 10, 8, 22, 30).timestamp()                     # UTC 8.10. 22:30 = paikallisesti 9.10. 01:30
        os.utime(p, (mtime, mtime))
        for tz in TZ_LISTA:
            with self.subTest(tz=tz), jarjestelman_tz(tz):
                t = collectors.keraa_ideat(self.ideat, date(2026, 10, 15))      # ikkuna 9.-15.10.: tiedosto mukana vain paikallisella paivalla
                self.assertEqual(t["tila"], "ok", msg=tz)
                self.assertIn("MUISTIO", t["teksti"])
                t = collectors.keraa_ideat(self.ideat, date(2026, 10, 14))      # ikkuna 8.-14.10.: myos mukana
                self.assertEqual(t["tila"], "ok", msg=tz)
        p2 = self.ideat / "muistio2.md"
        p2.write_text("MUISTIO2", encoding="utf-8")
        m2 = utc(2026, 10, 14, 22, 30).timestamp()                        # paikallisesti 15.10.
        os.utime(p2, (m2, m2))
        self.assertNotIn("MUISTIO2", collectors.keraa_ideat(self.ideat, date(2026, 10, 14))["teksti"])   # tulevaisuutta
        self.assertIn("MUISTIO2", collectors.keraa_ideat(self.ideat, date(2026, 10, 15))["teksti"])

    def test_oletus_tanaan_on_config_paiva(self):
        (self.ideat / "2026-10-12-1200.md").write_text("IDEA", encoding="utf-8")
        with mock.patch.object(config, "paiva", return_value=date(2026, 10, 14)) as m:
            self.assertEqual(collectors.keraa_ideat(self.ideat)["tila"], "ok")
            m.assert_called()
        with mock.patch.object(config, "paiva", return_value=date(2026, 12, 14)):
            self.assertEqual(collectors.keraa_ideat(self.ideat)["tila"], "tyhja")
        (self.out / "2026").mkdir()
        (self.out / "2026" / "2026-10.md").write_text("## 2026-10-12\n\n- [80] A (x, y)\n", encoding="utf-8")
        with mock.patch.object(config, "paiva", return_value=date(2026, 10, 14)) as m:
            self.assertEqual(collectors.keraa_trendit(self.out)["tila"], "ok")
            m.assert_called()


class ProfiiliPaivaTesti(unittest.TestCase):
    TEKSTI = ("---\nversio: 1\npaivitetty: 2026-10-13\n---\n## tavoitteet\n- x\n## prioriteetit\n- x\n## projektit\n- x\n"
              "## koulu\n- x\n## tyyli\n- x\n## rajat\n- x\n")

    def test_oletuspaiva_on_config_paiva(self):
        with mock.patch.object(config, "paiva", return_value=date(2026, 10, 14)) as m:
            self.assertEqual(profiili.tarkista_teksti(self.TEKSTI)[1], [])
            m.assert_called()
        with mock.patch.object(config, "paiva", return_value=date(2026, 12, 1)):
            self.assertTrue(any("vanhentunut" in v for v in profiili.tarkista_teksti(self.TEKSTI)[1]))


if __name__ == "__main__":
    unittest.main()
