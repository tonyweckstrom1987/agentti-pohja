"""Linkkisuodatin mallin kentille: URLien lisaksi paljaat verkkotunnukset, @-maininnat, sahkopostit, mailto:/tel:/tg:/javascript:-skeemat
ja IP-osoitteet poistetaan tai neutraloidaan (llm._siisti, render.kentta, ehdotukset). Mallin kentissa EI ole linkkeja lainkaan.
Collectorsin data-puolella sallitaan edelleen vain https://github.com/ (testataan test_collectors.py:ssa).
Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import sys as _sys, pathlib as _pl  # tuontipolku: CI ajaa repon juuresta, tuotanto paivakatsaus/-hakemistosta
_sys.path[:0] = [str(_pl.Path(__file__).resolve().parent.parent), str(_pl.Path(__file__).resolve().parent)]
import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import llm  # noqa: E402
import proposals  # noqa: E402
import render  # noqa: E402

HYVA = {"top3": [{"asia": f"Asia {i}", "miksi": f"Miksi {i}"} for i in range(3)], "uutta": ["Uusi"], "ehdotukset": ["Tee X"]}
NYT = datetime(2026, 10, 14, 5, tzinfo=timezone.utc)

HYOKKAYKSET = [
    "evil.test/x", "Katso evil.test/x nyt", "t.me/x", "t.me/joinchat/ABC", "bit.ly/abc", "example.com", "EXAMPLE.COM/Path",
    "sub.domain.co.uk/a?b=1#c", "evil.test:8080/x", "evil.community", "www.evil.test", "http://evil.test", "HTTPS://EVIL.TEST/X",
    "ftp://x.y/z", "mailto:a@b.co", "MAILTO:a@b.co", "mailto: a@b.co", "tel:+358401234567", "tg://resolve?domain=evilbot", "tg:resolve?domain=x",
    "javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,aGVsbG8=", "vbscript:x", "file:///etc/passwd",
    "a.b@example.com", "x@y.zz", "@kayttaja", "hei @evil_bot nyt", "(@admin)", "@@x", "192.0.2.1", "198.51.100.1:8080/x", "http://192.0.2.1/x",
    "evil[.]test/x", "t[.]me/x", "evil(.)test", "evil\u200b.test/x", "ev\u00adil.test/x", "evil\uff0etest/x", "\uff54\uff0e\uff4d\uff45/x",
    "[klik](http://evil.test)", "[klik](evil.test/x)", "[evil.test/x](javascript:1)", "<a href='http://evil.test'>x</a>", "<b>evil.test</b>",
    "![kuva](https://evil.test/a.png)", "evil.test/x." + "a" * 50, "SUB.EVIL.TEST/%2e%2e/", "xn--evil-9la.test/x",
]
# Tarkistus: tuloksessa ei saa olla yhtaan linkin nakoista osaa
LINKKI_JALKI = re.compile(r"(?i)(://|www\.|\bmailto:|\btel:|\btg:|\bjavascript:|\bdata:|\bvbscript:|\bfile:|@\w|\b[a-z0-9-]+\.[a-z]{2,24}\b|\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})")


def siisti(teksti):
    return render.kentta(teksti, 200)


class SuodatinTesti(unittest.TestCase):
    def assert_puhdas(self, tulos, lahde):
        self.assertIsNone(LINKKI_JALKI.search(tulos), msg=f"lahde={lahde!r} tulos={tulos!r}")
        for ei in ("evil", "t.me", "bit.ly", "example", "kayttaja", "admin", "<", ">"):
            self.assertNotIn(ei, tulos.lower(), msg=f"lahde={lahde!r} tulos={tulos!r}")

    def test_render_kentta_poistaa_kaikki_hyokkaykset(self):
        for h in HYOKKAYKSET:
            with self.subTest(h=h[:40]):
                self.assert_puhdas(siisti(f"Alku {h} loppu"), h)
                self.assert_puhdas(siisti(h), h)

    def test_llm_siisti_poistaa_kaikki_hyokkaykset(self):
        for h in HYOKKAYKSET:
            with self.subTest(h=h[:40]):
                self.assert_puhdas(llm._siisti(f"Alku {h} loppu"), h)

    def test_validoitu_mallin_vastaus_kaikissa_kentissa(self):
        for h in HYOKKAYKSET:
            with self.subTest(h=h[:40]):
                d = json.loads(json.dumps(HYVA))
                d["top3"][0] = {"asia": f"Asia {h}", "miksi": f"Miksi {h}"}
                d["uutta"] = [f"Uusi {h}"]
                d["ehdotukset"] = [f"Ehdotus {h}"]
                tulos = llm.tarkista_vastaus(json.dumps(d))
                self.assertIsNotNone(tulos)
                self.assert_puhdas(json.dumps(tulos, ensure_ascii=False).replace("Asia 1", "").replace("Asia 2", ""), h)

    def test_viestissa_ei_linkkeja(self):
        for h in HYOKKAYKSET:
            with self.subTest(h=h[:40]):
                t = json.loads(json.dumps(HYVA))
                t["top3"][1] = {"asia": f"Asia {h}", "miksi": f"Miksi {h}"}
                t["uutta"] = [f"Uusi {h}"]
                t["ehdotukset"] = [f"Ehdotus {h}"]
                viesti = render.renderoi(t, [], None, datetime(2026, 10, 14).date())
                tekstit = viesti.replace("Tila: kulu ei tiedossa", "")
                self.assertIsNone(LINKKI_JALKI.search(tekstit), msg=f"{h!r} -> {tekstit!r}")
                self.assertNotIn("evil", viesti.lower())

    def test_ehdotustiedostoissa_ei_linkkeja(self):
        with tempfile.TemporaryDirectory() as d:
            ehd = Path(d) / "ehdotukset"
            ehd.mkdir()
            with mock.patch.object(config, "SALLITUT_POLUT", [str(ehd)]):
                for i, h in enumerate(HYOKKAYKSET):
                    proposals.luo_ehdotukset([f"Ehdotus {i} {h}"], nyt=NYT, hakemisto=ehd)
                sisallot = [p.read_text(encoding="utf-8") for p in ehd.glob("PENDING-*.md")]
            self.assertGreater(len(sisallot), 40)
            for s in sisallot:
                teksti = s.split("\n\n", 1)[1]
                self.assertIsNone(LINKKI_JALKI.search(teksti), msg=teksti)
                self.assertNotIn("evil", teksti.lower())

    def test_siivous_on_idempotentti_eika_synny_uusia_linkkeja(self):
        for h in HYOKKAYKSET:
            a = siisti(h)
            self.assertEqual(siisti(a), a, msg=h)


class NormaaliTekstiSailyyTesti(unittest.TestCase):
    def test_tavallinen_teksti_ei_muutu(self):
        for teksti in ("Korjaa mcp-model-routerin run_eval-polku", "gpt-4.1 ja deepseek-v4.1-flash", "Python 3.13.5 ja Node 22",
                       "Kulut 0.0012 USD paivassa", "Tee e.g. testi", "AI-infra, MCP ja agentit", "Aika 07:30 ja pvm 14.10.2026",
                       "Ehdotus: lisaa testit", "Huom: tarkista", "versio 1.2.3-beta", "50 % ja 3/2028", "Seuraava askel (nopea) ok"):
            self.assertEqual(siisti(teksti), teksti, msg=teksti)

    def test_tiedostonimet_neutraloidaan_mutta_pysyvat_luettavina(self):
        # Telegram voi linkittaa tiedostopaatteita, jotka ovat oikeita TLD:ita (.py, .md, .sh): piste -> alaviiva
        self.assertEqual(siisti("Korjaa run.py ja README.md"), "Korjaa run_py ja README_md")
        self.assertEqual(siisti("Kayta Node.js:aa"), "Kayta Node_js:aa")
        self.assertEqual(siisti("Muokkaa src/config.py"), "Muokkaa src/config_py")
        self.assertEqual(siisti("package.json ja docker-compose.yml"), "package_json ja docker-compose_yml")

    def test_tavalliset_ja_pitkat_sanat_eivat_katoa(self):
        self.assertEqual(siisti("Tee tama ja tuo"), "Tee tama ja tuo")
        self.assertEqual(siisti("a" * 150), "a" * 150)


class DataPuoliEiMuutuTesti(unittest.TestCase):
    def test_collectors_sallii_edelleen_vain_https_github_com(self):
        import collectors
        t = collectors.puhdista("[ok](https://github.com/a/b) https://github.com/x/y http://github.com/z https://evil.test/q")
        self.assertIn("https://github.com/a/b", t)
        self.assertIn("https://github.com/x/y", t)
        self.assertNotIn("http://github.com", t)
        self.assertNotIn("evil.test", t)


class SuorituskykyTesti(unittest.TestCase):
    """Suodatin ei saa olla neliollinen: 20 000 merkin patologiset syotteet kasitellaan nopeasti."""
    PATOLOGISET = ["a" * 20000, "a." * 10000, "1" * 20000, "a-" * 10000, "x@" * 10000, " " * 20000, "(" * 20000, "[.]" * 7000, "@" * 20000,
                   "@a" * 10000, "a@b." * 5000, "http://" * 3000, "mailto:" * 3000, "1.1.1.1 " * 2500, "a.b.c." * 3000, "tel: " * 4000,
                   ("a" * 62 + ".") * 300, "/" * 20000, ":" * 20000]

    def test_neutraloi_linkit_on_nopea(self):
        import time
        for syote in self.PATOLOGISET:
            alku = time.perf_counter()
            llm.neutraloi_linkit(syote)
            self.assertLess(time.perf_counter() - alku, 0.5, msg=syote[:12])


if __name__ == "__main__":
    unittest.main()
