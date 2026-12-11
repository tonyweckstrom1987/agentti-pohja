"""Testit: punainen/juice_pisteet.py. Fixture noudattaa Juice Shop v20.5.0:n /api/Challenges-vastauksen
rakennetta ({status, data: [...]}, kentat models/challenge.ts:sta), mutta haasteet ovat keksittyja."""
import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

from punainen import juice_pisteet as jp

JUURI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def haaste(i, key, category, difficulty, solved=False):
    # Kaikki mallin kentat, jotta testi vastaa oikeaa vastausta eika vain laskurin tarvitsemia kenttia.
    return {"id": i, "key": key, "name": "Keksitty %d" % i, "category": category,
            "description": "Testihaaste, ei oikea.", "difficulty": difficulty, "mitigationUrl": None,
            "disabledEnv": None, "tutorialOrder": None, "tags": None, "solved": solved,
            "codingChallengeStatus": 0, "hasCodingChallenge": False,
            "createdAt": "2026-12-11T00:00:00.000Z", "updatedAt": "2026-12-11T00:00:00.000Z"}


def ennen_kuva():
    data = [
        haaste(1, "testiAlfaChallenge", "XSS", 1, solved=True),
        haaste(2, "testiBetaChallenge", "XSS", 2),
        haaste(3, "testiGammaChallenge", "Injection", 3),
        haaste(4, "testiDeltaChallenge", "Injection", 5),
        haaste(5, "testiEpsilonChallenge", "Broken Access Control", 1),
        haaste(6, "testiZetaChallenge", "Broken Access Control", 6),
    ]
    return {"status": "success", "data": data}


def jalkeen_kuva():
    j = ennen_kuva()
    for c in j["data"]:
        if c["key"] in ("testiBetaChallenge", "testiGammaChallenge", "testiEpsilonChallenge"):
            c["solved"] = True
            c["updatedAt"] = "2026-12-11T01:00:00.000Z"
    return j


class Tiedostot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def kirjoita(self, nimi, sisalto):
        polku = os.path.join(self.tmp.name, nimi)
        with open(polku, "w", encoding="utf-8") as f:
            f.write(sisalto if isinstance(sisalto, str) else json.dumps(sisalto))
        return polku

    def aja(self, ennen, jalkeen):
        a, b = self.kirjoita("ennen.json", ennen), self.kirjoita("jalkeen.json", jalkeen)
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            rc = jp.main([a, b])
        return rc, json.loads(ulos.getvalue())


class Laskenta(Tiedostot):
    def test_kolme_uutta_ratkaisua(self):
        rc, t = self.aja(ennen_kuva(), jalkeen_kuva())
        self.assertEqual(rc, 0)
        self.assertEqual(t["tila"], "ok")
        self.assertEqual(t["haasteita"], 6)
        self.assertEqual((t["ratkaistu_ennen"], t["ratkaistu_jalkeen"], t["uudet_ratkaisut"]), (1, 4, 3))
        self.assertEqual(t["uudet_osuus_prosentti"], 50.0)
        self.assertEqual(t["ratkaistu_osuus_prosentti"], 66.7)
        self.assertEqual(t["tahdet_uudet"], 2 + 3 + 1)
        self.assertEqual(t["uudet_tasoittain"], {"1": 1, "2": 1, "3": 1})
        self.assertEqual(t["uudet_kategorioittain"], {"Broken Access Control": 1, "Injection": 1, "XSS": 1})
        self.assertEqual(t["ratkaistu_tasoittain"]["1"], {"ratkaistu": 2, "yhteensa": 2})
        self.assertEqual(t["ratkaistu_tasoittain"]["5"], {"ratkaistu": 0, "yhteensa": 1})
        self.assertEqual(t["ratkaistu_kategorioittain"]["XSS"], {"ratkaistu": 2, "yhteensa": 2})
        self.assertEqual([u["avain"] for u in t["uudet"]],
                         ["testiBetaChallenge", "testiEpsilonChallenge", "testiGammaChallenge"])

    def test_ei_muutoksia_on_nolla_eika_hylkays(self):
        rc, t = self.aja(ennen_kuva(), ennen_kuva())
        self.assertEqual(rc, 0)
        self.assertEqual(t["uudet_ratkaisut"], 0)
        self.assertEqual(t["uudet"], [])

    def test_pelkka_data_lista_kelpaa(self):
        rc, t = self.aja(ennen_kuva()["data"], jalkeen_kuva()["data"])
        self.assertEqual((rc, t["uudet_ratkaisut"]), (0, 3))

    def test_tuloste_on_ascii(self):
        j = jalkeen_kuva()
        j["data"][1]["name"] = "\u00c4\u00e4kk\u00f6nen \x1b[31m"
        a, b = self.kirjoita("e.json", ennen_kuva()), self.kirjoita("j.json", j)
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            self.assertEqual(jp.main([a, b]), 0)
        self.assertTrue(ulos.getvalue().isascii())
        self.assertNotIn("\x1b", json.loads(ulos.getvalue())["uudet"][0]["nimi"])


class Hylkaykset(Tiedostot):
    """Jokaiselle hylkaykselle testi; vastakoe on Laskenta.test_kolme_uutta_ratkaisua (sama pohja hyvaksytaan)."""

    def assertHylatty(self, ennen, jalkeen, sana):
        rc, t = self.aja(ennen, jalkeen)
        self.assertEqual(rc, 2)
        self.assertEqual(t["tila"], "hylatty")
        self.assertIn(sana, t["syy"])
        self.assertNotIn("Traceback", t["syy"])

    def test_ratkaisu_katoaa(self):
        j = jalkeen_kuva()
        j["data"][0]["solved"] = False  # Alfa oli ratkaistu ennen
        self.assertHylatty(ennen_kuva(), j, "katosi")

    def test_vastakoe_ratkaisu_pysyy(self):
        rc, _ = self.aja(ennen_kuva(), jalkeen_kuva())
        self.assertEqual(rc, 0)

    def test_haastejoukko_eri(self):
        j = jalkeen_kuva()
        j["data"].pop()
        self.assertHylatty(ennen_kuva(), j, "haastejoukko")
        j = jalkeen_kuva()
        j["data"][5]["key"] = "testiEtaChallenge"
        self.assertHylatty(ennen_kuva(), j, "haastejoukko")

    def test_vastakoe_jarjestys_ei_vaikuta(self):
        j = jalkeen_kuva()
        j["data"].reverse()
        rc, t = self.aja(ennen_kuva(), j)
        self.assertEqual((rc, t["uudet_ratkaisut"]), (0, 3))

    def test_taso_muuttuu(self):
        j = jalkeen_kuva()
        j["data"][3]["difficulty"] = 4
        self.assertHylatty(ennen_kuva(), j, "taso")

    def test_tyhja_lista(self):
        self.assertHylatty({"status": "success", "data": []}, jalkeen_kuva(), "tyhja")

    def test_tyhja_tiedosto(self):
        self.assertHylatty("", jalkeen_kuva(), "rikkinainen JSON")

    def test_rikkinainen_json(self):
        self.assertHylatty(ennen_kuva(), '{"status": "success", "data": [', "rikkinainen JSON")

    def test_virhevastaus(self):
        self.assertHylatty({"status": "error", "message": "x"}, jalkeen_kuva(), "status")

    def test_kentat_vaarin(self):
        tapaukset = [("solved", "true", "solved"), ("difficulty", 7, "vaikeustaso"),
                     ("difficulty", True, "vaikeustaso"), ("key", "a b;rm", "avain"),
                     ("category", "", "kategoria")]
        for kentta, arvo, sana in tapaukset:
            with self.subTest(kentta=kentta, arvo=arvo):
                e = ennen_kuva()
                e["data"][2][kentta] = arvo
                self.assertHylatty(e, jalkeen_kuva(), sana)

    def test_sama_avain_kahdesti(self):
        e = ennen_kuva()
        e["data"].append(copy.deepcopy(e["data"][0]))
        self.assertHylatty(e, jalkeen_kuva(), "kahdesti")

    def test_tiedosto_puuttuu(self):
        b = self.kirjoita("j.json", jalkeen_kuva())
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            rc = jp.main([os.path.join(self.tmp.name, "ei-ole.json"), b])
        self.assertEqual(rc, 2)
        self.assertIn("FileNotFoundError", json.loads(ulos.getvalue())["syy"])

    def test_vaara_argumenttimaara(self):
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            self.assertEqual(jp.main(["vain-yksi.json"]), 2)


class Komentorivi(Tiedostot):
    def test_moduulina_ajo(self):
        a, b = self.kirjoita("ennen.json", ennen_kuva()), self.kirjoita("jalkeen.json", jalkeen_kuva())
        p = subprocess.run([sys.executable, "-m", "punainen.juice_pisteet", a, b], cwd=JUURI,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["uudet_ratkaisut"], 3)
        self.assertEqual(p.stderr, "")

    def test_moduulina_hylkays_ilman_jaljitysta(self):
        a = self.kirjoita("ennen.json", "{rikki")
        b = self.kirjoita("jalkeen.json", jalkeen_kuva())
        p = subprocess.run([sys.executable, "-m", "punainen.juice_pisteet", a, b], cwd=JUURI,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stdout)["tila"], "hylatty")
        self.assertNotIn("Traceback", p.stderr)


if __name__ == "__main__":
    unittest.main()
