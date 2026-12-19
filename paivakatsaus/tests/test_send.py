"""unittest-testit send.py:lle. Kaikki mockattu: EI oikeaa Telegram-kutsua, ei verkkoa, ei oikeita tunnuksia.
Lukkotiedostot kirjoitetaan tilapaishakemistoon. Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import inspect
import io
import json
import os
import sys
import tempfile
import traceback
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
import send  # noqa: E402

TOKEN = "123456:TESTITOKEN-EI-OIKEA"
CHAT = "424242"
ENV = {"TELEGRAM_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT, "PROFIILI_POLKU": "/opt/agentscope/paivakatsaus/profiili/p.md",
       "LLM_BASE_URL": "http://litellm.test:4000/v1", "LLM_API_KEY": "TESTIAVAIN-EI-OIKEA"}
NYT = datetime(2026, 10, 14, 5, 0, tzinfo=timezone.utc)
VIESTI = "Paivakatsaus ke 14.10.2026\n\nTOP 3\n1. Asia\n   Miksi\n\nTila: kulu paiva 0.0012/0.05 USD"
OK = {"ok": True, "result": {"message_id": 1}}


class Mock:
    def __init__(self, *vastaukset, fn=None):
        self.vastaukset, self.fn, self.kutsut = list(vastaukset), fn, []

    def __call__(self, url, runko):
        self.kutsut.append((url, dict(runko)))
        if self.fn:
            return self.fn(len(self.kutsut))
        v = self.vastaukset.pop(0)
        if isinstance(v, BaseException):
            raise v
        return v


def http_virhe(koodi):
    return urllib.error.HTTPError(f"https://api.telegram.org/bot{TOKEN}/sendMessage", koodi, "x", {}, None)


class Pohja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.arkisto = Path(self.tmp.name) / "arkisto"
        self.arkisto.mkdir()
        self.sleep = mock.patch.object(send.time, "sleep")
        self.sleep_mock = self.sleep.start()

    def tearDown(self):
        self.sleep.stop()
        self.tmp.cleanup()

    def laheta(self, http, teksti=VIESTI, **kw):
        kw.setdefault("env", ENV)
        kw.setdefault("nyt", NYT)
        return send.laheta(teksti, http=http, arkisto=self.arkisto, **kw)

    def lukot(self):
        return sorted(p.name for p in self.arkisto.iterdir())


class LahetysTesti(Pohja):
    def test_onnistunut_lahetys_pyynnon_muoto(self):
        m = Mock(OK)
        self.assertEqual(self.laheta(m), "lahetetty")
        self.assertEqual(len(m.kutsut), 1)
        url, runko = m.kutsut[0]
        self.assertEqual(url, f"https://api.telegram.org/bot{TOKEN}/sendMessage")
        self.assertEqual(runko, {"chat_id": CHAT, "text": VIESTI, "disable_web_page_preview": True})
        self.assertNotIn("parse_mode", runko)

    def test_vain_https_telegram_api(self):
        self.assertEqual(send.TELEGRAM_API, "https://api.telegram.org")
        self.assertTrue(send.TELEGRAM_API.startswith("https://"))

    def test_lukko_luodaan_onnistuneen_lahetyksen_jalkeen(self):
        self.assertEqual(self.lukot(), [])
        self.laheta(Mock(OK))
        self.assertEqual(self.lukot(), ["2026-10-14.sent"])
        sisalto = (self.arkisto / "2026-10-14.sent").read_text(encoding="utf-8")
        self.assertRegex(sisalto, r"^2026-10-14T\d{2}:\d{2}:\d{2}")
        for ei in (TOKEN, CHAT, "Paivakatsaus", "TOP 3"):
            self.assertNotIn(ei, sisalto)

    def test_lukko_kirjoitetaan_vasta_kun_lahetys_on_tehty(self):
        nahty = {}

        def fn(n):
            nahty["lukot"] = self.lukot()
            return OK
        self.laheta(Mock(fn=fn))
        self.assertEqual(nahty["lukot"], [])                       # kutsun aikana lukkoa ei viela ole
        self.assertEqual(self.lukot(), ["2026-10-14.sent"])

    def test_ei_jaa_tilapaistiedostoja(self):
        self.laheta(Mock(OK))
        self.assertTrue(all(not n.startswith(".") and ".tmp" not in n for n in self.lukot()))


class VastaanottajaTesti(Pohja):
    def test_vastaanottaja_on_aina_asetusten_chat_id(self):
        m = Mock(OK, OK)
        self.laheta(m, env=dict(ENV, TELEGRAM_CHAT_ID="999"))
        self.assertEqual(m.kutsut[0][1]["chat_id"], "999")
        self.laheta(m, env=dict(ENV, TELEGRAM_CHAT_ID="111"), nyt=NYT + timedelta(days=1))
        self.assertEqual(m.kutsut[1][1]["chat_id"], "111")

    def test_funktiolla_ei_vastaanottaja_parametria(self):
        parametrit = set(inspect.signature(send.laheta).parameters)
        for kielletty in ("chat_id", "chat", "vastaanottaja", "kohde", "to", "recipient", "token"):
            self.assertNotIn(kielletty, parametrit)
        with self.assertRaises(TypeError):
            send.laheta(VIESTI, chat_id="1", env=ENV, http=Mock(OK), arkisto=self.arkisto, nyt=NYT)

    def test_chat_id_ei_tule_viestin_tekstista_tai_ymparistosta_muualta(self):
        m = Mock(OK)
        self.laheta(m, teksti="chat_id: 777\n" + VIESTI)
        self.assertEqual(m.kutsut[0][1]["chat_id"], CHAT)

    def test_asetukset_tulevat_config_lue_asetukset_funktiosta(self):
        lahde = (ROOT / "send.py").read_text(encoding="utf-8")
        self.assertIn("config.lue_asetukset", lahde)
        self.assertNotIn("/etc/paivakatsaus.env", lahde)
        self.assertNotIn("environ", lahde)

    def test_puuttuva_asetus_ei_laheta_eika_kirjoita_lukkoa(self):
        m = Mock(OK)
        env = {k: v for k, v in ENV.items() if k != "TELEGRAM_TOKEN"}
        with self.assertRaises(config.AsetusVirhe) as ctx:
            self.laheta(m, env=env)
        self.assertEqual(m.kutsut, [])
        self.assertEqual(self.lukot(), [])
        self.assertIn("TELEGRAM_TOKEN", str(ctx.exception))
        self.assertNotIn(CHAT, str(ctx.exception))


class LukkoTesti(Pohja):
    def test_lukko_estaa_toisen_lahetyksen_samana_paivana(self):
        m = Mock(OK, OK)
        self.assertEqual(self.laheta(m), "lahetetty")
        self.assertEqual(self.laheta(m), "jo_lahetetty")
        self.assertEqual(len(m.kutsut), 1)

    def test_uusi_paiva_sallitaan(self):
        m = Mock(OK, OK)
        self.laheta(m)
        self.assertEqual(self.laheta(m, nyt=NYT + timedelta(days=1)), "lahetetty")
        self.assertEqual(len(m.kutsut), 2)
        self.assertEqual(self.lukot(), ["2026-10-14.sent", "2026-10-15.sent"])

    def test_epaonnistunut_lahetys_ei_luo_lukkoa_ja_uusi_yritys_sallitaan(self):
        m = Mock(urllib.error.URLError("x"), urllib.error.URLError("x"), urllib.error.URLError("x"), OK)
        with self.assertRaises(send.SendVirhe):
            self.laheta(m)
        self.assertEqual(self.lukot(), [])
        self.assertEqual(self.laheta(m), "lahetetty")
        self.assertEqual(self.lukot(), ["2026-10-14.sent"])

    def test_lukko_hakemistona_tai_symlinkkina_estaa_lahetyksen(self):
        (self.arkisto / "2026-10-14.sent").mkdir()
        m = Mock(OK)
        self.assertEqual(self.laheta(m), "jo_lahetetty")
        self.assertEqual(m.kutsut, [])

    def test_rikkinainen_symlink_lukkona_estaa_lahetyksen(self):
        (self.arkisto / "2026-10-14.sent").symlink_to(Path(self.tmp.name) / "ei-ole")
        m = Mock(OK)
        self.assertEqual(self.laheta(m), "jo_lahetetty")
        self.assertEqual(m.kutsut, [])

    def test_lukkoa_ei_voi_tarkistaa_ei_lahetysta(self):
        m = Mock(OK)
        with mock.patch.object(send.os, "lstat", side_effect=PermissionError("x")):
            with self.assertRaises(send.SendEstetty):
                self.laheta(m)
        self.assertEqual(m.kutsut, [])
        self.assertEqual(self.lukot(), [])

    def test_lukkoa_ei_voi_kirjoittaa_ei_lahetysta(self):
        m = Mock(OK)
        with mock.patch.object(send.tempfile, "mkstemp", side_effect=OSError("levy")):
            with self.assertRaises(send.SendEstetty):
                self.laheta(m)
        self.assertEqual(m.kutsut, [])
        self.assertEqual(self.lukot(), [])

    def test_arkisto_on_tiedosto_ei_lahetysta(self):
        tiedosto = Path(self.tmp.name) / "tiedosto"
        tiedosto.write_text("x", encoding="utf-8")
        m = Mock(OK)
        with self.assertRaises(send.SendEstetty):
            send.laheta(VIESTI, env=ENV, http=m, arkisto=tiedosto / "arkisto", nyt=NYT)
        self.assertEqual(m.kutsut, [])

    def test_arkisto_luodaan_jos_puuttuu(self):
        uusi = Path(self.tmp.name) / "uusi" / "arkisto"
        send.laheta(VIESTI, env=ENV, http=Mock(OK), arkisto=uusi, nyt=NYT)
        self.assertTrue((uusi / "2026-10-14.sent").exists())

    def test_lukon_kirjoitus_lahetyksen_jalkeen_epaonnistuu_antaa_selkean_virheen(self):
        with mock.patch.object(send, "_kirjoita_lukko", side_effect=OSError("levy")):
            with self.assertRaises(send.SendVirhe) as ctx:
                self.laheta(Mock(OK))
        self.assertIn("lukkoa ei voitu kirjoittaa", str(ctx.exception))
        self.assertNotIsInstance(ctx.exception, send.SendEstetty)

    def test_lukitus_ei_vaikuta_dry_runiin(self):
        (self.arkisto / "2026-10-14.sent").write_text("x", encoding="utf-8")
        ulos = io.StringIO()
        self.assertEqual(self.laheta(Mock(), dry_run=True, tuloste=ulos), "dry-run")


class DryRunTesti(Pohja):
    def test_dry_run_tulostaa_viestin_eika_laheta_eika_kirjoita_lukkoa(self):
        m = Mock(OK)
        ulos = io.StringIO()
        self.assertEqual(self.laheta(m, dry_run=True, tuloste=ulos), "dry-run")
        self.assertEqual(ulos.getvalue(), VIESTI + "\n")
        self.assertEqual(m.kutsut, [])
        self.assertEqual(self.lukot(), [])

    def test_dry_run_ei_tarvitse_asetuksia(self):
        ulos = io.StringIO()
        self.assertEqual(send.laheta(VIESTI, env={}, http=Mock(), arkisto=self.arkisto, nyt=NYT, dry_run=True, tuloste=ulos), "dry-run")

    def test_dry_run_ei_luo_arkistoa(self):
        uusi = Path(self.tmp.name) / "ei-ole"
        send.laheta(VIESTI, env={}, http=Mock(), arkisto=uusi, nyt=NYT, dry_run=True, tuloste=io.StringIO())
        self.assertFalse(uusi.exists())

    def test_cli_dry_run(self):
        ulos = io.StringIO()
        with mock.patch("sys.stdout", ulos):
            koodi = send.main(["--dry-run"], stdin=io.StringIO(VIESTI + "\n"))
        self.assertEqual(koodi, 0)
        self.assertIn("Paivakatsaus ke 14.10.2026", ulos.getvalue())

    def test_cli_virheelliset_argumentit_ja_tyhja_viesti(self):
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(send.main(["--chat-id", "1"], stdin=io.StringIO(VIESTI)), 2)
            self.assertEqual(send.main(["--dry-run"], stdin=io.StringIO("   \n")), 3)

    def test_cli_ilman_dry_runia_ja_asetuksia_ei_laheta(self):
        with mock.patch("sys.stderr", io.StringIO()), mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(send.main([], stdin=io.StringIO(VIESTI)), 2)


class UudelleenyrityksetTesti(Pohja):
    def test_kaksi_uudelleenyritysta_ja_onnistuminen_kolmannella(self):
        m = Mock(urllib.error.URLError("x"), http_virhe(502), OK)
        self.assertEqual(self.laheta(m, viive=0.25), "lahetetty")
        self.assertEqual(len(m.kutsut), 3)
        self.assertEqual([c.args for c in self.sleep_mock.call_args_list], [(0.25,), (0.25,)])

    def test_kolme_epaonnistumista_antaa_virheen_eika_yrita_neljatta(self):
        m = Mock(http_virhe(500), http_virhe(500), http_virhe(500), OK)
        with self.assertRaises(send.SendVirhe) as ctx:
            self.laheta(m)
        self.assertEqual(len(m.kutsut), 3)
        self.assertEqual(self.lukot(), [])
        self.assertIn("HTTP 500", str(ctx.exception))
        self.assertEqual(send.UUDELLEENYRITYKSIA, 2)

    def test_429_yritetaan_uudelleen_mutta_muu_4xx_ei(self):
        m = Mock(http_virhe(429), OK)
        self.assertEqual(self.laheta(m), "lahetetty")
        self.assertEqual(len(m.kutsut), 2)
        for koodi in (400, 401, 403, 404):
            m = Mock(http_virhe(koodi), OK)
            with self.assertRaises(send.SendVirhe) as ctx:
                send.laheta(VIESTI, env=ENV, http=m, arkisto=self.arkisto / f"a{koodi}", nyt=NYT, viive=0)
            self.assertEqual(len(m.kutsut), 1, msg=koodi)
            self.assertIn(f"HTTP {koodi}", str(ctx.exception))

    def test_ok_false_vastaus_on_virhe_eika_luo_lukkoa(self):
        m = Mock(*[{"ok": False, "description": "Unauthorized SALAINEN-KUVAUS", "error_code": 401}] * 3)
        with self.assertRaises(send.SendVirhe) as ctx:
            self.laheta(m)
        self.assertEqual(self.lukot(), [])
        self.assertNotIn("SALAINEN-KUVAUS", str(ctx.exception))
        self.assertNotIn("Unauthorized", str(ctx.exception))

    def test_vaarat_vastaustyypit(self):
        for vastaus in ([], "ok", None, {"result": 1}, {"ok": "true"}, {"ok": 1}):
            with self.subTest(vastaus=repr(vastaus)):
                with self.assertRaises(send.SendVirhe):
                    send.laheta(VIESTI, env=ENV, http=Mock(vastaus, vastaus, vastaus), arkisto=self.arkisto, nyt=NYT, viive=0)
        self.assertEqual(self.lukot(), [])

    def test_aikakatkaisu_ja_jasennysvirhe_yritetaan_uudelleen(self):
        m = Mock(TimeoutError("x"), json.JSONDecodeError("x", "", 0), OK)
        self.assertEqual(self.laheta(m), "lahetetty")


class TurvallisuusTesti(Pohja):
    def virheet(self, poikkeus):
        with self.assertRaises(send.SendVirhe) as ctx:
            self.laheta(Mock(poikkeus, poikkeus, poikkeus))
        e = ctx.exception
        return [str(e), repr(e), "".join(traceback.format_exception(e))]

    def test_token_ei_nay_virheessa(self):
        for poikkeus in (urllib.error.URLError(f"https://api.telegram.org/bot{TOKEN}/sendMessage"), http_virhe(401),
                         RuntimeError(TOKEN), ValueError(f"bot{TOKEN}")):
            self.arkisto.joinpath("2026-10-14.sent").unlink(missing_ok=True)
            for teksti in self.virheet(poikkeus):
                for ei in (TOKEN, "TESTITOKEN", "api.telegram.org", f"bot{TOKEN}", "sendMessage", CHAT):
                    self.assertNotIn(ei, teksti, msg=type(poikkeus).__name__)

    def test_virheessa_vain_tyyppi_ja_http_koodi(self):
        self.assertIn("URLError", self.virheet(urllib.error.URLError("sisainen yksityiskohta"))[0])
        self.assertNotIn("sisainen yksityiskohta", self.virheet(urllib.error.URLError("sisainen yksityiskohta"))[0])
        self.assertIn("HTTP 403", self.virheet(http_virhe(403))[0])

    def test_viestin_teksti_ei_nay_virheessa(self):
        for teksti in self.virheet(RuntimeError("x")):
            self.assertNotIn("Paivakatsaus", teksti)

    def test_lahdekoodissa_ei_tulosteta_tokenia_eika_parse_modea(self):
        lahde = (ROOT / "send.py").read_text(encoding="utf-8")
        self.assertNotIn('"parse_mode"', lahde)                   # kenttaa ei aseteta (pyynnon runko testataan erikseen)
        self.assertNotIn("'parse_mode'", lahde)
        self.assertNotIn("logging", lahde)
        for rivi in lahde.splitlines():
            if "print(" in rivi:
                self.assertNotIn("token", rivi.lower())
                self.assertNotIn("url", rivi.lower())

    def test_viestin_katto_ja_tyhja_viesti(self):
        m = Mock(OK)
        with self.assertRaises(send.SendEstetty):
            self.laheta(m, teksti="x" * (config.VIESTI_MAX_MERKKEJA + 1))
        self.laheta(m, teksti="x" * config.VIESTI_MAX_MERKKEJA)
        for tyhja in ("", "  \n ", None, 5):
            with self.assertRaises(send.SendEstetty):
                self.laheta(m, teksti=tyhja)
        self.assertEqual(len(m.kutsut), 1)

    def test_oletus_uudelleenyrityksen_viive_on_lyhyt(self):
        self.assertLessEqual(send.VIIVE, 5)


class OnkoLahetettyTesti(Pohja):
    def test_lukko_puuttuu_ja_on_olemassa(self):
        self.assertFalse(send.onko_lahetetty(self.arkisto, NYT))
        (self.arkisto / "2026-10-14.sent").write_text("x", encoding="utf-8")
        self.assertTrue(send.onko_lahetetty(self.arkisto, NYT))
        self.assertFalse(send.onko_lahetetty(self.arkisto, NYT + timedelta(days=1)))

    def test_ei_voi_tarkistaa_antaa_estetyn(self):
        with mock.patch.object(send.os, "lstat", side_effect=PermissionError("x")):
            with self.assertRaises(send.SendEstetty):
                send.onko_lahetetty(self.arkisto, NYT)

    def test_ei_kirjoita_mitaan(self):
        ennen = self.lukot()
        send.onko_lahetetty(self.arkisto, NYT)
        self.assertEqual(self.lukot(), ennen)


if __name__ == "__main__":
    unittest.main()
