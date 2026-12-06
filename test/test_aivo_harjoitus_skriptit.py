"""Testit isanta/aivo-harjoitus/*.sh: syntaksi, kuiva-ajo, pakolliset parametrit ja tilan valinta.

Turvallisuus: testi ei koskaan anna valitsinta --aja. Lisaksi skriptit ajetaan PATHilla, josta
isannan hallintakomennot (pct, nft, ip, sysctl, ifup...) on piilotettu. Silloin yhteiset.sh ei
tunnista Proxmox-isantaa (PCT_ON tyhja), vain luku -tarkistukset ohitetaan nakyvasti ja aja()
vain tulostaa komennot. Lokit menevat valiaikaiseen kansioon (AIVO_KONTIT_DIR).
Esimerkkiparametrit: isanta/aivo-harjoitus/asetukset.esimerkki (vain RFC 5737 -osoitteita).
"""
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
    "puhdas.sh": (["--ajo", "124", "--kohde", "125"], VERKKO, ["AJOSILTA", "KOHDESILTA"]),
    "nollaa.sh": (["--ajo", "124", "--kohde", "125"], VERKKO,
                  ["AJOSILTA", "KOHDESILTA", "AJO_IP", "AJO_GW", "KOHDE_IP", "KOHDE_GW", "INTERNET_TESTI"]),
    "peru-kontit.sh": (["--ajo", "124", "--kohde", "125"], {}, []),
    "liita-122.sh": ([], VERKKO, ["OHJAUSSILTA", "OHJAUS_IP", "OHJAUS_GW", "AJO_IP", "KOHDE_IP"]),
    "estotestit.sh": ([], ESTO, ["AJO_CT", "KOHDE_CT", "AJO_IP", "KOHDE_IP", "VALITTAJA_PORTTI",
                                 "KIELLETTY_122", "REITITIN", "TAILNET", "HAKUKONTTI", "ISANTA"]),
}
KIRJASTO = "yhteiset.sh"  # ladataan muista skripteista, ei ajeta itsenaisesti

# Pakollinen komentoriviparametri: puuttuessaan ajon pitaa kaatua.
# Arvo: lista (argumentit, odotettu virheteksti).
PAKOLLISET_ARGUMENTIT = {
    "luo-ajokontti.sh": [([], "CT-numero")],
    "luo-kohdekontti.sh": [([], "CT-numero")],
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
        self.assertEqual(loydetyt, sorted([*SKRIPTIT, KIRJASTO]))
        for nimi in loydetyt:
            with self.subTest(nimi=nimi):
                self.assertTrue(os.access(KANSIO / nimi, os.X_OK), "suoritusoikeus puuttuu")

    def test_bash_n(self):
        for nimi in [*SKRIPTIT, KIRJASTO]:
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

    def test_tuntematon_valitsin_kaatuu(self):
        for nimi, (argumentit, ymparisto, _) in SKRIPTIT.items():
            with self.subTest(nimi=nimi):
                r = self.aja(nimi, [*argumentit, "--tuntematon", "--kuiva"], ymparisto)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("tuntematon", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
