"""sivu-salli vale-pct:ta vasten: rivi syntyy, avainkansion oikeudet eivat muutu, huonot syotteet hylataan."""
import os
import stat
import subprocess
import tempfile
import unittest

SKRIPTI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sivu-salli")
# Vale-pct ajaa kontin komennon paikallisesti niin, etta /etc/hakusovitin osoittaa koehakemistoon.
VALE_PCT = """#!/bin/sh
shift 5
komento=$(printf '%s' "$1" | sed "s#/etc/hakusovitin#$KOE/hakusovitin#g; s#chown root:hakusovitin#true#")
exec sh -c "$komento"
"""


class SivuSalli(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.koe = self._t.name
        self.kansio = os.path.join(self.koe, "hakusovitin")
        os.mkdir(self.kansio)
        os.chmod(self.kansio, 0o750)
        os.mkdir(os.path.join(self.koe, "bin"))
        pct = os.path.join(self.koe, "bin", "pct")
        with open(pct, "w", encoding="ascii") as f:
            f.write(VALE_PCT)
        os.chmod(pct, 0o755)

    def aja(self, *argumentit, lokaali=None):
        ymp = dict(os.environ, KOE=self.koe, PATH=os.path.join(self.koe, "bin") + os.pathsep + os.environ["PATH"])
        if lokaali is not None:
            ymp.update(LC_ALL=lokaali, LANG=lokaali)
        return subprocess.run(["sh", SKRIPTI, *argumentit], env=ymp, capture_output=True, text=True, timeout=20)

    def oikeudet(self, polku):
        return stat.S_IMODE(os.stat(polku).st_mode)

    def test_rivi_lisataan_ja_kansion_oikeudet_sailyvat(self):
        for url in ("https://example.org/", "https://example.org/b?c=d"):
            r = self.aja(url, "1")
            self.assertEqual(r.returncode, 0, r.stderr)
        lista = os.path.join(self.kansio, "sivu-sallitut")
        with open(lista, encoding="ascii") as f:
            self.assertEqual([x.split(" ", 1)[1] for x in f.read().splitlines()],
                             ["https://example.org/", "https://example.org/b?c=d"])
        self.assertEqual(self.oikeudet(lista), 0o640)
        self.assertEqual(self.oikeudet(self.kansio), 0o750)

    def test_puuttuva_kansio_on_virhe_eika_sita_luoda(self):
        os.rmdir(self.kansio)
        r = self.aja("https://example.org/")
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("Sallittu", r.stdout)
        self.assertFalse(os.path.exists(self.kansio))

    def test_muut_kuin_tulostuvat_ascii_merkit_hylataan(self):
        for url in ("https://\u00e4.example/", "https://example.org/\tx", "https://example.org/\nhttps://b.example/",
                    "https://example.org/\n", "https://example.org/\x7f"):
            r = self.aja(url, "1")
            self.assertEqual(r.returncode, 2, repr(url))
            self.assertIn("ASCII", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.kansio, "sivu-sallitut")))

    def test_kelvollinen_osoite_kelpaa_lokaalista_riippumatta(self):
        for lokaali in ("C", "C.UTF-8", "en_US.UTF-8", "fi_FI.UTF-8"):
            r = self.aja("https://example.org/a-b_c~d?e=f&g=%20#h", "1", lokaali=lokaali)
            self.assertEqual(r.returncode, 0, (lokaali, r.stderr))

    def test_tr_virhe_hylkaa_osoitteen(self):
        # Jos merkkitarkistuksen tr epaonnistuu, osoitetta ei saa hyvaksya (fail closed).
        tr = os.path.join(self.koe, "bin", "tr")
        with open(tr, "w", encoding="ascii") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(tr, 0o755)
        r = self.aja("https://example.org/", "1")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.kansio, "sivu-sallitut")))

    def test_huonot_syotteet(self):
        for arg in (["http://example.org/"], [], ["https://a b/"], ["https://example.org/", "0"], ["https://example.org/", "x"]):
            self.assertEqual(self.aja(*arg).returncode, 2, arg)


if __name__ == "__main__":
    unittest.main()
