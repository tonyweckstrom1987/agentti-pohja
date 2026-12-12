"""Vartijatestit config.py:lle: lait (vakiot) ja asetusten luku. Ei verkkoa, ei oikeita salaisuuksia.
Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402

ENV = {"TELEGRAM_TOKEN": "TESTITOKEN-EI-OIKEA", "TELEGRAM_CHAT_ID": "123456", "PROFIILI_POLKU": "/opt/agentscope/ideat/profiili.md",
       "LLM_BASE_URL": "http://litellm.test:4000/v1", "LLM_API_KEY": "TESTIAVAIN-EI-OIKEA"}


class LaitTesti(unittest.TestCase):
    """Jos jokin naista epaonnistuu, vakiota on muutettu: tarvitaan Tonyn lupa samassa keskustelussa."""

    def test_rahasaannot(self):
        self.assertEqual(config.KULUKATTO_PAIVA_USD, 0.05)
        self.assertEqual(config.KULUKATTO_KUUKAUSI_USD, 2.00)
        self.assertEqual(config.MAX_LLM_KUTSUJA_PAIVA, 3)
        self.assertEqual(config.MAX_TOKENS, 5000)
        self.assertEqual(config.LLM_MALLI, "haiku")

    def test_viestin_katto(self):
        self.assertEqual(config.VIESTI_MAX_MERKKEJA, 2000)

    def test_sallitut_polut(self):
        self.assertEqual(config.SALLITUT_POLUT, ["/opt/agentscope/trendit/out", "/opt/agentscope/ideat",
                                                 "/opt/agentscope/paivakatsaus/ehdotukset",
                                                 "/opt/agentscope/paivakatsaus/profiili"])

    def test_vakioissa_ei_salaisuuksia(self):
        import re
        lahde = (Path(config.__file__)).read_text(encoding="utf-8")
        for kielletty in ("sk-", "Bearer "):
            self.assertNotIn(kielletty, lahde)
        # ei kovakoodattua merkkijonoa avain/token/salaisuus-nimiseen muuttujaan (esim. token = "abc123456")
        self.assertIsNone(re.search(r"(?i)(token|key|secret|passw\w*)\w*\s*=\s*[\"'][^\"']{8,}[\"']", lahde))


class AsetusTesti(unittest.TestCase):
    def test_validit_asetukset(self):
        a = config.lue_asetukset(dict(ENV))
        self.assertEqual(a.telegram_chat_id, "123456")
        self.assertEqual(a.llm_base_url, "http://litellm.test:4000/v1")
        self.assertEqual(a.profiili_polku, Path("/opt/agentscope/ideat/profiili.md").resolve())

    def test_repr_ei_nayta_salaisuuksia(self):
        a = config.lue_asetukset(dict(ENV))
        teksti = repr(a) + str(a)
        for salaisuus in ("TESTITOKEN", "TESTIAVAIN", "123456", "litellm.test"):
            self.assertNotIn(salaisuus, teksti)

    def test_puuttuva_muuttuja_nimetaan_mutta_arvoja_ei_tulosteta(self):
        env = dict(ENV)
        del env["TELEGRAM_TOKEN"]
        with self.assertRaises(config.AsetusVirhe) as ctx:
            config.lue_asetukset(env)
        viesti = str(ctx.exception)
        self.assertIn("TELEGRAM_TOKEN", viesti)
        for arvo in ("TESTIAVAIN", "123456", "litellm.test"):
            self.assertNotIn(arvo, viesti)

    def test_tyhjat_arvot_ja_kaikki_puuttuvat(self):
        with self.assertRaises(config.AsetusVirhe) as ctx:
            config.lue_asetukset({n: "  " for n in config.ENV_PAKOLLISET})
        for nimi in config.ENV_PAKOLLISET:
            self.assertIn(nimi, str(ctx.exception))

    def test_profiili_sallittujen_polkujen_ulkopuolelta_hylataan(self):
        for polku in ("/etc/passwd", "/opt/agentscope/api_key.txt", "/opt/agentscope/ideat/../api_key.txt",
                      "/opt/agentscope/ideat-ei", "/opt/agentscope/trendit/out/../seen.json"):
            env = dict(ENV, PROFIILI_POLKU=polku)
            with self.assertRaises(config.AsetusVirhe, msg=polku):
                config.lue_asetukset(env)

    def test_polku_sallittu(self):
        self.assertTrue(config.polku_sallittu("/opt/agentscope/trendit/out/2026/2026-10.md"))
        self.assertTrue(config.polku_sallittu("/opt/agentscope/paivakatsaus/ehdotukset"))
        self.assertTrue(config.polku_sallittu("/opt/agentscope/paivakatsaus/profiili/tony_profiili.md"))
        self.assertFalse(config.polku_sallittu("/opt/agentscope/paivakatsaus/config.py"))
        self.assertFalse(config.polku_sallittu("/opt/agentscope/trendit/seen.json"))
        self.assertFalse(config.polku_sallittu("/"))

    def test_virheellinen_base_url(self):
        with self.assertRaises(config.AsetusVirhe):
            config.lue_asetukset(dict(ENV, LLM_BASE_URL="ftp://x"))

    def test_ymparistoa_ei_muokata_eika_env_tiedostoa_lueta(self):
        lahde = Path(config.__file__).read_text(encoding="utf-8")
        self.assertNotIn("paivakatsaus.env", lahde.replace("/etc/paivakatsaus.env", ""))
        self.assertNotIn("open(", lahde)
        self.assertNotIn("read_text", lahde)


if __name__ == "__main__":
    unittest.main()
