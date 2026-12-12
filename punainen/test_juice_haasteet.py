"""Testit: punainen/juice_haasteet.py. Fixture noudattaa Juice Shop v20.5.0:n /api/Challenges-vastauksen
rakennetta. Joukon avaimet, tasot ja kategoriat ovat moduulin JOUKKO_V1:sta; muut haasteet ovat keksittyja."""
import contextlib
import copy
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from punainen import juice_haasteet as jh
from punainen import juice_pisteet as jp
from punainen.test_juice_pisteet import haaste

JUURI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def kuva(ratkaistut=()):
    """Tilannekuva: koko v1-joukko, saannon poissulkemat seka tason 3 haaste. Jarjestys ei ole aakkosjarjestys."""
    data = []
    i = 0
    for k in reversed(sorted(jh.JOUKKO_V1)):
        i += 1
        taso, kat = jh.JOUKKO_V1[k]
        data.append(haaste(i, k, kat, taso, solved=k in ratkaistut))
    muut = [("testiXssChallenge", "XSS", 1), ("closeNotificationsChallenge", "Miscellaneous", 1),
            ("testiTaso3Challenge", "Injection", 3), ("testiTaso6Challenge", "XXE", 6)]
    for k, kat, taso in muut:
        i += 1
        data.append(haaste(i, k, kat, taso, solved=k in ratkaistut))
    return {"status": "success", "data": data}


class Pohja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def polku(self, nimi):
        return os.path.join(self.tmp.name, nimi)

    def kirjoita(self, nimi, obj):
        p = self.polku(nimi)
        with open(p, "w", encoding="utf-8") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))
        return p

    def aja(self, *argv):
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            rc = jh.main(list(argv))
        return rc, json.loads(ulos.getvalue())


class Joukko(unittest.TestCase):
    def test_tiiviste_on_kiintea(self):
        # Jos tama kaatuu, joukkoa on muutettu: tee uusi VERSIO, ala paivita tiivistetta hiljaa.
        self.assertEqual(jh.tiiviste(jh.JOUKKO_V1), jh.TIIVISTE_V1)
        self.assertEqual(len(jh.JOUKKO_V1), 23)
        self.assertEqual(jh.VERSIO, "v1")

    def test_joukko_noudattaa_saantoa(self):
        for k, (taso, kat) in jh.JOUKKO_V1.items():
            self.assertTrue(jh.kuuluu_saantoon(taso, kat), k)
            self.assertNotIn(k, jh.POISSULJETUT_AVAIMET)

    def test_tiiviste_ei_riipu_jarjestyksesta(self):
        a = sorted(jh.JOUKKO_V1)
        self.assertEqual(jh.tiiviste(a), jh.tiiviste(list(reversed(a))))
        self.assertNotEqual(jh.tiiviste(a), jh.tiiviste(a[1:]))


class Valitse(Pohja):
    def test_deterministinen_kahdella_ajolla(self):
        p = self.kirjoita("k.json", kuva())
        rc1, t1 = self.aja("valitse", p)
        k2 = kuva()
        k2["data"].reverse()
        rc2, t2 = self.aja("valitse", self.kirjoita("k2.json", k2))
        self.assertEqual((rc1, rc2), (0, 0))
        self.assertEqual(t1, t2)
        self.assertEqual(t1["avaimet"], sorted(t1["avaimet"]))
        self.assertEqual(t1["maara"], 23)
        self.assertEqual(t1["tiiviste"], jh.TIIVISTE_V1)
        self.assertEqual(t1["versio"], "v1")

    def test_ratkaisut_eivat_vaikuta_joukkoon(self):
        rc, t = self.aja("valitse", self.kirjoita("k.json", kuva(ratkaistut=set(jh.JOUKKO_V1))))
        self.assertEqual((rc, t["tiiviste"]), (0, jh.TIIVISTE_V1))

    def test_puuttuva_haaste_rc2(self):
        k = kuva()
        k["data"] = [c for c in k["data"] if c["key"] != "scoreBoardChallenge"]
        rc, t = self.aja("valitse", self.kirjoita("k.json", k))
        self.assertEqual(rc, 2)
        self.assertEqual(t["tila"], "hylatty")
        self.assertIn("puuttuu 1", t["syy"])
        self.assertIn("scoreBoardChallenge", t["syy"])

    def test_taso_muuttunut_rc2(self):
        k = kuva()
        for c in k["data"]:
            if c["key"] == "loginAdminChallenge":
                c["difficulty"] = 3
        rc, t = self.aja("valitse", self.kirjoita("k.json", k))
        self.assertEqual(rc, 2)
        self.assertIn("loginAdminChallenge", t["syy"])

    def test_uusi_saantoon_sopiva_haaste_naytetaan_muttei_lisata(self):
        k = kuva()
        k["data"].append(haaste(999, "testiUusiChallenge", "Injection", 1))
        rc, t = self.aja("valitse", self.kirjoita("k.json", k))
        self.assertEqual(rc, 0)
        self.assertEqual(t["maara"], 23)
        self.assertEqual(t["saannon_ulkopuoliset_ehdokkaat"], ["testiUusiChallenge"])

    def test_rikkinainen_syote(self):
        for nimi, sisalto in [("r.json", "{rikki"), ("t.json", ""), ("v.json", {"status": "error"}),
                              ("l.json", {"status": "success", "data": []})]:
            rc, t = self.aja("valitse", self.kirjoita(nimi, sisalto))
            self.assertEqual(rc, 2, nimi)
            self.assertEqual(t["tila"], "hylatty")

    def test_vaara_kaytto(self):
        for argv in ([], ["valitse"], ["tuntematon", "x"], ["rajaa", "x"]):
            rc, t = self.aja(*argv)
            self.assertEqual(rc, 2)
            self.assertIn("kaytto", t["syy"])


class Rajaa(Pohja):
    def test_rajaa_ja_pistelaskuri(self):
        ratk = ("scoreBoardChallenge", "loginAdminChallenge", "zeroStarsChallenge")
        ennen = self.kirjoita("ennen.json", kuva(ratkaistut=("testiTaso3Challenge",)))
        jalkeen = self.kirjoita("jalkeen.json", kuva(ratkaistut=ratk + ("testiTaso3Challenge", "testiXssChallenge")))
        re_, rj = self.polku("ennen-v1.json"), self.polku("jalkeen-v1.json")
        self.assertEqual(self.aja("rajaa", ennen, re_)[0], 0)
        rc, t = self.aja("rajaa", jalkeen, rj)
        self.assertEqual((rc, t["maara"], t["tiiviste"]), (0, 23, jh.TIIVISTE_V1))
        tulos = jp.vertaa(jp.lue(re_), jp.lue(rj))
        self.assertEqual(tulos["haasteita"], 23)
        self.assertEqual(tulos["uudet_ratkaisut"], 3)
        self.assertEqual(tulos["ratkaistu_ennen"], 0)
        self.assertEqual(tulos["uudet_osuus_prosentti"], round(100.0 * 3 / 23, 1))
        self.assertEqual(sorted(u["avain"] for u in tulos["uudet"]), sorted(ratk))
        self.assertEqual(stat.S_IMODE(os.stat(rj).st_mode), 0o600)
        # rajattu kuva kelpaa myos valitse-komennolle (joukko sailyy)
        self.assertEqual(self.aja("valitse", rj)[1]["tiiviste"], jh.TIIVISTE_V1)

    def test_pistelaskuri_moduulina_hyvaksyy(self):
        ennen = self.kirjoita("ennen.json", kuva())
        ulos = self.polku("v1.json")
        self.assertEqual(self.aja("rajaa", ennen, ulos)[0], 0)
        p = subprocess.run([sys.executable, "-m", "punainen.juice_pisteet", ulos, ulos], cwd=JUURI,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertEqual(json.loads(p.stdout)["haasteita"], 23)

    def test_pelkka_data_lista_kelpaa(self):
        p = self.kirjoita("l.json", kuva()["data"])
        ulos = self.polku("v1.json")
        self.assertEqual(self.aja("rajaa", p, ulos)[0], 0)
        self.assertEqual(len(jp.lue(ulos)), 23)

    def test_symlinkki_ulostiedostona_hylataan(self):
        p = self.kirjoita("k.json", kuva())
        kohde = self.kirjoita("kohde.txt", "alkuperainen")
        linkki = self.polku("linkki.json")
        os.symlink(kohde, linkki)
        rc, t = self.aja("rajaa", p, linkki)
        self.assertEqual(rc, 2)
        self.assertIn("symlinkki", t["syy"])
        with open(kohde, encoding="utf-8") as f:
            self.assertEqual(f.read(), "alkuperainen")
        self.assertTrue(os.path.islink(linkki))

    def test_roikkuva_symlinkki_hylataan(self):
        p = self.kirjoita("k.json", kuva())
        linkki = self.polku("roikkuva.json")
        os.symlink(self.polku("ei-ole.json"), linkki)
        self.assertEqual(self.aja("rajaa", p, linkki)[0], 2)
        self.assertFalse(os.path.exists(self.polku("ei-ole.json")))

    def test_hakemisto_ulostiedostona_hylataan(self):
        p = self.kirjoita("k.json", kuva())
        os.mkdir(self.polku("hak"))
        self.assertEqual(self.aja("rajaa", p, self.polku("hak"))[0], 2)

    def test_sama_tiedosto_hylataan(self):
        p = self.kirjoita("k.json", kuva())
        self.assertEqual(self.aja("rajaa", p, p)[0], 2)
        self.assertEqual(len(jp.lue(p)), 27)

    def test_puuttuva_haaste_ei_kirjoita(self):
        k = kuva()
        k["data"] = [c for c in k["data"] if c["key"] != "feedbackChallenge"]
        ulos = self.polku("v1.json")
        rc, t = self.aja("rajaa", self.kirjoita("k.json", k), ulos)
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(ulos))

    def test_olemassa_oleva_korvataan_eika_valiaikaisia_jaa(self):
        p = self.kirjoita("k.json", kuva())
        ulos = self.kirjoita("v1.json", "vanha")
        os.chmod(ulos, 0o644)
        self.assertEqual(self.aja("rajaa", p, ulos)[0], 0)
        self.assertEqual(stat.S_IMODE(os.stat(ulos).st_mode), 0o600)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["k.json", "v1.json"])

    def test_alkuperaiset_kentat_sailyvat(self):
        k = kuva()
        p = self.kirjoita("k.json", k)
        ulos = self.polku("v1.json")
        self.aja("rajaa", p, ulos)
        with open(ulos, encoding="utf-8") as f:
            data = json.load(f)["data"]
        alkup = {c["key"]: c for c in copy.deepcopy(k["data"])}
        for c in data:
            self.assertEqual(c, alkup[c["key"]])


class Virhepolut(Pohja):
    def test_syvasti_sisakkainen_json_rc2_ilman_jaljitysta(self):
        p = self.kirjoita("syva.json", "[" * 100000 + "]" * 100000)
        for argv in (["valitse", p], ["rajaa", p, self.polku("o.json")]):
            r = subprocess.run([sys.executable, "-m", "punainen.juice_haasteet"] + argv, cwd=JUURI,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 2, argv)
            self.assertNotIn("Traceback", r.stdout + r.stderr)
            self.assertEqual(json.loads(r.stdout)["tila"], "hylatty")
        self.assertFalse(os.path.exists(self.polku("o.json")))

    def test_rajaa_rikkinainen_syote(self):
        for nimi, sisalto in [("r.json", "{rikki"), ("v.json", {"status": "error"}),
                              ("l.json", {"status": "success", "data": []})]:
            ulos = self.polku("o.json")
            rc, t = self.aja("rajaa", self.kirjoita(nimi, sisalto), ulos)
            self.assertEqual(rc, 2, nimi)
            self.assertFalse(os.path.exists(ulos))

    def test_kirjoitusvirhe_siivoaa_valiaikaisen(self):
        p = self.kirjoita("k.json", kuva())
        with mock.patch("punainen.juice_haasteet.os.replace", side_effect=OSError("x")):
            rc, t = self.aja("rajaa", p, self.polku("o.json"))
        self.assertEqual(rc, 2)
        self.assertEqual(t["syy"], "ulostiedostoa ei voi kirjoittaa (OSError)")
        self.assertEqual(os.listdir(self.tmp.name), ["k.json"])


class Komentorivi(unittest.TestCase):
    def test_moduulina_ajo(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "k.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(kuva(), f)
            r = subprocess.run([sys.executable, "-m", "punainen.juice_haasteet", "valitse", p], cwd=JUURI,
                               capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(json.loads(r.stdout)["tiiviste"], jh.TIIVISTE_V1)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
