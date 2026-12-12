"""Kulukirjanpidon lukitus (fcntl.flock): tarkistus ja varaus yhdessa kriittisessa osassa, rinnakkaiset prosessit.
Kaikki mockattu: ei verkkoa, ei oikeaa mallia. Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import fcntl
import json
import multiprocessing
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ymparisto import HYVA, llm_vastaus  # noqa: E402
import config  # noqa: E402
import llm  # noqa: E402

NYT = datetime(2026, 10, 14, 5, 0, tzinfo=timezone.utc)
ASETUKSET = config.Asetukset(telegram_token="1:T", telegram_chat_id="42", profiili_polku=Path("/opt/agentscope/paivakatsaus/profiili/p.md"),
                             llm_base_url="http://litellm.test:4000/v1", llm_api_key="TESTIAVAIN-EI-OIKEA")


def kirjanpito(**yli):
    d = {"paiva": "2026-10-14", "paiva_kutsut": 0, "paiva_usd": 0.0, "paiva_epaonnistuneet": 0, "kuukausi": "2026-10", "kuukausi_usd": 0.0}
    d.update(yli)
    return d


def _lapsi(polku, jono, este, viive):
    """Lapsiprosessi: yrittaa varata kutsun. `viive` pidentaa tarkistuksen ja varauksen valista (kilpailuikkuna)."""
    alkuperainen = llm._tarkista_katot

    def hidas(kulu, arvio):
        alkuperainen(kulu, arvio)
        time.sleep(viive)
    llm._tarkista_katot = hidas
    kutsut = []

    def http(url, avain, runko):
        kutsut.append(1)
        return llm_vastaus(HYVA)
    este.wait(10)
    try:
        llm.kysy("## tavoitteet\n- x", ["<data>\nteksti\n</data>"], asetukset=ASETUKSET, http=http, kulu_polku=polku, nyt=NYT)
        jono.put(("ok", len(kutsut)))
    except llm.LlmEstetty:
        jono.put(("estetty", len(kutsut)))
    except Exception as e:                                           # ei saa tapahtua
        jono.put((type(e).__name__, len(kutsut)))


def aja_rinnakkain(polku, lapsia, viive=0.3):
    ctx = multiprocessing.get_context("fork")
    jono, este = ctx.Queue(), ctx.Barrier(lapsia)
    prosessit = [ctx.Process(target=_lapsi, args=(polku, jono, este, viive)) for _ in range(lapsia)]
    for p in prosessit:
        p.start()
    tulokset = [jono.get(timeout=30) for _ in prosessit]
    for p in prosessit:
        p.join(30)
    return tulokset


class Pohja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kulu = Path(self.tmp.name) / "arkisto" / "kulu.json"
        self.kulu.parent.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def kirjoita(self, **yli):
        self.kulu.write_text(json.dumps(kirjanpito(**yli)), encoding="utf-8")

    def lue(self):
        return json.loads(self.kulu.read_text(encoding="utf-8"))


class RinnakkaisuusTesti(Pohja):
    def test_kaksi_prosessia_viimeinen_kutsu_vain_toinen_onnistuu(self):
        self.kirjoita(paiva_kutsut=config.MAX_LLM_KUTSUJA_PAIVA - 1)
        tulokset = aja_rinnakkain(self.kulu, 2)
        self.assertEqual(sorted(t[0] for t in tulokset), ["estetty", "ok"], msg=tulokset)
        self.assertEqual(sum(t[1] for t in tulokset), 1)                                  # tasan yksi HTTP-kutsu
        self.assertEqual(self.lue()["paiva_kutsut"], config.MAX_LLM_KUTSUJA_PAIVA)

    def test_kuusi_prosessia_kutsuraja_3(self):
        tulokset = aja_rinnakkain(self.kulu, 6, viive=0.15)
        self.assertEqual(sorted(t[0] for t in tulokset), ["estetty"] * 3 + ["ok"] * 3, msg=tulokset)
        self.assertEqual(sum(t[1] for t in tulokset), 3)
        self.assertEqual(self.lue()["paiva_kutsut"], 3)

    def test_paivakatto_rinnakkain(self):
        # kirjanpito on aivan paivakaton alla: vain yksi kutsu mahtuu (varaus pahimman tapauksen hinnalla)
        arvio = llm.pahin_hinta(sum(len(v["content"]) for v in llm.rakenna_viestit("## tavoitteet\n- x", ["<data>\nteksti\n</data>"])))     # kutsun oikea varaus
        self.kirjoita(paiva_usd=config.KULUKATTO_PAIVA_USD - arvio - 1e-5)         # tilaa tasan yhdelle varaukselle (toteutunut hinta < varaus)
        tulokset = aja_rinnakkain(self.kulu, 3)
        self.assertEqual(sum(1 for t in tulokset if t[0] == "ok"), 1, msg=tulokset)
        self.assertEqual(sum(t[1] for t in tulokset), 1)
        self.assertLessEqual(self.lue()["paiva_usd"], config.KULUKATTO_PAIVA_USD)

    def test_kirjanpito_ehja_ja_ei_tmp_tiedostoja_rinnakkaisajon_jalkeen(self):
        aja_rinnakkain(self.kulu, 4, viive=0.05)
        self.lue()                                                                         # JSON ehja
        self.assertEqual(sorted(p.name for p in self.kulu.parent.iterdir()), ["kulu.json", "kulu.json.lock"])


class LukkoTesti(Pohja):
    def kysy(self, http=None):
        h = http or (lambda u, a, r: llm_vastaus(HYVA))
        return llm.kysy("p", ["<data>\nx\n</data>"], asetukset=ASETUKSET, http=h, kulu_polku=self.kulu, nyt=NYT)

    def test_erillinen_lock_tiedosto(self):
        self.kysy()
        self.assertTrue((self.kulu.parent / "kulu.json.lock").exists())
        self.assertEqual(self.lue()["paiva_kutsut"], 1)

    def test_lukkoa_ei_voi_ottaa_ei_kutsua(self):
        kutsut = []
        with mock.patch.object(llm.fcntl, "flock", side_effect=OSError("x")):
            with self.assertRaises(llm.LlmEstetty):
                self.kysy(lambda u, a, r: kutsut.append(1) or llm_vastaus(HYVA))
        self.assertEqual(kutsut, [])

    def test_lukko_varattu_liian_kauan_ei_kutsua(self):
        kutsut = []
        lukko = self.kulu.parent / "kulu.json.lock"
        fd = os.open(lukko, os.O_WRONLY | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            with mock.patch.object(llm, "LUKKO_ODOTUS_S", 0.3):
                alku = time.monotonic()
                with self.assertRaises(llm.LlmEstetty) as ctx:
                    self.kysy(lambda u, a, r: kutsut.append(1) or llm_vastaus(HYVA))
                self.assertLess(time.monotonic() - alku, 3)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(kutsut, [])
        self.assertIn("lukko", str(ctx.exception).lower())
        self.assertFalse(self.kulu.exists())                                               # kirjanpitoon ei kosketa

    def test_lukko_symlink_hylataan(self):
        ulko = Path(self.tmp.name) / "ulko.lock"
        ulko.write_text("x", encoding="utf-8")
        (self.kulu.parent / "kulu.json.lock").symlink_to(ulko)
        kutsut = []
        with self.assertRaises(llm.LlmEstetty):
            self.kysy(lambda u, a, r: kutsut.append(1) or llm_vastaus(HYVA))
        self.assertEqual(kutsut, [])
        self.assertEqual(ulko.read_text(encoding="utf-8"), "x")

    def test_lukko_vapautuu_virheen_jalkeen(self):
        self.kirjoita(paiva_kutsut=config.MAX_LLM_KUTSUJA_PAIVA)
        with self.assertRaises(llm.LlmEstetty):
            self.kysy()
        self.kirjoita(paiva_kutsut=0)
        self.assertEqual(self.kysy(), HYVA)                                               # ei jaanyt lukkoon

    def test_paivitys_ei_jyraa_toisen_prosessin_varausta(self):
        """Kutsun aikana toinen prosessi (simuloitu) kirjaa oman varauksensa; kutsun jalkeinen tarkennus ei saa hukata sita."""
        def http(url, avain, runko):
            nyt = self.lue()
            nyt["paiva_kutsut"] += 1
            nyt["paiva_usd"] += 0.01
            nyt["kuukausi_usd"] += 0.01
            llm.kirjoita_kulu(self.kulu, nyt)
            return llm_vastaus(HYVA, prompt=1000, completion=200)
        self.assertEqual(self.kysy(http), HYVA)
        k = self.lue()
        self.assertEqual(k["paiva_kutsut"], 2)                                             # oma + toisen varaus
        self.assertAlmostEqual(k["paiva_usd"], 0.01 + 0.00054, places=6)

    def test_paivitys_ilman_kayttotietoa_ja_epaonnistuneena_edelleen_oikein(self):
        import urllib.error

        def http(url, avain, runko):
            raise urllib.error.URLError("x")
        with self.assertRaises(llm.LlmVirhe):
            self.kysy(http)
        k = self.lue()
        self.assertEqual((k["paiva_kutsut"], k["paiva_epaonnistuneet"]), (1, 1))
        self.assertGreater(k["paiva_usd"], 0)

    def test_atominen_kirjoitus_tmp_ja_replace(self):
        with mock.patch.object(llm.os, "replace", wraps=os.replace) as rep:
            self.kysy()
        lahde, kohde = rep.call_args_list[0][0]
        self.assertIn(".tmp", str(lahde))
        self.assertEqual(Path(kohde), self.kulu)

    def test_lukko_on_kriittisessa_osassa_tarkistuksen_ja_varauksen_ymparilla(self):
        tapahtumat = []
        oikea_flock = fcntl.flock
        oikea_tarkista = llm._tarkista_katot
        oikea_kirjoita = llm.kirjoita_kulu

        def flock(fd, op):
            tapahtumat.append("lukko" if op & fcntl.LOCK_EX else "vapaa")
            return oikea_flock(fd, op)

        def tarkista(kulu, arvio):
            tapahtumat.append("tarkista")
            return oikea_tarkista(kulu, arvio)

        def kirjoita(polku, kulu):
            tapahtumat.append("kirjoita")
            return oikea_kirjoita(polku, kulu)
        with mock.patch.object(llm.fcntl, "flock", side_effect=flock), mock.patch.object(llm, "_tarkista_katot", side_effect=tarkista), \
                mock.patch.object(llm, "kirjoita_kulu", side_effect=kirjoita):
            self.kysy()
        # varaus: lukko -> tarkista -> kirjoita -> vapaa; tarkennus: lukko -> kirjoita -> vapaa
        self.assertEqual(tapahtumat[:4], ["lukko", "tarkista", "kirjoita", "vapaa"])
        self.assertEqual(tapahtumat[4:], ["lukko", "kirjoita", "vapaa"])


if __name__ == "__main__":
    unittest.main()
