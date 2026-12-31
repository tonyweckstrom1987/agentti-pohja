"""Testit isanta/aivo-harjoitus/lisaa-skannerit.sh: syntaksi, kuiva-ajo, pakolliset parametrit, tila.

Turvallisuus (sama kuin test_aivo_harjoitus_skriptit.py): testi ei koskaan anna valitsinta --aja,
ja skripti ajetaan PATHilla, josta isannan hallintakomennot (pct, nft, ...) on piilotettu. Silloin
yhteiset.sh ei tunnista Proxmox-isantaa, vain luku -tarkistukset ohitetaan nakyvasti ja aja() vain
tulostaa komennot. Lokit menevat valiaikaiseen kansioon (AIVO_KONTIT_DIR).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KANSIO = Path(__file__).resolve().parent.parent / "isanta" / "aivo-harjoitus"
SKRIPTI = KANSIO / "lisaa-skannerit.sh"
ESIMERKKI = KANSIO / "asetukset.esimerkki"

LINUX = sys.platform.startswith("linux") and all(shutil.which(x) for x in ("bash", "flock", "tee"))

# Naita ei saa loytya testin PATHista: puuttuminen pitaa skriptin kuivana ja sivuvaikutuksettomana.
PIILOTETUT = {"pct", "qm", "pvesm", "nft", "iptables", "ip", "sysctl", "ifup", "ifdown", "systemctl"}
# Mallin NIMIPALVELIN on tyhja (Tonyn avoin paatos); annetaan RFC 5737 -osoite, joka kelpaa vain kuivaan.
TESTI_NIMIPALVELIN = "198.51.100.53"


def _ymparisto(tmp):
    """PATH ilman isantakomentoja + valiaikainen lokikansio + NIMIPALVELIN kuivaa varten."""
    bindir = Path(tmp) / "bin"
    bindir.mkdir()
    for nimi in ("bash", "sh", "flock", "tee", "mktemp", "date", "sed", "grep", "awk",
                 "printf", "cat", "env", "dirname", "id", "chmod", "mkdir", "rm", "head", "sleep"):
        p = shutil.which(nimi)
        if p:
            os.symlink(p, bindir / nimi)
    for kielletty in PIILOTETUT:
        if shutil.which(kielletty):
            # varmista ettei se vuoda PATHiin: ei linkiteta
            pass
    env = dict(os.environ)
    env["PATH"] = str(bindir)
    env["AIVO_KONTIT_DIR"] = tmp
    env["NIMIPALVELIN"] = TESTI_NIMIPALVELIN
    return env


def _aja(args, env=None):
    return subprocess.run(["bash", str(SKRIPTI), *args], capture_output=True, text=True, env=env)


class TestLisaaSkannerit(unittest.TestCase):
    def test_syntaksi(self):
        r = subprocess.run(["bash", "-n", str(SKRIPTI)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_suoritettava(self):
        self.assertTrue(os.access(SKRIPTI, os.X_OK), "skriptin pitaa olla suoritettava")

    def test_puuttuva_ajo_rc2(self):
        r = _aja(["--asetukset", str(ESIMERKKI), "--kuiva"])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    @unittest.skipUnless(LINUX, "vaatii bash/flock/tee")
    def test_puuttuva_tila_virhe(self):
        # NIMIPALVELIN annetaan ymparistosta, jotta ajo etenee tilan tarkistukseen (aloita) asti.
        with tempfile.TemporaryDirectory() as tmp:
            env = _ymparisto(tmp)
            r = _aja(["--asetukset", str(ESIMERKKI), "--ajo", "128"], env=env)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    @unittest.skipUnless(LINUX, "vaatii bash/flock/tee")
    def test_kuiva_ajo_lapi(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _ymparisto(tmp)
            r = _aja(["--asetukset", str(ESIMERKKI), "--ajo", "128", "--kuiva"], env=env)
            out = r.stdout + r.stderr
            self.assertEqual(r.returncode, 0, out)
            # Asennusikkuna avataan ja suljetaan, snapshot ennen, oletusskannerit, eristystodennus.
            self.assertIn("nft add element inet aivo_ajoverkko asennus", out)
            self.assertIn("nft delete element inet aivo_ajoverkko asennus", out)
            self.assertIn("apt-get install -y --no-install-recommends nikto sqlmap", out)
            self.assertIn("ennen-skannerit-", out)
            self.assertIn("203.0.113.200:443 estetty", out)
            self.assertIn("pct rollback 128 ennen-skannerit-", out)

    @unittest.skipUnless(LINUX, "vaatii bash/flock/tee")
    def test_kuiva_ei_aja_oikeita_komentoja(self):
        # Kuivassa ei saa nakya "+ pct" (todellinen ajo), vain "KUIVA + ...".
        with tempfile.TemporaryDirectory() as tmp:
            env = _ymparisto(tmp)
            r = _aja(["--asetukset", str(ESIMERKKI), "--ajo", "128", "--kuiva"], env=env)
            for rivi in (r.stdout + r.stderr).splitlines():
                self.assertFalse(rivi.startswith("+ pct") or rivi.startswith("+ nft"),
                                 f"kuivassa ajettiin oikea komento: {rivi}")

    def test_ei_kovakoodattua_osoitetta(self):
        # Osoitteet luetaan asetuksista, ei kovakoodata skriptiin.
        teksti = SKRIPTI.read_text(encoding="utf-8")
        self.assertNotIn("10.100.0.", teksti, "ajoverkon osoitetta ei saa kovakoodata")

    def test_zap_ei_oletuksena(self):
        # ZAP ei ole Debianin paketti -> ei saa olla oletus-SKANNERIT-listalla.
        teksti = SKRIPTI.read_text(encoding="utf-8")
        self.assertNotIn("zaproxy", teksti.split("SKANNERIT=${SKANNERIT:-")[1].split("}")[0])


if __name__ == "__main__":
    unittest.main()
