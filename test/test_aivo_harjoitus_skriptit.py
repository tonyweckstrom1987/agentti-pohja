"""Testit isanta/aivo-harjoitus/*.sh: syntaksi, kuiva-ajo, pakolliset parametrit ja tilan valinta.

Turvallisuus: testi ei koskaan anna valitsinta --aja. Lisaksi skriptit ajetaan PATHilla, josta
isannan hallintakomennot (pct, nft, ip, sysctl, ifup...) on piilotettu. Silloin yhteiset.sh ei
tunnista Proxmox-isantaa (PCT_ON tyhja), vain luku -tarkistukset ohitetaan nakyvasti ja aja()
vain tulostaa komennot. Lokit menevat valiaikaiseen kansioon (AIVO_KONTIT_DIR).
Esimerkkiparametrit: isanta/aivo-harjoitus/asetukset.esimerkki (vain RFC 5737 -osoitteita).
"""
import ipaddress
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KANSIO = Path(__file__).resolve().parent.parent / "isanta" / "aivo-harjoitus"

# Skriptit kayttavat Linux-tyokaluja (flock, mktemp, bash 4): muualla ohitetaan.
LINUX = sys.platform.startswith("linux") and all(shutil.which(x) for x in ("bash", "flock", "tee"))

# Naita ei saa loytya testin PATHista: niiden puuttuminen pitaa skriptit kuivina ja sivuvaikutuksettomina.
PIILOTETUT = {
    "pct", "qm", "pvesm", "pveam", "pvesh", "pvecm", "nft", "iptables", "ip6tables",
    "ip", "sysctl", "ifup", "ifdown", "ifreload", "modprobe", "systemctl",
}

ESIMERKKI = KANSIO / "asetukset.esimerkki"
# Mallin NIMIPALVELIN on tyhja (Tonyn avoin paatos). Testi antaa sen ymparistossa
# dokumentaatio-osoitteena (RFC 5737), joka kelpaa vain kuiva-ajoon.
TESTI_NIMIPALVELIN = "198.51.100.53"


# Esimerkkiparametrit luetaan asetukset.esimerkki-tiedostosta, jota skriptit lukevat myos
# itse (--asetukset). Tiedostossa on vain RFC 5737 -dokumentaatio-osoitteita.
def _esimerkkiasetukset():
    arvot = {}
    for rivi in ESIMERKKI.read_text(encoding="utf-8").splitlines():
        m = re.match(r'^([A-Z][A-Z0-9_]*)=(?:"([^"]*)"|(\S*))\s*$', rivi)
        if m:
            arvo = m.group(2) if m.group(2) is not None else m.group(3)
            if arvo:
                arvot[m.group(1)] = arvo
    return arvot


def _osoite(cidr):
    return cidr.split("/", 1)[0]


ASETUKSET = _esimerkkiasetukset()
VERKKO = dict(ASETUKSET, NIMIPALVELIN=TESTI_NIMIPALVELIN)
# Estotestit: konttien ja isannan osoitteet samasta mallista, muut dokumentointiosoitteita.
ESTO = {
    "AJO_CT": "124", "KOHDE_CT": "125", "AJO_IP": VERKKO["AJO_IP"], "KOHDE_IP": VERKKO["KOHDE_IP"],
    "VALITTAJA_PORTTI": "8765", "KIELLETTY_122": _osoite(VERKKO["OHJAUS_IP"]), "REITITIN": "198.51.100.1",
    "TAILNET": "198.51.100.100", "HAKUKONTTI": "198.51.100.120", "ISANTA": VERKKO["AJO_GW"],
    "INTERNET_IP": "203.0.113.1", "ESTO_PORTIT": "22",
}

# nimi -> (argumentit, ymparisto, pakolliset ymparistomuuttujat)
SKRIPTIT = {
    "luo-ajoverkko.sh": ([], VERKKO, [k for k in VERKKO if k != "INTERNET_TESTI"]),
    "peru-ajoverkko.sh": ([], {}, []),
    "luo-ajokontti.sh": (["--ajo", "124"], VERKKO, ["AJOSILTA", "AJO_IP", "AJO_GW", "NIMIPALVELIN", "INTERNET_TESTI"]),
    "luo-kohdekontti.sh": (["--kohde", "125"], VERKKO, ["KOHDESILTA", "KOHDE_IP", "KOHDE_GW", "INTERNET_TESTI"]),
    "lisaa-skannerit.sh": (["--ajo", "124"], VERKKO, ["AJOSILTA", "AJO_IP", "NIMIPALVELIN", "INTERNET_TESTI"]),
    "lisaa-zap.sh": (["--ajo", "124"], VERKKO, ["AJOSILTA", "AJO_IP", "NIMIPALVELIN", "INTERNET_TESTI"]),
    "puhdas.sh": (["--ajo", "124", "--kohde", "125"], VERKKO, ["AJOSILTA", "KOHDESILTA"]),
    "nollaa.sh": (["--ajo", "124", "--kohde", "125"], VERKKO,
                  ["AJOSILTA", "KOHDESILTA", "AJO_IP", "AJO_GW", "KOHDE_IP", "KOHDE_GW", "INTERNET_TESTI"]),
    "peru-kontit.sh": (["--ajo", "124", "--kohde", "125"], {}, []),
    "liita-122.sh": ([], VERKKO, ["OHJAUSSILTA", "OHJAUS_IP", "OHJAUS_GW", "AJO_IP", "KOHDE_IP"]),
    "estotestit.sh": ([], ESTO, ["AJO_CT", "KOHDE_CT", "AJO_IP", "KOHDE_IP", "VALITTAJA_PORTTI",
                                 "KIELLETTY_122", "REITITIN", "TAILNET", "HAKUKONTTI", "ISANTA"]),
}
KIRJASTO = "yhteiset.sh"  # ladataan muista skripteista, ei ajeta itsenaisesti
# Ajonaikaiset tyokalut (ei --kuiva/loki-sopimusta kuten SKRIPTIT): kuiva-testit ohittavat nama.
TYOKALUT = ("kohde-salli.sh",)

# Pakollinen komentoriviparametri: puuttuessaan ajon pitaa kaatua.
# Arvo: lista (argumentit, odotettu virheteksti).
PAKOLLISET_ARGUMENTIT = {
    "luo-ajokontti.sh": [([], "CT-numero")],
    "luo-kohdekontti.sh": [([], "CT-numero")],
    "lisaa-skannerit.sh": [([], "anna --ajo")],
    "lisaa-zap.sh": [([], "anna --ajo")],
    "puhdas.sh": [(["--kohde", "125"], "CT-numero"), (["--ajo", "124"], "CT-numero")],
    "nollaa.sh": [(["--ajo", "124"], "CT-numero"), (["--kohde", "125"], "CT-numero")],
    "peru-kontit.sh": [([], "anna --ajo")],
}


def _rajattu_path(kohde: Path) -> str:
    """Kokoaa kansioon symbolilinkit PATHin ohjelmiin, paitsi PIILOTETUT."""
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or not os.path.isdir(d):
            continue
        for nimi in os.listdir(d):
            if nimi in PIILOTETUT or (kohde / nimi).exists():
                continue
            p = os.path.join(d, nimi)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                (kohde / nimi).symlink_to(p)
    return str(kohde)


@unittest.skipUnless(LINUX, "vaatii Linuxin, bashin ja flockin")
class AivoHarjoitusSkriptit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._bin = tempfile.TemporaryDirectory()
        cls.path = _rajattu_path(Path(cls._bin.name))
        cls.bash = shutil.which("bash", path=cls.path)

    @classmethod
    def tearDownClass(cls):
        cls._bin.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.kontit = Path(self.tmp.name) / "aivo-kontit"

    def aja(self, nimi, argumentit, ymparisto):
        self.assertNotIn("--aja", argumentit, "testi ei saa koskaan ajaa --aja-tilaa")
        env = {"PATH": self.path, "HOME": self.tmp.name, "LANG": "C", "LC_ALL": "C",
               "AIVO_KONTIT_DIR": str(self.kontit)}
        env.update(ymparisto)
        return subprocess.run([self.bash, str(KANSIO / nimi), *argumentit], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)

    def test_kaikki_skriptit_ja_suoritusoikeus(self):
        loydetyt = sorted(p.name for p in KANSIO.glob("*.sh"))
        self.assertEqual(loydetyt, sorted([*SKRIPTIT, *TYOKALUT, KIRJASTO]))
        for nimi in loydetyt:
            with self.subTest(nimi=nimi):
                self.assertTrue(os.access(KANSIO / nimi, os.X_OK), "suoritusoikeus puuttuu")

    def test_bash_n(self):
        for nimi in [*SKRIPTIT, *TYOKALUT, KIRJASTO]:
            with self.subTest(nimi=nimi):
                r = subprocess.run([self.bash, "-n", str(KANSIO / nimi)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_testin_path_ei_sisalla_isannan_komentoja(self):
        for nimi in PIILOTETUT:
            self.assertIsNone(shutil.which(nimi, path=self.path), nimi)

    def test_kuiva_esimerkkiparametreilla(self):
        for nimi, (argumentit, ymparisto, _) in SKRIPTIT.items():
            with self.subTest(nimi=nimi):
                r = self.aja(nimi, [*argumentit, "--kuiva"], ymparisto)
                tuloste = r.stdout + r.stderr
                self.assertEqual(r.returncode, 0, tuloste[-2000:])
                self.assertIn("KUIVA", tuloste)
                # aja() tulostaa oikeassa ajossa "+ komento"; kuivana aina "KUIVA + komento".
                self.assertIsNone(re.search(r"^\+ ", tuloste, re.M), "kuiva-ajo ajoi komennon")
                lokit = list((self.kontit / "loki").glob(nimi[:-3] + ".*.txt"))
                self.assertEqual(len(lokit), 1, "loki ei syntynyt valiaikaiseen kansioon")

    def test_kirjasto_ei_aja_mitaan(self):
        r = self.aja(KIRJASTO, [], {})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout + r.stderr, "")
        self.assertFalse(self.kontit.exists())

    def test_pakollinen_ymparistomuuttuja_puuttuu(self):
        for nimi, (argumentit, ymparisto, pakolliset) in SKRIPTIT.items():
            for m in pakolliset:
                with self.subTest(nimi=nimi, puuttuu=m):
                    env = {k: v for k, v in ymparisto.items() if k != m}
                    r = self.aja(nimi, [*argumentit, "--kuiva"], env)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(m, r.stdout + r.stderr)

    def test_pakollinen_argumentti_puuttuu(self):
        for nimi, tapaukset in PAKOLLISET_ARGUMENTIT.items():
            for argumentit, viesti in tapaukset:
                with self.subTest(nimi=nimi, argumentit=argumentit):
                    r = self.aja(nimi, [*argumentit, "--kuiva"], SKRIPTIT[nimi][1])
                    self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertIn(viesti, r.stdout + r.stderr)

    def test_ilman_tilan_valintaa_kaatuu(self):
        for nimi, (argumentit, ymparisto, _) in SKRIPTIT.items():
            with self.subTest(nimi=nimi):
                r = self.aja(nimi, argumentit, ymparisto)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("--kuiva", r.stdout + r.stderr)
                self.assertNotIn("KUIVA +", r.stdout + r.stderr)

    def test_esimerkissa_vain_dokumentaatio_osoitteita(self):
        teksti = ESIMERKKI.read_text(encoding="utf-8")
        osoitteet = re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", teksti)
        self.assertTrue(osoitteet)
        sallitut = ("192.0.2.", "198.51.100.", "203.0.113.")
        for o in osoitteet:
            with self.subTest(osoite=o):
                self.assertTrue(o.startswith(sallitut), o)
        self.assertNotIn("NIMIPALVELIN", ASETUKSET, "mallin NIMIPALVELIN pitaa olla tyhja paikkamerkki")

    def test_kuiva_asetustiedostolla(self):
        # Kaikki arvot tiedostosta (--asetukset), ymparistosta vain NIMIPALVELIN.
        for nimi, (argumentit, ymparisto, _) in SKRIPTIT.items():
            if ymparisto is not VERKKO:
                continue
            with self.subTest(nimi=nimi):
                r = self.aja(nimi, ["--asetukset", str(ESIMERKKI), *argumentit, "--kuiva"],
                             {"NIMIPALVELIN": TESTI_NIMIPALVELIN})
                tuloste = r.stdout + r.stderr
                self.assertEqual(r.returncode, 0, tuloste[-2000:])
                self.assertIn("asetukset: " + str(ESIMERKKI), tuloste)
        r = self.aja("luo-ajoverkko.sh", ["--asetukset", str(ESIMERKKI), "--kuiva"],
                     {"NIMIPALVELIN": TESTI_NIMIPALVELIN})
        for avain in ("OHJAUS_IP", "AJO_IP", "KOHDE_IP"):
            self.assertIn("kontti " + ASETUKSET[avain], r.stdout)
        self.assertIn("ip daddr %s udp dport 53" % TESTI_NIMIPALVELIN, r.stdout)

    def test_nimipalvelin_puuttuu_kieltaytyy(self):
        # Mallin NIMIPALVELIN on tyhja: nft-saanto ja luo-ajokontti.sh:n tarkistus kayttavat
        # samaa arvoa, joten ilman sita molemmat kieltaytyvat paluukoodilla 2 ennen mitaan muuta.
        for nimi, argumentit in (("luo-ajoverkko.sh", []), ("luo-ajokontti.sh", ["--ajo", "124"])):
            with self.subTest(nimi=nimi):
                r = self.aja(nimi, ["--asetukset", str(ESIMERKKI), *argumentit, "--kuiva"], {})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("NIMIPALVELIN puuttuu", r.stdout + r.stderr)
                self.assertNotIn("KUIVA +", r.stdout + r.stderr)

    def test_asetustiedosto_virheet(self):
        polku = Path(self.tmp.name) / "asetukset"
        for sisalto, viesti in (("TUNTEMATON=1\n", "tuntematon asetus"),
                                ("AJO_IP=$(id)\n", "ei ole muotoa"),
                                ("AJOSILTA=vmbr6; id\n", "ei ole muotoa")):
            with self.subTest(sisalto=sisalto):
                polku.write_text(sisalto, encoding="utf-8")
                r = self.aja("luo-ajoverkko.sh", ["--asetukset", str(polku), "--kuiva"], VERKKO)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn(viesti, r.stdout + r.stderr)
        r = self.aja("luo-ajoverkko.sh", ["--asetukset", str(polku) + ".puuttuu", "--kuiva"], VERKKO)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("asetustiedostoa", r.stdout + r.stderr)

    def test_esimerkkiosoite_ei_kelpaa_aja_tilaan(self):
        # vaadi_osoite kutsutaan suoraan kirjastosta: skriptia ei ajeta --aja-tilassa.
        koodi = '. "$0"; TILA=$1; NIMIPALVELIN=$2; vaadi_osoite NIMIPALVELIN; echo hyvaksytty'
        env = {"PATH": self.path, "AIVO_KONTIT_DIR": str(self.kontit)}
        for tila, ip, odotus in (("--aja", TESTI_NIMIPALVELIN, 2), ("--kuiva", TESTI_NIMIPALVELIN, 0),
                                 ("--aja", "", 2), ("--aja", "300.1.1.1", 2)):
            with self.subTest(tila=tila, ip=ip):
                r = subprocess.run([self.bash, "-c", koodi, str(KANSIO / KIRJASTO), tila, ip], env=env,
                                   capture_output=True, text=True, timeout=30)
                self.assertEqual(r.returncode, odotus, r.stdout + r.stderr)

    def test_testi_ei_lue_osoitteita_sh_tiedostoista(self):
        # Osoitteet tulevat vain asetukset.esimerkki-tiedostosta, ei skriptien kommenteista.
        for nimi in [*SKRIPTIT, KIRJASTO]:
            with self.subTest(nimi=nimi):
                teksti = (KANSIO / nimi).read_text(encoding="utf-8")
                for avain in ("OHJAUS_IP", "AJO_IP", "KOHDE_IP", "AJO_GW"):
                    self.assertNotIn(_osoite(ASETUKSET[avain]), teksti)

    def test_liita_122_liitos_kuiva(self):
        # Liitos: uusi liitanta ohjaussiltaan ilman yhdyskaytavaa, net0:aan ei kosketa.
        r = self.aja("liita-122.sh", ["--kuiva"], VERKKO)
        tuloste = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, tuloste[-2000:])
        komennot = [x for x in tuloste.splitlines() if x.startswith("KUIVA + pct")]
        self.assertEqual(len(komennot), 3, komennot)
        self.assertIn("bridge=" + VERKKO["OHJAUSSILTA"], komennot[0])
        self.assertIn("ip=" + VERKKO["OHJAUS_IP"], komennot[0])
        for k in komennot:
            self.assertNotIn("gw=", k)
            self.assertNotIn("net0", k)
            self.assertNotIn("--delete", k)
        for k in komennot[1:]:
            self.assertIn("route replace", k)
            self.assertIn("via " + VERKKO["OHJAUS_GW"], k)

    def test_liita_122_reitit_ja_irrotus_kuiva(self):
        r = self.aja("liita-122.sh", ["--reitit", "--kuiva"], VERKKO)
        tuloste = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, tuloste[-2000:])
        self.assertNotIn("pct set", tuloste)
        self.assertEqual(tuloste.count("route replace"), 2)
        # Irrotus tarvitsee vain sillan nimen.
        r = self.aja("liita-122.sh", ["--irrota", "--kuiva"], {"OHJAUSSILTA": VERKKO["OHJAUSSILTA"]})
        tuloste = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, tuloste[-2000:])
        komennot = [x for x in tuloste.splitlines() if x.startswith("KUIVA + ")]
        self.assertEqual(len(komennot), 2, komennot)
        self.assertIn("pct set 122 --delete", komennot[0])
        self.assertNotIn("net0", komennot[0])
        self.assertIsNone(re.search(r"^\+ ", tuloste, re.M))
        r = self.aja("liita-122.sh", ["--irrota", "--kuiva"], {})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("OHJAUSSILTA puuttuu", r.stdout + r.stderr)

    def test_liita_122_parametrivirheet(self):
        for muutos, viesti in (({"OHJAUSSILTA": "vmbr4"}, "varattu"),
                               ({"OHJAUSSILTA": "eth0"}, "ei kelpaa"),
                               ({"OHJAUS_GW": VERKKO["AJO_GW"]}, "ei ole samassa aliverkossa"),
                               ({"OHJAUS_GW": _osoite(VERKKO["OHJAUS_IP"])}, "sama osoite"),
                               ({"OHJAUS_IP": _osoite(VERKKO["OHJAUS_IP"])}, "a.b.c.d/nn"),
                               ({"AJO_IP": VERKKO["OHJAUS_IP"]}, "paallekkain ohjausverkon"),
                               ({"OHJAUS_IP": _osoite(VERKKO["OHJAUS_IP"]) + "/24"}, "paallekkain ohjausverkon"),
                               ({"KOHDE_IP": VERKKO["AJO_IP"]}, "ajo- ja kohdeverkko ovat paallekkain"),
                               ({"KOHDE_IP": _osoite(VERKKO["KOHDE_IP"]) + "/31"}, "peite"),
                               ({"OHJAUSSILTA": "vmbr9", "ULOSSILTA": "vmbr9"}, "varattu"),
                               ({"CT_122": "12"}, "CT_122")):
            with self.subTest(muutos=muutos):
                r = self.aja("liita-122.sh", ["--kuiva"], dict(VERKKO, **muutos))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn(viesti, r.stdout + r.stderr)
                self.assertNotIn("KUIVA +", r.stdout + r.stderr)

    def kirjasto(self, koodi, *argumentit, syote=None):
        """Ajaa yhteiset.sh:n funktion suoraan (ei skriptia, ei --aja-tilaa)."""
        env = {"PATH": self.path, "AIVO_KONTIT_DIR": str(self.kontit), "LANG": "C", "LC_ALL": "C"}
        return subprocess.run([self.bash, "-c", '. "$0"; ' + koodi, str(KANSIO / KIRJASTO), *argumentit],
                              env=env, input=syote, capture_output=True, text=True, timeout=30)

    def test_luontikomennoissa_firewall_0(self):
        # firewall=1 kytkisi kontin sillaan valisillan fwbr<CT>i<N> ja fwpr-portin kautta.
        tapaukset = (("luo-ajokontti.sh", ["--ajo", "124"], "KUIVA + pct create"),
                     ("luo-kohdekontti.sh", ["--kohde", "125"], "KUIVA + pct create"),
                     ("liita-122.sh", [], "KUIVA + pct set"))
        for nimi, argumentit, alku in tapaukset:
            with self.subTest(nimi=nimi):
                r = self.aja(nimi, [*argumentit, "--kuiva"], VERKKO)
                tuloste = r.stdout + r.stderr
                self.assertEqual(r.returncode, 0, tuloste[-2000:])
                komennot = [x for x in tuloste.splitlines() if x.startswith(alku) and "bridge=" in x]
                self.assertEqual(len(komennot), 1, komennot)
                self.assertIn("firewall=0", komennot[0])
                self.assertNotIn("firewall=1", tuloste)
        for nimi in [*SKRIPTIT, KIRJASTO]:
            with self.subTest(lahde=nimi):
                for rivi in (KANSIO / nimi).read_text(encoding="utf-8").splitlines():
                    if "bridge=" in rivi and re.search(r"pct (create|set)|--net0", rivi):
                        self.assertIn("firewall=0", rivi)

    def test_palomuuri_hylataan(self):
        # tarkista_ei_palomuuria saa asetukset parametrina, joten pct:ta ei kutsuta.
        koodi = 'PCT_ON=1; tarkista_ei_palomuuria 999 "$1" && echo hyvaksytty'
        for net, odotus in (("net0: name=eth0,bridge=vmbr7,firewall=1,hwaddr=BC:24:11:00:00:01", 1),
                            ("net0: name=eth0,bridge=vmbr7,ip=192.0.2.2/26,firewall=1", 1),
                            ("net1: firewall=1,name=eth1,bridge=vmbr7", 1),
                            ("net0: name=eth0,bridge=vmbr7,firewall=0,hwaddr=BC:24:11:00:00:01", 0),
                            ("net0: name=eth0,bridge=vmbr7", 0)):
            with self.subTest(net=net):
                r = self.kirjasto(koodi, net)
                self.assertEqual(r.returncode, odotus, r.stdout + r.stderr)
                if odotus:
                    self.assertIn("firewall=1", r.stdout)
                else:
                    self.assertIn("hyvaksytty", r.stdout)
        # Valiliitantojen nimet: vain oman kontin fwbr/fwln/fwpr.
        r = self.kirjasto('printf "%s\\n" fwbr125i0 fwln125i0 fwpr125p0 fwbr1250i0 veth125i0 fwpr12p0 tap125i0 '
                          '| grep -E "$(palomuuriportti_re 125)"')
        self.assertEqual(r.stdout.split(), ["fwbr125i0", "fwln125i0", "fwpr125p0"], r.stderr)

    def test_estotestit_tarkistavat_palomuurin(self):
        r = self.aja("estotestit.sh", ["--kuiva"], ESTO)
        tuloste = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, tuloste[-2000:])
        for ct in (ESTO["AJO_CT"], ESTO["KOHDE_CT"]):
            self.assertIn("CT%s: firewall=0 ja sillan portit" % ct, tuloste)
            self.assertIn("vain veth%si0" % ct, tuloste)
        teksti = (KANSIO / "estotestit.sh").read_text(encoding="utf-8")
        self.assertIn("firewall=1", teksti)
        self.assertIn("fwpr${id}p", teksti)

    def _pve_puu(self, viittaus=True):
        juuri = Path(self.tmp.name) / "nodes"
        (juuri / "n1" / "lxc").mkdir(parents=True)
        silta = "vmbr7" if viittaus else "vmbr8"
        (juuri / "n1" / "lxc" / "200.conf").write_text(
            "net0: name=eth0,bridge=%s,firewall=0,type=veth\n" % silta, encoding="utf-8")
        return juuri

    def test_siltaviittaus_ilman_virtuaalikoneita(self):
        # qemu-server-hakemistoa ei ole: vanha grep-ehto palautti 2 osumasta huolimatta.
        juuri = self._pve_puu()
        vanha = self.kirjasto('grep -lsE "bridge=vmbr7(,|$)" "$1"/*/lxc/*.conf "$1"/*/qemu-server/*.conf',
                              str(juuri))
        self.assertEqual(vanha.returncode, 2, "vian toisto: kirjaimellinen glob -> grep palauttaa 2")
        r = self.kirjasto('silta_viitattu vmbr7 "$1"', str(juuri))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("200.conf", r.stdout)
        r = self.kirjasto('silta_viitattu vmbr9 "$1"', str(juuri))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        # lxc.net.N.link -rivi tunnistetaan myos.
        (juuri / "n1" / "lxc" / "201.conf").write_text("lxc.net.0.link = vmbr9\n", encoding="utf-8")
        self.assertEqual(self.kirjasto('silta_viitattu vmbr9 "$1"', str(juuri)).returncode, 0)

    def test_siltaviittaus_ilman_asetustiedostoja_ei_lue_syotetta(self):
        # Tyhja lista ei saa paatya grepille: se lukisi silloin syotetta.
        juuri = Path(self.tmp.name) / "tyhja"
        juuri.mkdir()
        r = self.kirjasto('silta_viitattu vmbr7 "$1"', str(juuri), syote="bridge=vmbr7\n")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")

    def test_siltaviittaus_vm_ilman_kontteja(self):
        juuri = Path(self.tmp.name) / "nodes"
        (juuri / "n1" / "qemu-server").mkdir(parents=True)
        (juuri / "n1" / "qemu-server" / "300.conf").write_text("net0: virtio=BC:24:11:00:00:02,bridge=vmbr7\n",
                                                             encoding="utf-8")
        r = self.kirjasto('silta_viitattu vmbr7 "$1"', str(juuri))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("300.conf", r.stdout)

    def test_luo_ajoverkko_kayttaa_nullglob_tarkistusta(self):
        teksti = (KANSIO / "luo-ajoverkko.sh").read_text(encoding="utf-8")
        self.assertIn('silta_viitattu "$s"', teksti)
        # Kirjaimellinen glob grepin argumenttina ei saa palata yhteenkaan skriptiin.
        for nimi in [*SKRIPTIT, KIRJASTO]:
            with self.subTest(nimi=nimi):
                for rivi in (KANSIO / nimi).read_text(encoding="utf-8").splitlines():
                    if re.search(r"\bgrep\b", rivi):
                        self.assertNotIn("/etc/pve/nodes/*", rivi)

    # --- estotestien kontrolli: osoite taulun rajaamassa sillassa ---
    # Funktiot poimitaan skriptista ja ajetaan tynkakomennoilla (nft, ip, yritys, sleep): ei --aja-tilaa.
    K_SILTA = ("taulun_sillat", "rajattu_silta", "input_pudotukset", "kontrolli_sillassa",
               "isannan_siltaosoitteet")
    K_TYNGAT = r"""
set -euo pipefail
NFT_TAULU=aivo_ajoverkko; AIKARAJA=1
echo 0 >"$T/laskuri"
lisaa() { echo $(( $(cat "$T/laskuri") + $1 )) >"$T/laskuri"; }
nft() {
  [ -z "${NFT_RIKKI:-}" ] || return 1
  case "$*" in "list chain inet aivo_ajoverkko input"|"list table inet aivo_ajoverkko") ;; *) exit 9 ;; esac
  [ "$2" = chain ] || echo '    iifname { "vmbr5", "vmbr6" } counter packets 7 bytes 99 drop comment "muu \"x\""'
  echo "    ${SAANTO/LASKURI/$(cat "$T/laskuri")}"
}
ip() {
  case "$*" in
    "neigh show to 192.0.2.2 dev vmbr5") echo "$NEIGH" ;;
    "-o route get 192.0.2.2") echo "$REITTI" ;;
    "-4 -o addr show dev vmbr5") echo "5: vmbr5    inet 192.0.2.1/26 scope global vmbr5" ;;
    "-4 -o addr show dev vmbr6") echo "6: vmbr6    inet 192.0.2.65/26 scope global vmbr6" ;;
    *) exit 9 ;;
  esac
}
yritys() { [ "$1/$2" = /icmp ] || exit 9; lisaa "$KASVU"; echo "$TULOS"; }
sleep() { lisaa "$TAUSTA"; }
"""
    K_OK = {
        "SAANTO": 'iifname { "vmbr5", "vmbr6" } counter packets LASKURI bytes 1 drop comment "x"',
        "REITTI": "192.0.2.2 dev vmbr5 src 192.0.2.1 uid 0", "NEIGH": "192.0.2.2 lladdr 02:00:00:00:00:01 STALE",
        "KASVU": "1", "TULOS": "aikakatkaisu", "TAUSTA": "0",
    }

    def kontrolli(self, kutsu, **muutos):
        teksti = (KANSIO / "estotestit.sh").read_text(encoding="utf-8")
        osat = [self.K_TYNGAT]
        for f in self.K_SILTA:
            m = re.search(r"^%s\(\) \{.*?^\}$" % f, teksti, re.M | re.S)
            self.assertIsNotNone(m, "estotestit.sh: funktio %s puuttuu" % f)
            osat.append(m.group(0))
        env = dict(self.K_OK, PATH=self.path, T=self.tmp.name, LC_ALL="C")
        env.update(muutos)
        r = subprocess.run([self.bash, "-c", "\n".join([*osat, kutsu])], env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip()

    def test_kontrolli_vastaus_pudotettu(self):
        self.assertEqual(self.kontrolli("kontrolli_sillassa 192.0.2.2 vmbr5"), "vastaus-pudotettu(vmbr5,laskuri+1+2)")
        # Kaksi kierrosta: 1 + 2 pingia.
        self.assertEqual((Path(self.tmp.name) / "laskuri").read_text().strip(), "3")

    def test_kontti_122_isantaan_testataan(self):
        # Porttikohtainen aukko 122 -> isanta ei nay pingilla (osa 4), joten osa 3 testaa portit.
        self.assertEqual(self.kontrolli("isannan_siltaosoitteet").split(), ["192.0.2.1", "192.0.2.65"])
        teksti = (KANSIO / "estotestit.sh").read_text(encoding="utf-8")
        osa3 = teksti[teksti.index('echo "== 3 '):teksti.index('echo "== 4 ')]
        self.assertIn('testaa k122 "$CT_122" isanta-silta "$ip" tcp "$p" estetty', osa3)
        self.assertIn('siltaosoitteita-ei-loytynyt', osa3)

    def test_kontrolli_muu_ei_kelpaa(self):
        for muutos, odotus in (
                ({"KASVU": "0"}, "ei-tavoitettu(aikakatkaisu,vmbr5,laskuri+0)"),  # kohde alhaalla
                ({"KASVU": "3"}, "taustaliikennetta(vmbr5,laskuri+3,pingeja-1)"),
                ({"TAUSTA": "1"}, "taustaliikennetta(vmbr5,laskuri+1-ilman-yritysta)"),
                ({"TULOS": "ei-reittia"}, "ei-tavoitettu(ei-reittia)"),  # ping sai virheen
                ({"TULOS": "yhteys"}, "vastaus-tuli-lapi(vmbr5,taulu-ei-rajaa-siltaa)"),
                ({"NEIGH": "192.0.2.2 FAILED"}, "ei-tavoitettu(ei-arp-vastausta,vmbr5)"),
                ({"NEIGH": "192.0.2.2 lladdr 02:00:00:00:00:01 FAILED"}, "ei-tavoitettu(ei-arp-vastausta,vmbr5)"),
                ({"NEIGH": ""}, "ei-tavoitettu(ei-arp-vastausta,vmbr5)"),
                ({"NFT_RIKKI": "1"}, "input-pudotussaanto-puuttuu(vmbr5)"),
                ({"SAANTO": 'iifname "vmbr55" counter packets LASKURI bytes 1 drop'}, "input-pudotussaanto-puuttuu(vmbr5)"),
                ({"SAANTO": 'iifname "vmbr5" counter packets LASKURI bytes 1 accept'}, "input-pudotussaanto-puuttuu(vmbr5)")):
            with self.subTest(muutos=muutos):
                self.assertEqual(self.kontrolli("kontrolli_sillassa 192.0.2.2 vmbr5", **muutos), odotus)

    def test_kontrolli_rajattu_silta(self):
        for muutos, odotus in (
                ({}, "vmbr5"),
                ({"REITTI": "192.0.2.2 via 192.0.2.9 dev vmbr5 src 192.0.2.1"}, ""),  # vastaaja voi olla muu
                ({"REITTI": "local 192.0.2.1 dev lo src 192.0.2.1"}, ""),  # isannan oma
                ({"REITTI": "192.0.2.2 dev vmbr3 src 192.0.2.1"}, ""),  # hakuverkko: toinen taulu
                ({"NFT_RIKKI": "1"}, "")):
            with self.subTest(muutos=muutos):
                self.assertEqual(self.kontrolli("rajattu_silta 192.0.2.2", **muutos), odotus)

    def test_kontrolli_on_kytketty_osaan_4(self):
        teksti = (KANSIO / "estotestit.sh").read_text(encoding="utf-8")
        osa4 = teksti[teksti.index('echo "== 4 kontrolli'):]
        self.assertIn('silta=$(rajattu_silta "$ip")', osa4)
        self.assertIn('tulos=$(kontrolli_sillassa "$ip" "$silta")', osa4)
        self.assertEqual(re.findall(r"^\s+(\S+)\) rivi OK", osa4, re.M), ["vastaus-pudotettu*", "arp-vahvistettu*", "yhteys-*|torjuttu-*"])

    # --- estotestit ja hakuverkko: taulu repon pohjasta, nft-tynka lukee sen tiedostosta ---
    HAKU_POHJA = KANSIO.parent / "hakukontti" / "isanta-nat.nft.mall"
    AJO_TAULU = """table inet aivo_ajoverkko {
	chain forward {
		type filter hook forward priority filter; policy accept;
		iifname { "vmbr5", "vmbr6" } ct state invalid counter packets 0 bytes 0 drop
		oifname { "vmbr5", "vmbr6" } ct state invalid counter packets 0 bytes 0 drop
		iifname "vmbr6" oifname "vmbr0" ip saddr @asennus counter packets 0 bytes 0 accept comment "x"
		iifname { "vmbr5", "vmbr6" } counter packets 4 bytes 9 drop comment "muu pois"
		oifname { "vmbr5", "vmbr6" } counter packets 0 bytes 0 drop
	}
	chain input {
		type filter hook input priority filter; policy accept;
		iifname { "vmbr5", "vmbr6" } counter packets 0 bytes 0 drop
	}
}
"""
    H_FUNKTIOT = ("saannot", "vertaa_pohjaan", "puuttuva_alue", "ulossilta", "ajoverkon_vika", "hakuverkon_vika", "haku_pudotukset", "ajoverkko_estaa", "suora_laite",
                  "kontin_sillat", "kontin_mac", "hakuverkon_sillat", "kontrolli_hakuverkossa", "on_hakusilta",
                  "pudotukset", "testaa")
    H_TYNGAT = r"""
set -euo pipefail
NFT_TAULU=aivo_ajoverkko; NFT_HAKU=aivo_hakuverkko; AIKARAJA=1; CT_122=122; HAKU_CT=123; HAKU_ARP_ODOTUS=20
NFT_ASENNUS=asennus
KUIVA=""; TAULU_OK=1; HAKUSILLAT=vmbr3
declare -A TILAT=([122]=kaynnissa [124]=kaynnissa) LAHDESILTA=([124]=vmbr6)
nft() {
  [ -e "$T/$4.nft" ] || return 1
  if [ "$2" = set ]; then echo "set asennus { ${JOUKKO:-} }"; elif [ "$2" = table ]; then cat "$T/$4.nft"; else sed -n "/chain $5 {/,/^\t}/p" "$T/$4.nft"; fi
}
timeout() { shift; "$@"; }
pct() { [ "$1" = config ] && cat "$T/ct$2" 2>/dev/null; }
ip() {
  case "$*" in
    "-o route get "*) echo "$4 ${REITTI:-dev vmbr3 src 198.18.0.1}" ;;
    "-4 -o route show default") echo "default via 203.0.113.254 dev vmbr0" ;;
    "-s neigh show to 198.18.0.2 dev vmbr3") echo "${NEIGH:-198.18.0.2 lladdr 02:00:00:00:00:0a  ref 1 used 1/1/1probes 4 REACHABLE}" ;;
    *) exit 9 ;;
  esac
}
rivi() { echo "$1 $4"; }
kasvata() { # taulu:alku, esim. aivo_hakuverkko:oifname
  python3 -I - "$T/${1%%:*}.nft" "${1#*:}" <<'P'
import re, sys
p, alku = sys.argv[1:]
t = open(p).read()
open(p, "w").write(re.sub(r"(?m)^(\s*%s counter packets )(\d+)(?= bytes \d+ drop)" % re.escape(alku),
                          lambda m: m.group(1) + str(int(m.group(2)) + 1), t))
P
}
yritys() { for k in ${KASVAA:-}; do kasvata "${k//+/ }"; done; echo "${TULOS:-aikakatkaisu}"; }
sleep() { SECONDS=$((SECONDS + $1)); for k in ${TAUSTA:-}; do kasvata "${k//+/ }"; done; }
"""
    H_KASVU = 'aivo_hakuverkko:oifname+"vmbr3"'
    A_KASVU = 'aivo_ajoverkko:iifname+{+"vmbr5",+"vmbr6"+}'

    def alueet(self):
        """Yksityiset alueet, jotka estotestit.sh vaatii. Luetaan skriptista: osoitteita ei kirjoiteta tahan."""
        teksti = (KANSIO / "estotestit.sh").read_text(encoding="utf-8")
        a = re.search(r"^puuttuva_alue\(\).*?for x in ([0-9./ ]+); do", teksti, re.M | re.S).group(1).split()
        self.assertEqual([x.split("/")[1] for x in a], ["8", "10", "12", "16"])
        self.assertFalse([x for x in a if ipaddress.ip_network(x).is_global])
        return a

    def haku_taulu(self, openclaw=None):
        """Taytetty isannan taulu. openclaw = (silta, osoite) lisaa valinnaiset OpenClaw-rivit (A1284), muuten ne
        jatetaan pois kuten wg_asetus.py tekee ilman asetuksia."""
        t = self.HAKU_POHJA.read_text(encoding="utf-8")
        if openclaw is None:
            t = "".join(r for r in t.splitlines(True) if "%IPOC%" not in r and "%OCSILTA%" not in r)
        else:
            t = t.replace("%OCSILTA%", openclaw[0]).replace("%IPOC%", openclaw[1])
        for nimi, arvo in (("SISASILTA", "vmbr3"), ("SILTA", "vmbr0"), ("IP122", "198.18.0.2"), ("IP123", "198.18.0.3"),
                           ("KIELLETYT4", ", ".join(self.alueet())), ("WG_PALVELIN", "192.0.2.10"),
                           ("WG_PORTTI", "51820")):
            t = t.replace("%%%s%%" % nimi, arvo)
        t = t[t.index("table inet aivo_hakuverkko {"):]
        return re.sub(r"\bcounter (drop|accept)", r"counter packets 0 bytes 0 \1", t)

    def haku(self, kutsu, haku=None, ajo=None, **muutos):
        tmp = Path(self.tmp.name)
        for nimi, teksti, oletus in (("aivo_hakuverkko", haku, self.haku_taulu()), ("aivo_ajoverkko", ajo, self.AJO_TAULU)):
            (tmp / (nimi + ".nft")).write_text(oletus if teksti is None else teksti, encoding="utf-8")
        (tmp / "ct122").write_text("net0: name=eth0,bridge=vmbr0,hwaddr=02:00:00:00:00:01,ip=203.0.113.122/24\n"
                                   "net2: name=eth2,bridge=vmbr3,hwaddr=02:00:00:00:00:0A,ip=198.18.0.2/24,type=veth\n")
        (tmp / "ct123").write_text("net0: name=eth0,bridge=vmbr3,hwaddr=02:00:00:00:00:0B,ip=198.18.0.3/24\n")
        teksti = (KANSIO / "estotestit.sh").read_text(encoding="utf-8")
        osat = [self.H_TYNGAT]
        for f in self.H_FUNKTIOT:
            m = re.search(r"^%s\(\) \{.*?(?:\}$|^\}$)" % f, teksti, re.M) if f in ("kontin_sillat", "on_hakusilta", "ulossilta") else \
                re.search(r"^%s\(\) \{.*?^\}$" % f, teksti, re.M | re.S)
            self.assertIsNotNone(m, "estotestit.sh: funktio %s puuttuu" % f)
            osat.append(m.group(0))
        env = dict(muutos, PATH=self.path, T=self.tmp.name, LC_ALL="C", AJO_IP=_osoite(VERKKO["AJO_IP"]),
                   KOHDE_IP=_osoite(VERKKO["KOHDE_IP"]), VALITTAJA_PORTTI=VERKKO["VALITTAJA_PORTTI"])
        r = subprocess.run([self.bash, "-c", "\n".join([*osat, kutsu])], env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return r.stdout.strip()

    def test_hakuverkko_taulu_pohjan_mukainen(self):
        # Jos pohja muuttuu, hakuverkon_vika paivitetaan samalla: muuten terve isanta antaisi VIRHE-rivin.
        pohja = self.haku_taulu()
        self.assertEqual(self.haku("hakuverkon_vika vmbr3 vmbr0"), "")
        self.assertNotEqual(self.haku("hakuverkon_vika vmbr4 vmbr0"), "")
        rivit = pohja.splitlines(True)
        pudotukset = [i for i, r in enumerate(rivit) if " drop" in r]
        self.assertEqual(len(pudotukset), 5)
        for i in pudotukset:
            with self.subTest(poistettu=rivit[i].strip()):
                self.assertNotEqual(self.haku("hakuverkon_vika vmbr3 vmbr0", haku="".join(rivit[:i] + rivit[i + 1:])), "")
            with self.subTest(reika_ennen=rivit[i].strip()):
                reika = '\t\tiifname "vmbr3" tcp dport 22 accept\n'
                self.assertNotEqual(self.haku("hakuverkon_vika vmbr3 vmbr0", haku="".join(rivit[:i] + [reika] + rivit[i:])), "")
        self.assertEqual(self.haku("hakuverkon_vika vmbr3 vmbr0", haku=""), "taulu-puuttuu")
        self.assertEqual(self.haku("hakuverkon_vika vmbr3 vmbr0", haku=pohja.replace("{\n", "{\n\tflags dormant\n", 1)), "taulu-puuttuu")

    def test_hakuverkko_openclaw_rivit(self):
        # A1284: OpenClaw-kontin kaksi rivia hyvaksytaan vain omilla paikoillaan ja vain portille 8891.
        kutsu = "hakuverkon_vika vmbr3 vmbr0"
        oc = self.haku_taulu(openclaw=("vmbr8", "198.18.8.2"))
        self.assertEqual(len([r for r in oc.splitlines() if "port 8891 " in r]), 2)
        self.assertEqual(self.haku(kutsu, haku=oc), "")
        self.assertEqual(self.haku(kutsu, haku=oc.replace("dport 8891", "dport 8890")), "eroaa-pohjasta(rivi-4-forward)")
        self.assertEqual(self.haku(kutsu, haku=oc.replace("tcp sport 8891 ct state established accept",
                                                          "tcp sport 8891 accept")), "eroaa-pohjasta(rivi-10-forward)")
        for silta in ("vmbr0", "vmbr3"):
            self.assertEqual(self.haku(kutsu, haku=self.haku_taulu(openclaw=(silta, "198.18.8.2"))),
                             "eroaa-pohjasta(openclaw-silta)", silta)
        rivit = oc.splitlines(True)
        for i in [i for i, r in enumerate(rivit) if "8891" in r]:
            with self.subTest(poistettu=rivit[i].strip()):
                self.assertNotEqual(self.haku(kutsu, haku="".join(rivit[:i] + rivit[i + 1:])), "")
        # Vastausrivi ei saa olla sillan ulosmenon pudotuksen jalkeen.
        vastaus = [r for r in rivit if "sport 8891" in r][0]
        siirretty = [r for r in rivit if r is not vastaus]
        siirretty.insert(siirretty.index([r for r in siirretty if "muu sillasta ulos" in r][0]) + 1, vastaus)
        self.assertNotEqual(self.haku(kutsu, haku="".join(siirretty)), "")

    def test_hakuverkko_taulun_arvot(self):
        kutsu, pohja = "hakuverkon_vika vmbr3 vmbr0", self.haku_taulu()
        a8, _, a12, _ = self.alueet()
        self.assertEqual(self.haku("hakuverkon_vika vmbr3 vmbr9"), "eroaa-pohjasta(rivi-5-forward)")  # vaara ulosmenosilta
        self.assertEqual(self.haku(kutsu, haku=pohja.replace("192.0.2.10", str(ipaddress.ip_network(self.alueet()[3])[261]))), "wireguard-palvelin-ei-julkinen")
        self.assertEqual(self.haku(kutsu, haku=pohja.replace(a12 + ", ", "")), "kielletty-alue-puuttuu(%s)" % a12)
        self.assertEqual(self.haku(kutsu, haku=pohja.replace("{ " + a8, "{ 1" + a8)), "kielletty-alue-puuttuu(%s)" % a8)
        self.assertEqual(self.haku(kutsu, JOUKKO="elements = { 198.18.0.3 }"), "asennusikkuna-auki")

    def ajo_taulu(self):
        """luo-ajoverkko.sh:n kuiva-ajon taulu siina muodossa kuin nft list sen tulostaa."""
        r = self.aja("luo-ajoverkko.sh", ["--kuiva"], VERKKO)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        t = r.stdout[r.stdout.index("\ntable inet aivo_ajoverkko {"):]
        t = t[:t.index("\n}\n") + 3]
        return re.sub(r"\bcounter (drop|accept)", r"counter packets 0 bytes 0 \1", t)

    def test_ajoverkon_taulu_pohjan_mukainen(self):
        # Jos luo-ajoverkko.sh:n taulu muuttuu, ajoverkon_vika paivitetaan samalla.
        kutsu = "ajoverkon_vika %s %s vmbr0" % (VERKKO["AJOSILTA"], VERKKO["KOHDESILTA"])
        taulu = self.ajo_taulu()
        self.assertEqual(self.haku(kutsu, ajo=taulu), "")
        self.assertNotEqual(self.haku("ajoverkon_vika vmbr98 vmbr99 vmbr0", ajo=taulu), "")
        self.assertNotEqual(self.haku("ajoverkon_vika '' '' vmbr0", ajo=taulu), "")
        rivit = taulu.splitlines(True)
        pudotukset = [i for i, r in enumerate(rivit) if " drop" in r]
        self.assertEqual(len(pudotukset), 5)
        for i in pudotukset:
            with self.subTest(poistettu=rivit[i].strip()):
                self.assertNotEqual(self.haku(kutsu, ajo="".join(rivit[:i] + rivit[i + 1:])), "")
            with self.subTest(reika_ennen=rivit[i].strip()):
                self.assertNotEqual(self.haku(kutsu, ajo="".join(rivit[:i] + ["\t\ttcp dport 8443 accept\n"] + rivit[i:])), "")

    def test_ajoverkon_kielletyt_alueet(self):
        # Asennusikkuna ei saa paastaa ajokonttia kotiverkkoon.
        kutsu = "ajoverkon_vika %s %s vmbr0" % (VERKKO["AJOSILTA"], VERKKO["KOHDESILTA"])
        taulu = self.ajo_taulu()
        for alue in self.alueet():
            with self.subTest(alue=alue):
                self.assertIn(" %s," % alue, taulu)
                for uusi in ("", " 1%s," % alue if alue.startswith("10.") else " 9.0.0.0/16,"):
                    self.assertEqual(self.haku(kutsu, ajo=taulu.replace(" %s," % alue, uusi)), "kielletty-alue-puuttuu(%s)" % alue)

    def test_estotestit_valilyonti_ei_kelpaa_listaksi(self):
        for nimi in ("KIELLETTY_122", "REITITIN", "TAILNET", "HAKUKONTTI", "ISANTA"):
            with self.subTest(nimi=nimi):
                r = self.aja("estotestit.sh", ["--kuiva"], dict(ESTO, **{nimi: " "}))
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(nimi + " puuttuu", r.stdout)

    def test_estotestit_lisalaitteet(self):
        teksti = (KANSIO / "estotestit.sh").read_text(encoding="utf-8")
        f = re.search(r"^lisalaitteet\(\) \{.*?^\}$", teksti, re.M | re.S).group(0)
        net = Path(self.tmp.name) / "net"
        for polku in ("vmbr6/brif/veth124i0", "veth124i0/upper_vmbr6"):
            (net / polku).mkdir(parents=True)

        def aja():
            return subprocess.run([self.bash, "-euo", "pipefail", "-c", f + '\nlisalaitteet "vmbr6"'], capture_output=True, text=True,
                                  timeout=30, env={"PATH": self.path, "SYSNET": str(net)})
        r = aja()
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        (net / "vmbr6/upper_vmbr6.9").mkdir()
        (net / "veth124i0/upper_koe9").mkdir()
        self.assertEqual(aja().stdout.split(), ["vmbr6:vmbr6.9", "veth124i0:koe9"])

    def test_estotestit_taulut_tarkistetaan_alussa_ja_lopussa(self):
        teksti = (KANSIO / "estotestit.sh").read_text(encoding="utf-8")
        f = re.search(r"^tarkista_taulut\(\) \{.*?^\}$", teksti, re.M | re.S).group(0)
        for osa in ("joukko-puuttuu", "ajoverkon_vika", "hakuverkon_vika", "lisalaitteet"):
            self.assertIn(osa, f)
        kutsut = [teksti.index("\n  tarkista_taulut\n"), teksti.index('echo "== 2 '), teksti.index('echo "== 4 '),
                  teksti.index("\ntarkista_taulut -lopussa\n"), teksti.index('echo "== YHTEENVETO')]
        self.assertEqual(kutsut, sorted(kutsut))
        self.assertNotRegex(teksti, r'pct config "\$\w+" 2>')  # aina voimassa olevat asetukset (--current)

    def test_estotestit_yksi_liitanta(self):
        teksti = (KANSIO / "estotestit.sh").read_text(encoding="utf-8")
        f = re.search(r"^tarkista_palomuuri\(\) \{.*?^\}$", teksti, re.M | re.S).group(0)
        koodi = 'KUIVA=""; timeout() { shift; "$@"; }; pct() { echo "$ASETUS"; }; rivi() { echo "$4"; }; ' + f + "\ntarkista_palomuuri 124 ajo"
        net = Path(self.tmp.name) / "net"
        for laite in ("veth124i0", "veth125i1", "veth1241i1"):
            (net / laite).mkdir(parents=True)
        for lisa, odotus in (("", False), ("\nnet1: name=eth1,bridge=vmbr9,firewall=0", True), ("\nlxc.net.1.link: vmbr9", True)):
            r = subprocess.run([self.bash, "-euo", "pipefail", "-c", koodi], capture_output=True, text=True, timeout=30,
                               env={"PATH": self.path, "SYSNET": str(net),
                                    "ASETUS": "net0: name=eth0,bridge=vmbr6,firewall=0" + lisa})
            self.assertEqual("liitantoja-ei-tasan-1" in r.stdout, odotus, r.stdout + r.stderr)
            self.assertNotIn("ylimaarainen-liitanta", r.stdout)
        # asetuksista poistettu, mutta kaynnissa olevassa kontissa yha kiinni
        (net / "veth124i1").mkdir()
        r = subprocess.run([self.bash, "-euo", "pipefail", "-c", koodi], capture_output=True, text=True, timeout=30,
                           env={"PATH": self.path, "SYSNET": str(net), "ASETUS": "net0: name=eth0,bridge=vmbr6,firewall=0"})
        self.assertIn("ylimaarainen-liitanta(veth124i1)", r.stdout, r.stderr)

    def test_estotestit_tyhja_porttilista(self):
        r = self.aja("estotestit.sh", ["--kuiva"], dict(ESTO, ESTO_PORTIT="\t"))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("ESTO_PORTIT on tyhja", r.stdout + r.stderr)

    def test_hakuverkko_ei_peita_ajoverkon_reikaa(self):
        kutsu = "if ajoverkko_estaa vmbr6 vmbr3; then echo estaa; else echo ei; fi"
        self.assertEqual(self.haku(kutsu), "estaa")
        kohta = '\t\tiifname { "vmbr5", "vmbr6" } counter packets 4'
        for saanto in ('ip daddr 198.18.0.0/24 accept', 'iifname "vmbr6" oifname "vmbr3" accept',
                       'iifname "vmbr6" oifname != "vmbr0" accept', 'oifname "vmbr*" accept', 'jump muu', 'return'):
            with self.subTest(saanto=saanto):
                ajo = self.AJO_TAULU.replace(kohta, "\t\t%s\n%s" % (saanto, kohta))
                self.assertEqual(self.haku(kutsu, ajo=ajo), "ei")
        self.assertEqual(self.haku(kutsu, ajo=self.AJO_TAULU.replace(kohta, "\t\t#")), "ei")
        self.assertEqual(self.haku(kutsu, ajo=""), "ei")

    def test_hakuverkko_kielletty_suunta(self):
        kutsu = "testaa ajo 124 hakukontti 198.18.0.3 tcp 22 estetty"
        reika = self.AJO_TAULU.replace('\t\tiifname "vmbr6" oifname', '\t\tip daddr 198.18.0.3 accept\n\t\tiifname "vmbr6" oifname')
        H, A = self.H_KASVU, self.A_KASVU
        for muutos, odotus in (
                ({"KASVAA": A}, "OK aikakatkaisu,taulu-pudotti+"),
                ({"KASVAA": H}, "OK aikakatkaisu,hakuverkon-taulu-pudotti+1(ajoverkon-saannot-estavat-myos)"),
                ({"KASVAA": H, "ajo": reika}, "VIRHE aikakatkaisu,hakuverkon-taulu-pudotti+1,ajoverkon-saannot-eivat-esta"),
                ({"KASVAA": ""}, "VIRHE aikakatkaisu,taulu-ei-pudottanut(laskuri+0)"),
                ({"KASVAA": A + " " + H}, "VIRHE aikakatkaisu,taustaliikennetta("),
                ({"KASVAA": H, "TAUSTA": H}, "VIRHE taustaliikennetta(hakuverkko,laskuri+1-ilman-yritysta)"),
                ({"KASVAA": H, "TULOS": "yhteys"}, "VIRHE yhteys,hakuverkko+1"),
                ({"KASVAA": H, "TULOS": "torjuttu"}, "VIRHE torjuttu,hakuverkko+1"),
                # osoite ei ole hakuverkossa: hakuverkon laskuri ei kelpaa todisteeksi
                ({"KASVAA": H, "REITTI": "via 203.0.113.9 dev vmbr3 src x"}, "VIRHE aikakatkaisu,taulu-ei-pudottanut(laskuri+0)"),
                ({"KASVAA": A, "haku": ""}, "VIRHE hakuverkon-pudotussaanto-puuttuu(forward,vmbr3)")):
            with self.subTest(muutos=muutos):
                self.assertTrue(self.haku(kutsu, **muutos).startswith(odotus), self.haku(kutsu, **muutos))

    def test_hakuverkko_122_isantaan(self):
        kutsu = "testaa k122 122 isanta-hakusilta 198.18.0.1 tcp 22 estetty vmbr3"
        for kasvaa, odotus in (('aivo_hakuverkko:iifname+"vmbr3"', "OK aikakatkaisu,hakuverkon-taulu-pudotti+1"),
                               (self.A_KASVU, "VIRHE aikakatkaisu,hakuverkon-taulu-ei-pudottanut("),
                               ("", "VIRHE aikakatkaisu,hakuverkon-taulu-ei-pudottanut(")):
            with self.subTest(kasvaa=kasvaa):
                self.assertTrue(self.haku(kutsu, KASVAA=kasvaa).startswith(odotus))

    def test_hakuverkko_kontrolli(self):
        kutsu = "kontrolli_hakuverkossa k122 198.18.0.2 vmbr3"
        rivi = "198.18.0.2 lladdr %s  ref 1 used 0/%d/0probes 4 %s"
        oma = "02:00:00:00:00:0a"
        self.assertEqual(self.haku(kutsu), "arp-vahvistettu(vmbr3,mac-tasmaa)")
        for neigh, odotus in ((rivi % ("02:00:00:00:00:0b", 1, "REACHABLE"), "ei-tavoitettu(vaara-mac,vmbr3)"),
                              (rivi % (oma, 40, "REACHABLE"), "ei-tavoitettu(ei-tuoretta-arp-vastausta,vmbr3)"),  # valimuisti
                              (rivi % (oma, 1, "STALE"), "ei-tavoitettu(ei-tuoretta-arp-vastausta,vmbr3)"),
                              (rivi % (oma, 1, "FAILED"), "ei-tavoitettu(ei-tuoretta-arp-vastausta,vmbr3)"),
                              (rivi % (oma, 1, "PERMANENT"), "ei-tavoitettu(kiintea-arp-tieto,vmbr3)"),
                              ("198.18.0.2 INCOMPLETE", "ei-tavoitettu(ei-tuoretta-arp-vastausta,vmbr3)")):
            with self.subTest(neigh=neigh):
                self.assertEqual(self.haku(kutsu, NEIGH=neigh), odotus)
        self.assertEqual(self.haku(kutsu, TULOS="ei-reittia"), "ei-tavoitettu(ei-reittia)")
        self.assertEqual(self.haku(kutsu, TULOS="yhteys"), "vastaus-tuli-lapi(vmbr3,hakuverkon-taulu-ei-rajaa-siltaa)")
        puuttuu = "ei-tavoitettu(osoite-ei-ole-kontin-asetuksissa,vmbr3)"
        self.assertEqual(self.haku("kontrolli_hakuverkossa k122 198.18.0.99 vmbr3"), puuttuu)
        self.assertEqual(self.haku("kontrolli_hakuverkossa k122 198.18.0.3 vmbr3"), puuttuu)  # toisen kontin osoite
        self.assertEqual(self.haku("kontrolli_hakuverkossa k122 203.0.113.122 vmbr3"), puuttuu)  # toisen sillan osoite

    def test_hakuverkon_sillat(self):
        kutsu = 'hakuverkon_sillat "$(pct config 123)"'
        self.assertEqual(self.haku(kutsu), "vmbr3")
        self.assertEqual(self.haku(kutsu, haku=""), "vmbr3")  # taulun puuttuminen ei piilota siltaa
        self.assertEqual(self.haku('hakuverkon_sillat "net0: name=eth0,bridge=vmbr0"', haku=""), "")

    def test_valitse_pohja(self):
        # Tynkana pveam. set -euo pipefail kuten luontiskripteissa.
        koodi = 'set -euo pipefail; PCT_ON=1; pveam() { printf "%s" "$LISTA"; }; LISTA=$1; valitse_pohja'
        pohja = "debian-13-standard_13.%d-1_amd64.tar.zst"
        otsikko = "NAME SIZE\n"
        rivi = "local:vztmpl/%s 120MB\n"
        r = self.kirjasto(koodi, otsikko + rivi % (pohja % 9) + rivi % (pohja % 10))
        self.assertEqual((r.returncode, r.stdout), (0, "OK pohja %s\n" % (pohja % 10)), r.stderr)
        for lista in (otsikko, "", otsikko + rivi % "debian-12-standard_12.7-1_amd64.tar.zst"):
            with self.subTest(lista=lista):
                r = self.kirjasto(koodi, lista)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("VIRHE: Debian 13 -pohjaa ei ole", r.stdout)
        r = self.kirjasto("set -euo pipefail; PCT_ON=1; pveam() { return 1; }; valitse_pohja")
        self.assertEqual(r.returncode, 1)
        self.assertIn("VIRHE: Debian 13 -pohjaa ei ole", r.stdout)

    def test_tuntematon_valitsin_kaatuu(self):
        for nimi, (argumentit, ymparisto, _) in SKRIPTIT.items():
            with self.subTest(nimi=nimi):
                r = self.aja(nimi, [*argumentit, "--tuntematon", "--kuiva"], ymparisto)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("tuntematon", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
