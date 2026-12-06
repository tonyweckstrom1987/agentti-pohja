"""Tulosikkuna oikean aivo.kontekstiraja-arviomallin kanssa (R6 tiivistys). Testidata on keksittya.

aivo/agentti-kansion testit eivat saa tuoda aivo-moduuleja (rakennevartija test_agentti_tyokalut), joten
kontekstirajan kanssa testataan tassa."""
import math
import unittest

from aivo import kontekstiraja
from aivo.agentti import tulosikkuna as ti
from aivo.agentti.test_tulosikkuna import JARJESTELMA, PROFIILI, SUUNNITELMA, TEHTAVA, _lista, _taydet


class TulosikkunaKontekstiraja(unittest.TestCase):
    def test_arvio_on_kontekstirajan_malli(self):
        viestit = _lista(5)
        merkit = kontekstiraja.viestien_merkit(viestit)
        self.assertEqual(ti.arvioi_tokenit(viestit, kontekstiraja), kontekstiraja.arvioi_tokenit(merkit))
        self.assertEqual(ti.arvioi_tokenit(viestit, kontekstiraja), math.ceil(merkit / kontekstiraja.MERKKIA_PER_TOKEN))

    def test_raja_turvamarginaalilla(self):
        viestit = _lista(5)
        arvio = ti.arvioi_tokenit(viestit, kontekstiraja)
        konteksti = arvio * 2
        while int(konteksti * (1 - kontekstiraja.MARGINAALI)) >= arvio:
            konteksti -= 1
        self.assertTrue(ti.pitaako_tiivistaa(viestit, konteksti, kontekstiraja))
        self.assertFalse(ti.pitaako_tiivistaa(viestit, konteksti + 1, kontekstiraja))
        self.assertLess(konteksti, arvio / (1 - kontekstiraja.MARGINAALI) + 1)

    def test_40_askelta_rajan_ylittyessa(self):
        viestit = _lista(40)
        arvio = ti.arvioi_tokenit(viestit, kontekstiraja)
        tulos = ti.tiivista(viestit, konteksti_tokenit=arvio, arviomalli=kontekstiraja)
        self.assertEqual(tulos.tiivistetyt, 34)
        self.assertEqual(len(_taydet(tulos.viestit)), 6)
        self.assertEqual(tulos.viestit[:4], [JARJESTELMA, TEHTAVA, PROFIILI, SUUNNITELMA])
        self.assertFalse(ti.pitaako_tiivistaa(tulos.viestit, arvio, kontekstiraja))
        ennallaan = ti.tiivista(viestit, konteksti_tokenit=arvio * 2, arviomalli=kontekstiraja)
        self.assertEqual(ennallaan, ti.Tiivistys(viestit, 0))


if __name__ == "__main__":
    unittest.main()
