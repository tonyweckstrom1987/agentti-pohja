"""Testit isanta/aivo-harjoitus/lisaa-zap.sh: syntaksi, kuiva-ajo, pakolliset parametrit, tila.

Turvallisuus (sama kuin test_lisaa_skannerit.py): testi ei koskaan anna valitsinta --aja, ja
skripti ajetaan PATHilla ilman isannan komentoja (pct, nft, curl). Kuiva-ajossa aja() vain tulostaa.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KANSIO = Path(__file__).resolve().parent.parent / "isanta" / "aivo-harjoitus"
SKRIPTI = KANSIO / "lisaa-zap.sh"
ESIMERKKI = KANSIO / "asetukset.esimerkki"

LINUX = sys.platform.startswith("linux") and all(shutil.which(x) for x in ("bash", "flock", "tee"))
TESTI_NIMIPALVELIN = "198.51.100.53"


def _ymparisto(tmp):
    bindir = Path(tmp) / "bin"
    bindir.mkdir()
    for nimi in ("bash", "sh", "flock", "tee", "mktemp", "date", "sed", "grep", "awk",
                 "printf", "cat", "env", "dirname", "id", "chmod", "mkdir", "rm", "head", "sleep", "ls"):
        p = shutil.which(nimi)
        if p:
            os.symlink(p, bindir / nimi)
    env = dict(os.environ)
    env["PATH"] = str(bindir)
    env["AIVO_KONTIT_DIR"] = tmp
    env["NIMIPALVELIN"] = TESTI_NIMIPALVELIN
    return env


def _aja(args, env=None):
    return subprocess.run(["bash", str(SKRIPTI), *args], capture_output=True, text=True, env=env)


class TestLisaaZap(unittest.TestCase):
    def test_syntaksi(self):
        r = subprocess.run(["bash", "-n", str(SKRIPTI)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_suoritettava(self):
        self.assertTrue(os.access(SKRIPTI, os.X_OK))

    def test_puuttuva_ajo_rc2(self):
        r = _aja(["--asetukset", str(ESIMERKKI), "--kuiva"])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    @unittest.skipUnless(LINUX, "vaatii bash/flock/tee")
    def test_puuttuva_tila_virhe(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _aja(["--asetukset", str(ESIMERKKI), "--ajo", "128"], env=_ymparisto(tmp))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    @unittest.skipUnless(LINUX, "vaatii bash/flock/tee")
    def test_kuiva_ajo_lapi(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _aja(["--asetukset", str(ESIMERKKI), "--ajo", "128", "--kuiva"], env=_ymparisto(tmp))
            out = r.stdout + r.stderr
            self.assertEqual(r.returncode, 0, out)
            self.assertIn("ennen-zap-", out)
            self.assertIn("ZAP_2.17.0_Linux.tar.gz", out)          # pinnattu versio
            self.assertIn("default-jre-headless", out)             # Java apt-ikkunasta
            self.assertIn("pct push", out)                          # ei kontin verkkoa, pushataan
            self.assertIn("/root/zap.tgz", out)
            self.assertIn("203.0.113.200:443 estetty", out)         # eristystodennus
            self.assertIn("pct rollback 128 ennen-zap-", out)

    @unittest.skipUnless(LINUX, "vaatii bash/flock/tee")
    def test_kuiva_ei_aja_oikeita_komentoja(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _aja(["--asetukset", str(ESIMERKKI), "--ajo", "128", "--kuiva"], env=_ymparisto(tmp))
            for rivi in (r.stdout + r.stderr).splitlines():
                self.assertFalse(rivi.startswith("+ pct") or rivi.startswith("+ nft") or rivi.startswith("+ curl"),
                                 f"kuivassa ajettiin oikea komento: {rivi}")

    def test_sha256_pinnattu(self):
        teksti = SKRIPTI.read_text(encoding="utf-8")
        self.assertIn("efe799aaa3627db683b43f00c9c210aea0b75c00cc8f0a0f0434d12bb3ddde5a", teksti)

    def test_ei_kovakoodattua_osoitetta(self):
        teksti = SKRIPTI.read_text(encoding="utf-8")
        self.assertNotIn("10.100.0.", teksti)


if __name__ == "__main__":
    unittest.main()
