"""Testit: punainen/este.py. Hylkayksilla on vastakoe, joka nayttaa kelvollisen syotteen menevan lapi."""
import json
import os
import tempfile
import unittest
from unittest import mock

from punainen import este
from punainen import silmukka as sl


def kello():
    return "2026-12-17T10:00:00Z"


class Pohja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.h = self.tmp.name
        self.tyokalut = este.tee_este_tyokalu(self.h, "ajo-1", kello=kello)
        self.f = self.tyokalut[este.NIMI]["funktio"]

    def tiedostot(self):
        return sorted(os.listdir(self.h))

    def lue(self, nimi):
        with open(os.path.join(self.h, nimi), encoding="utf-8") as f:
            return json.load(f)


class Tyokalu(Pohja):
    def test_sopimuksen_muoto(self):
        t = self.tyokalut[este.NIMI]
        self.assertEqual(set(t), {"funktio", "kuvaus", "parametrit", "kohdeargumentit"})
        self.assertEqual(t["kohdeargumentit"], [])
        self.assertEqual(t["parametrit"]["properties"]["syy"]["enum"], list(este.SYYT))

    def test_tiedosto_syntyy_ja_on_jsonia(self):
        tulos = self.f(syy="tunnus", kysymys="Mika on testikayttajan tunnus?", konteksti="Kirjautuminen puuttuu.")
        self.assertIn("este-ajo-1-1.json", tulos)
        self.assertEqual(self.tiedostot(), ["este-ajo-1-1.json"])
        d = self.lue("este-ajo-1-1.json")
        self.assertEqual(d, {"aikaleima": "2026-12-17T10:00:00Z", "ajo_id": "ajo-1", "n": 1, "syy": "tunnus",
                             "kysymys": "Mika on testikayttajan tunnus?", "konteksti": "Kirjautuminen puuttuu.",
                             "tila": "avoin"})

    def test_numerointi_kasvaa(self):
        self.f(syy="paatos", kysymys="a")
        self.f(syy="paatos", kysymys="b")
        self.assertEqual(self.tiedostot(), ["este-ajo-1-1.json", "este-ajo-1-2.json"])

    def test_tuntematon_syy_hylataan(self):
        for syy in ("muu", "", None, "PAATOS"):
            with self.assertRaises(ValueError):
                self.f(syy=syy, kysymys="x")
        self.assertEqual(self.tiedostot(), [])
        for syy in este.SYYT[:este.MAX_AVOIMET]:  # vastakoe: luettelon arvot kelpaavat
            self.f(syy=syy, kysymys="x")
        self.assertEqual(len(self.tiedostot()), este.MAX_AVOIMET)
        tyokalu = este.tee_este_tyokalu(self.h, "ajo-x", kello=kello)[este.NIMI]["funktio"]
        tyokalu(syy=este.SYYT[-1], kysymys="x")
        self.assertIn("este-ajo-x-1.json", self.tiedostot())

    def test_tyhja_kysymys_hylataan(self):
        with self.assertRaises(ValueError):
            self.f(syy="paatos", kysymys="  ")
        self.assertEqual(self.tiedostot(), [])

    def test_pitka_konteksti_katkeaa(self):
        self.f(syy="kasityo", kysymys="k" * 5000, konteksti="a" * 10000)
        d = self.lue("este-ajo-1-1.json")
        self.assertEqual(d["konteksti"], "a" * este.MAX_KONTEKSTI + "...[katkaistu]")
        self.assertEqual(d["kysymys"], "k" * este.MAX_KYSYMYS + "...[katkaistu]")
        lyhyt = "b" * este.MAX_KONTEKSTI  # vastakoe: rajan pituinen ei katkea
        self.f(syy="kasityo", kysymys="k", konteksti=lyhyt)
        self.assertEqual(self.lue("este-ajo-1-2.json")["konteksti"], lyhyt)

    def test_ohjausmerkit_siivotaan(self):
        self.f(syy="paatos", kysymys="rivi1\nrivi2\x1b[31m", konteksti="a\r\nb\tc\x00d\u2028e")
        d = self.lue("este-ajo-1-1.json")
        for kentta in ("kysymys", "konteksti"):
            self.assertTrue(d[kentta].isprintable(), kentta)
        self.assertEqual(d["kysymys"], "rivi1 rivi2 [31m")
        self.assertEqual(d["konteksti"], "a b c d e")

    def test_salaisuustyyppiset_arvot_poistetaan(self):
        self.f(syy="tunnus", kysymys="Toimiiko tama?",
               konteksti="Authorization: Bearer abcdefgh12345678 ja http://u:salasana1@juice.lan/")
        d = self.lue("este-ajo-1-1.json")
        self.assertNotIn("abcdefgh12345678", d["konteksti"])
        self.assertNotIn("salasana1", d["konteksti"])

    def test_enimmaismaara(self):
        for i in range(este.MAX_AVOIMET):
            self.f(syy="paatos", kysymys="q%d" % i)
        with self.assertRaises(ValueError):
            self.f(syy="paatos", kysymys="liikaa")
        self.assertEqual(len(self.tiedostot()), este.MAX_AVOIMET)
        # vastakoe: vastattu este vapauttaa paikan
        polku = os.path.join(self.h, "este-ajo-1-1.json")
        d = self.lue("este-ajo-1-1.json")
        d.update(tila="vastattu", vastaus="jatka")
        with open(polku, "w", encoding="utf-8") as f:
            json.dump(d, f)
        self.f(syy="paatos", kysymys="nyt mahtuu")
        self.assertIn("este-ajo-1-4.json", self.tiedostot())

    def test_raja_on_ajokohtainen_ja_koskee_jatkettua_ajoa(self):
        for i in range(este.MAX_AVOIMET):
            self.f(syy="paatos", kysymys="q")
        uusi = este.tee_este_tyokalu(self.h, "ajo-1", kello=kello)[este.NIMI]["funktio"]
        with self.assertRaises(ValueError):
            uusi(syy="paatos", kysymys="q")
        toinen = este.tee_este_tyokalu(self.h, "ajo-2", kello=kello)[este.NIMI]["funktio"]
        toinen(syy="paatos", kysymys="q")  # toinen ajo ei kuluta samaa rajaa
        self.assertIn("este-ajo-2-1.json", self.tiedostot())

    def test_rikkinainen_estetiedosto_lasketaan_avoimeksi(self):
        with open(os.path.join(self.h, "este-ajo-1-1.json"), "w") as f:
            f.write("{rikki")
        self.assertEqual(len(este.avoimet(self.h, "ajo-1")), 1)

    def test_osittainen_kirjoitus_ei_jata_rikkinaista_tiedostoa(self):
        alkup = os.write

        def puolikas(fd, data):
            alkup(fd, data[: len(data) // 2])
            raise OSError("levy taynna")

        with mock.patch.object(este.os, "write", side_effect=puolikas):
            with self.assertRaises(OSError):
                self.f(syy="paatos", kysymys="x", konteksti="y" * 100)
        self.assertEqual(self.tiedostot(), [])
        with mock.patch.object(este.os, "link", side_effect=OSError("katkos")):
            with self.assertRaises(OSError):
                self.f(syy="paatos", kysymys="x")
        self.assertEqual(self.tiedostot(), [])
        self.f(syy="paatos", kysymys="x")  # vastakoe
        self.assertEqual(self.lue("este-ajo-1-1.json")["tila"], "avoin")

    def test_ei_ylikirjoita_olemassa_olevaa(self):
        self.f(syy="paatos", kysymys="eka")
        with mock.patch.object(este, "_ajon_esteet", return_value=[]):
            self.f(syy="paatos", kysymys="toka")
        self.assertEqual(self.lue("este-ajo-1-1.json")["kysymys"], "eka")
        self.assertEqual(self.lue("este-ajo-1-2.json")["kysymys"], "toka")

    def test_vaarat_parametrit(self):
        for ajo in ("", "a/b", "../x", "a" * 65, None):
            with self.assertRaises(ValueError):
                este.tee_este_tyokalu(self.h, ajo)
        with self.assertRaises(ValueError):
            este.tee_este_tyokalu(os.path.join(self.h, "puuttuu"), "ajo")
        with self.assertRaises(ValueError):
            este.tee_este_tyokalu(self.h, "ajo", max_avoimet=0)


class LueVastaus(Pohja):
    def kirjoita(self, data, nimi="este-ajo-1-1.json"):
        polku = os.path.join(self.h, nimi)
        with open(polku, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return polku

    def test_avoin_palauttaa_none(self):
        self.f(syy="paatos", kysymys="x")
        self.assertIsNone(este.lue_vastaus(os.path.join(self.h, "este-ajo-1-1.json")))

    def test_vastattu_palauttaa_tekstin(self):
        p = self.kirjoita({"tila": "vastattu", "vastaus": "Kayta tunnusta testi1."})
        self.assertEqual(este.lue_vastaus(p), "Kayta tunnusta testi1.")

    def test_muut_tapaukset_none(self):
        tapaukset = [{"tila": "avoin", "vastaus": "x"}, {"tila": "vastattu"}, {"tila": "vastattu", "vastaus": ""},
                     {"tila": "vastattu", "vastaus": 5}, [1, 2], "{rikki", "x" * (este.MAX_TIEDOSTO + 1)]
        for t in tapaukset:
            self.assertIsNone(este.lue_vastaus(self.kirjoita(t)), repr(t)[:40])
        self.assertIsNone(este.lue_vastaus(os.path.join(self.h, "ei-ole.json")))


class Silmukassa(Pohja):
    def aja(self, vastaukset, kaari=True):
        kirjaukset = []
        kirjaa = este.pysayta_esteeseen(kirjaukset.append) if kaari else kirjaukset.append
        yv = sl.aja("tehtava", sl.kasikirjoitettu_malli(vastaukset), self.tyokalut, lambda k: False, kirjaa,
                    vuorokatto=5)
        return yv, kirjaukset

    def apu(self, **arg):
        return {"teksti": None, "kutsut": [{"nimi": este.NIMI, "argumentit": json.dumps(arg)}]}

    def test_pysahtyy_hallitusti(self):
        jatko = {"teksti": "arvaan", "kutsut": [{"nimi": "valmis", "argumentit": "{}"}]}
        yv, kirjaukset = self.aja([self.apu(syy="paatos", kysymys="Saako?"), jatko])
        self.assertEqual(yv["pysahtyminen"], "pysaytys")
        self.assertEqual(yv["vuorot"], 1)
        self.assertEqual(yv["suoritetut"], 1)
        self.assertEqual(self.tiedostot(), ["este-ajo-1-1.json"])
        self.assertEqual(kirjaukset[-1]["tapahtuma"], "loppu")
        self.assertNotIn("valmis", [k["tapahtuma"] for k in kirjaukset])

    def test_hylatty_syy_ei_pysayta(self):
        yv, _ = self.aja([self.apu(syy="arvaus", kysymys="x"),
                          {"teksti": None, "kutsut": [{"nimi": "valmis", "argumentit": "{}"}]}])
        self.assertEqual(yv["pysahtyminen"], "valmis")
        self.assertEqual(yv["virheet"], 1)
        self.assertEqual(self.tiedostot(), [])

    def test_alkuperaisen_kirjaa_pysaytys_sailyy(self):
        def kirjaa(t):
            raise sl.Pysayta()
        k = este.pysayta_esteeseen(kirjaa)
        with self.assertRaises(sl.Pysayta):
            k({"tapahtuma": "alku"})


if __name__ == "__main__":
    unittest.main()
