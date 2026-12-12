"""Telegram-tuplaus: mita tapahtuu, jos lukon kirjoitus epaonnistuu viestin lahdettya. Lahetysjarjestys EI muutu (tarkistus, kirjoituskoe,
lahetys, lukko). Virhe nakyy lokissa omalla koodilla ja run.py palauttaa oman poistumiskoodin (3); kayttovirhe (argparse) on 64, joten
koodi 2 tarkoittaa vain kulukattoa. Kaikki mockattu: ei verkkoa, ei oikeaa Telegramia.
Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import io
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ymparisto import CHAT, NYT, TOKEN, Mock, Ymparisto, llm_vastaus  # noqa: E402
import config  # noqa: E402
import run  # noqa: E402
import send  # noqa: E402


class LukonKirjoitusEpaonnistuuTesti(Ymparisto, unittest.TestCase):
    def aja_lukkovirheella(self, **kw):
        self.normaali_data()
        with mock.patch.object(send, "_kirjoita_lukko", side_effect=OSError("levy taynna")):
            return self.ajo(laheta=True, **kw)

    def test_viesti_lahtee_mutta_oma_poistumiskoodi_3(self):
        koodi = self.aja_lukkovirheella()
        self.assertEqual(koodi, 3)
        self.assertEqual(koodi, run.LAHETETTY_ILMAN_LUKKOA)
        self.assertEqual(len(self.tg.kutsut), 1)                                           # viesti todella lahti
        self.assertNotIn("2026-10-14.sent", self.lukot())                                  # lukko puuttuu
        self.assertEqual(len(list(self.ehd.glob("PENDING-*.md"))), 2)                      # ehdotukset luotiin

    def test_loki_sanoo_lukko_kirjoitus_epaonnistui_eika_laheta_virhe(self):
        self.aja_lukkovirheella()
        loki = self.loki_teksti()
        self.assertIn("virhekoodi=lukko_kirjoitus_epaonnistui", loki)
        self.assertNotIn("laheta_virhe", loki)                                             # viesti EI epaonnistunut
        self.assertNotIn("kulukatto", loki)

    def test_stderr_kertaa_tuplariskin_ilman_salaisuuksia(self):
        self.aja_lukkovirheella()
        self.assertIn("lukkoa ei voitu kirjoittaa", self.err)
        for ei in (TOKEN, CHAT, "levy taynna", "api.telegram.org"):
            self.assertNotIn(ei, self.err + self.loki_teksti())

    def test_toinen_ajo_ilman_lukkoa_lahettaisi_uudelleen_mutta_kasin_tehty_lukko_estaa(self):
        self.aja_lukkovirheella()
        # Dokumentoitu riski: lukko puuttuu -> uusi --send samana paivana lahettaisi uudelleen. Tony luo lukon kasin:
        (self.arkisto / "2026-10-14.sent").write_text("", encoding="utf-8")
        llm2, tg2 = Mock(fn=lambda n: llm_vastaus()), Mock(fn=lambda n: {"ok": True})
        self.assertEqual(self.ajo(laheta=True, llm=llm2, tg=tg2), 0)
        self.assertEqual((llm2.kutsut, tg2.kutsut), ([], []))

    def test_lahetysjarjestys_ei_muutu(self):
        tapahtumat = []
        oikea_lukittu, oikea_voi, oikea_lukko = send._lukittu, send._voi_kirjoittaa, send._kirjoita_lukko

        def lukittu(p):
            tapahtumat.append("tarkista_lukko")
            return oikea_lukittu(p)

        def voi(a):
            tapahtumat.append("kirjoituskoe")
            return oikea_voi(a)

        def lukko(p, t):
            tapahtumat.append("kirjoita_lukko")
            return oikea_lukko(p, t)
        self.normaali_data()
        tg = Mock(fn=lambda n: tapahtumat.append("laheta") or {"ok": True})
        with mock.patch.object(send, "_lukittu", side_effect=lukittu), mock.patch.object(send, "_voi_kirjoittaa", side_effect=voi), \
                mock.patch.object(send, "_kirjoita_lukko", side_effect=lukko):
            self.assertEqual(self.ajo(laheta=True, tg=tg), 0)
        # run.py tarkistaa lukon ensin (onko_lahetetty), sitten send.laheta: tarkistus -> kirjoituskoe -> lahetys -> lukko
        self.assertEqual(tapahtumat, ["tarkista_lukko", "tarkista_lukko", "kirjoituskoe", "laheta", "kirjoita_lukko"])

    def test_lahetysvirhe_ennen_lukkoa_on_edelleen_koodi_1_laheta_virhe(self):
        self.normaali_data()
        koodi = self.ajo(laheta=True, tg=Mock(urllib.error.URLError("x"), urllib.error.URLError("x"), urllib.error.URLError("x")))
        self.assertEqual(koodi, 1)
        self.assertIn("virhekoodi=laheta_virhe", self.loki_teksti())
        self.assertNotIn("lukko_kirjoitus_epaonnistui", self.loki_teksti())
        self.assertEqual(self.lukot(), [])

    def test_kirjanpito_rikki_ilmoituksen_lukkovirhe_antaa_myos_koodin_3(self):
        self.normaali_data()
        (self.arkisto / "kulu.json").write_text("{rikki", encoding="utf-8")
        with mock.patch.object(send, "_kirjoita_lukko", side_effect=OSError("x")):
            self.assertEqual(self.ajo(laheta=True), 3)
        self.assertIn("lukko_kirjoitus_epaonnistui", self.loki_teksti())
        self.assertIn("kirjanpito_rikki", self.loki_teksti())


class SendPoikkeusluokkaTesti(unittest.TestCase):
    ENV = {"TELEGRAM_TOKEN": "1:T", "TELEGRAM_CHAT_ID": "42", "PROFIILI_POLKU": "/opt/agentscope/paivakatsaus/profiili/p.md",
           "LLM_BASE_URL": "http://x.test/v1", "LLM_API_KEY": "k"}

    def test_lukkovirhe_on_oma_luokka_joka_perii_sendvirheen_mutta_ei_estettya(self):
        self.assertTrue(issubclass(send.SendLukkoVirhe, send.SendVirhe))
        self.assertFalse(issubclass(send.SendLukkoVirhe, send.SendEstetty))

    def test_laheta_nostaa_sendlukkovirheen_kun_kirjoitus_epaonnistuu_viestin_lahdettya(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            kutsut = []
            with mock.patch.object(send, "_kirjoita_lukko", side_effect=OSError("x")), self.assertRaises(send.SendLukkoVirhe) as ctx:
                send.laheta("viesti", env=self.ENV, http=lambda u, r: kutsut.append(1) or {"ok": True}, arkisto=d, nyt=NYT)
            self.assertEqual(len(kutsut), 1)                                                 # viesti lahti
            self.assertIn("lahetettiin", str(ctx.exception))
            self.assertNotIn("1:T", str(ctx.exception))


class PoistumiskooditTesti(unittest.TestCase):
    def test_vakiot_ovat_eri_arvoja(self):
        koodit = (run.OK, run.VIRHE, run.KULUKATTO, run.LAHETETTY_ILMAN_LUKKOA, run.KAYTTOVIRHE)
        self.assertEqual(koodit, (0, 1, 2, 3, 64))
        self.assertEqual(len(set(koodit)), len(koodit))

    def test_argparse_kayttovirhe_ei_ole_kulukatto(self):
        for argv in (["--chat-id", "1"], ["--tuntematon"], ["extra"]):
            with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit) as ctx:
                run.main(argv)
            self.assertEqual(ctx.exception.code, run.KAYTTOVIRHE, msg=argv)
            self.assertNotEqual(ctx.exception.code, run.KULUKATTO)

    def test_ohje_lippu_poistuu_nollalla(self):
        with mock.patch("sys.stdout", io.StringIO()), self.assertRaises(SystemExit) as ctx:
            run.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)

    def test_readme_dokumentoi_koodit_ja_lukkovirheen_korjauksen(self):
        readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
        for pala in ("Poistumiskoodit", "| 0 |", "| 1 |", "| 2 |", "| 3 |", "| 64 |", "kulukatto", "lukko_kirjoitus_epaonnistui", "touch"):
            self.assertIn(pala, readme, msg=pala)


if __name__ == "__main__":
    unittest.main()
