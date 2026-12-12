"""Rikkinainen kirjanpito != kulukatto: molemmat estavat mallikutsun (fail closed), mutta viesti, lokirivi ja lukitus erotetaan.
Kaikki mockattu: ei verkkoa, ei oikeaa mallia, ei oikeaa Telegramia. Ajo: python3 -B -m unittest discover -s tests -v."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ymparisto import NYT, Mock, Ymparisto, llm_vastaus  # noqa: E402
import config  # noqa: E402
import llm  # noqa: E402
import run  # noqa: E402
import send  # noqa: E402

VALIDI = {"paiva": "2026-10-14", "paiva_kutsut": 0, "paiva_usd": 0.0, "paiva_epaonnistuneet": 0, "kuukausi": "2026-10", "kuukausi_usd": 0.0}


class Pohja(Ymparisto):
    def kulu(self, teksti=None, **yli):
        (self.arkisto / "kulu.json").write_text(teksti if teksti is not None else json.dumps(dict(VALIDI, **yli)), encoding="utf-8")


class KirjanpitoRikkiTesti(Pohja, unittest.TestCase):
    RIKKI = ["{rikki", "", "[]", "null", json.dumps(dict(VALIDI, paiva_kutsut=-1)), json.dumps(dict(VALIDI, paiva_usd="0")),
             json.dumps({k: v for k, v in VALIDI.items() if k != "paiva"}), json.dumps(dict(VALIDI, paiva="huomenna"))]

    def test_rikkinainen_kirjanpito_sanoo_kirjanpito_rikki_eika_kulukatto(self):
        for teksti in self.RIKKI:
            with self.subTest(teksti=teksti[:40]):
                self.tearDown()
                self.setUp()
                self.normaali_data()
                self.kulu(teksti)
                self.assertEqual(self.ajo(laheta=True), run.VIRHE)                       # 1, ei 2
                self.assertEqual(self.llm.kutsut, [])                                      # fail closed: ei mallikutsua
                self.assertEqual(len(self.tg.kutsut), 1)
                viesti = self.tg.kutsut[0][1]["text"]
                self.assertIn("kirjanpito rikki", viesti)
                self.assertNotIn("kulukatto", viesti.lower())
                loki = self.loki_teksti()
                self.assertIn("virhekoodi=kirjanpito_rikki", loki)
                self.assertNotIn("kulukatto", loki)
                self.assertEqual((self.arkisto / "kulu.json").read_text(encoding="utf-8"), teksti)   # rikkinaista ei ylikirjoiteta

    def test_kirjanpito_hakemistona_symlinkkina_ja_ei_utf8(self):
        for ennakko in ("hakemisto", "symlink", "binaari"):
            with self.subTest(ennakko=ennakko):
                self.tearDown()
                self.setUp()
                self.normaali_data()
                polku = self.arkisto / "kulu.json"
                if ennakko == "hakemisto":
                    polku.mkdir()
                elif ennakko == "symlink":
                    polku.symlink_to(self.r / "ei-ole.json")
                else:
                    polku.write_bytes(b"\xff\xfe{}")
                self.assertEqual(self.ajo(laheta=True), run.VIRHE)
                self.assertEqual(self.llm.kutsut, [])
                self.assertIn("kirjanpito rikki", self.tg.kutsut[0][1]["text"])

    def test_kirjanpito_rikki_ei_lukitse_koko_paivaa(self):
        self.normaali_data()
        self.kulu("{rikki")
        self.assertEqual(self.ajo(laheta=True), run.VIRHE)
        self.assertNotIn("2026-10-14.sent", self.lukot())                                  # paivan varsinainen lukko puuttuu
        # Kirjanpito korjataan -> sama paiva: normaali katsaus lahtee
        self.kulu()
        self.assertEqual(self.ajo(laheta=True, llm=Mock(llm_vastaus()), tg=Mock({"ok": True})), run.OK)
        self.assertEqual(len(self.llm.kutsut), 1)
        self.assertEqual(len(self.tg.kutsut), 1)
        self.assertIn("TOP 3", self.tg.kutsut[0][1]["text"])
        self.assertIn("2026-10-14.sent", self.lukot())

    def test_toistuva_ilmoitus_samana_paivana_lahetetaan_vain_kerran(self):
        self.normaali_data()
        self.kulu("{rikki")
        self.ajo(laheta=True)
        tg = Mock(fn=lambda n: {"ok": True})
        self.assertEqual(self.ajo(laheta=True, tg=tg), run.VIRHE)
        self.assertEqual(tg.kutsut, [])                                                    # ei ilmoitustulvaa
        self.assertEqual(self.llm.kutsut, [])

    def test_dry_run_llm_tulostaa_ilmoituksen_eika_laheta(self):
        self.normaali_data()
        self.kulu("{rikki")
        self.assertEqual(self.ajo(kayta_llm=True), run.VIRHE)
        self.assertEqual(self.ulos.strip(), "Paivakatsaus ke 14.10.2026: kirjanpito rikki (LLM-kutsua ei tehty)")
        self.assertEqual(self.tg.kutsut, [])

    def test_lukko_ei_otettavissa_on_myos_kirjanpitovirhe(self):
        import fcntl
        self.normaali_data()
        self.kulu()
        fd = os.open(self.arkisto / "kulu.json.lock", os.O_WRONLY | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            from unittest import mock
            with mock.patch.object(llm, "LUKKO_ODOTUS_S", 0.2):
                self.assertEqual(self.ajo(laheta=True), run.VIRHE)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(self.llm.kutsut, [])
        self.assertIn("kirjanpito rikki", self.tg.kutsut[0][1]["text"])

    def test_ilmoitus_ei_sisalla_salaisuuksia_eika_polkuja(self):
        self.normaali_data()
        self.kulu("{rikki")
        self.ajo(laheta=True)
        kaikki = self.tg.kutsut[0][1]["text"] + self.err + self.loki_teksti()
        for ei in ("kulu.json", "/opt/", "JSONDecodeError", "Traceback"):
            self.assertNotIn(ei, kaikki)


class KulukattoEiMuutuTesti(Pohja, unittest.TestCase):
    def test_oikea_kulukatto_sanoo_kulukatto_koodi_2_ja_lukitsee_paivan(self):
        self.normaali_data()
        self.kulu(paiva_kutsut=config.MAX_LLM_KUTSUJA_PAIVA)
        self.assertEqual(self.ajo(laheta=True), run.KULUKATTO)
        self.assertEqual(self.llm.kutsut, [])
        viesti = self.tg.kutsut[0][1]["text"]
        self.assertIn("kulukatto", viesti)
        self.assertNotIn("kirjanpito rikki", viesti)
        self.assertIn("virhekoodi=kulukatto", self.loki_teksti())
        self.assertNotIn("kirjanpito_rikki", self.loki_teksti())
        self.assertIn("2026-10-14.sent", self.lukot())

    def test_paiva_ja_kuukausikatto_ovat_kulukattoa(self):
        for yli in ({"paiva_usd": config.KULUKATTO_PAIVA_USD}, {"kuukausi_usd": config.KULUKATTO_KUUKAUSI_USD}):
            with self.subTest(yli=yli):
                self.tearDown()
                self.setUp()
                self.normaali_data()
                self.kulu(**yli)
                self.assertEqual(self.ajo(laheta=True), run.KULUKATTO)
                self.assertIn("kulukatto", self.tg.kutsut[0][1]["text"])


class LlmPoikkeusluokatTesti(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.kulu = Path(self.tmp.name) / "kulu.json"

    def tearDown(self):
        self.tmp.cleanup()

    def kysy(self):
        a = config.Asetukset(telegram_token="1:T", telegram_chat_id="42", profiili_polku=Path("/x"), llm_base_url="http://x.test/v1", llm_api_key="k")
        return llm.kysy("p", ["<data>\nx\n</data>"], asetukset=a, http=lambda u, a, r: llm_vastaus(), kulu_polku=self.kulu, nyt=NYT)

    def test_rikkinainen_kirjanpito_nostaa_kirjanpitovirheen_joka_on_myos_estetty(self):
        self.kulu.write_text("{rikki", encoding="utf-8")
        with self.assertRaises(llm.LlmKirjanpitoVirhe) as ctx:
            self.kysy()
        self.assertIsInstance(ctx.exception, llm.LlmEstetty)                                # vanha poikkeusrajapinta sailyy
        self.assertIsInstance(ctx.exception, llm.LlmVirhe)

    def test_katto_nostaa_pelkan_estetyn_eika_kirjanpitovirhetta(self):
        self.kulu.write_text(json.dumps(dict(VALIDI, paiva_kutsut=3)), encoding="utf-8")
        with self.assertRaises(llm.LlmEstetty) as ctx:
            self.kysy()
        self.assertNotIsInstance(ctx.exception, llm.LlmKirjanpitoVirhe)

    def test_kaikki_kirjanpidon_viat_ovat_kirjanpitovirheita(self):
        from unittest import mock
        self.kulu.write_text("{rikki", encoding="utf-8")
        with self.assertRaises(llm.LlmKirjanpitoVirhe):
            llm.lue_kulu(self.kulu, NYT)
        self.kulu.unlink()
        with mock.patch.object(llm.os, "replace", side_effect=OSError("x")), self.assertRaises(llm.LlmKirjanpitoVirhe):
            self.kysy()                                                                      # kirjoitus ei onnistu
        with mock.patch.object(llm.fcntl, "flock", side_effect=OSError("x")), self.assertRaises(llm.LlmKirjanpitoVirhe):
            self.kysy()                                                                      # lukkoa ei voi ottaa


class SendIlmoituslukkoTesti(unittest.TestCase):
    def test_nimetty_lukko_ei_koske_paivan_varsinaista_lukkoa(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            arkisto = Path(d)
            m = Mock(fn=lambda n: {"ok": True})
            env = {"TELEGRAM_TOKEN": "1:T", "TELEGRAM_CHAT_ID": "42", "PROFIILI_POLKU": "/opt/agentscope/paivakatsaus/profiili/p.md",
                   "LLM_BASE_URL": "http://x.test/v1", "LLM_API_KEY": "k"}
            self.assertEqual(send.laheta("ilmoitus", env=env, http=lambda u, r: m(u, r), arkisto=arkisto, nyt=NYT, lukko_nimi="ilmoitus"), "lahetetty")
            self.assertEqual(sorted(p.name for p in arkisto.iterdir()), ["2026-10-14.ilmoitus"])
            self.assertFalse(send.onko_lahetetty(arkisto, NYT))                                # varsinainen lukko puuttuu
            self.assertEqual(send.laheta("ilmoitus", env=env, http=lambda u, r: m(u, r), arkisto=arkisto, nyt=NYT, lukko_nimi="ilmoitus"), "jo_lahetetty")
            self.assertEqual(len(m.kutsut), 1)

    def test_lukon_nimi_validoidaan(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for huono in ("../x", "a/b", "", "sent.", ".sent", "A B", "x" * 40):
                with self.assertRaises(send.SendEstetty, msg=huono):
                    send.laheta("v", env={}, http=lambda u, r: {"ok": True}, arkisto=d, nyt=NYT, lukko_nimi=huono)


if __name__ == "__main__":
    unittest.main()
