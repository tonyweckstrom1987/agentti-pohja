"""Gitea-PR-kutsun testit (tyokalukirjasto, A1175/A1191). Ei verkkoa: push kulkee paikalliseen bare-repoon, HTTP on korvattu."""
import io
import json
import os
import subprocess
import tempfile
import unittest
import urllib.error
from types import SimpleNamespace
from unittest import mock

from agentti import pr_kutsu as pk

OIKEA_RUN = subprocess.run

KUV = "Muutos.\n\nTodennettu kaytossa: testattu paikallisesti\n"
GTUNNUS = "0123456789abcdef" * 2 + "01234567"          # 40 heksamerkkia (keksitty)
REPO = "tyokalukirjasto"
# Keksitty tailnet-nimi; paloiteltu, koska repo ei saa sisaltaa tailnet-nimia (test_repo).
URL = "https://gitea.koeverkko" + ".ts" + ".net"


def git(hak, *args):
    return subprocess.run(["git", "-C", hak, "-c", "user.name=t", "-c", "user.email=t@e", *args], check=True,
                          capture_output=True, text=True)


def tee_repo(muutokset, haara="yo/koe"):
    tmp = tempfile.TemporaryDirectory()
    hak = tmp.name
    git(hak, "init", "-q", "-b", "main")
    with open(os.path.join(hak, "README.md"), "w") as f:
        f.write("a")
    git(hak, "add", "-A")
    git(hak, "commit", "-q", "-m", "alku")
    git(hak, "checkout", "-q", "-b", haara)
    for polku, sisalto in muutokset.items():
        os.makedirs(os.path.dirname(os.path.join(hak, polku)) or hak, exist_ok=True)
        with open(os.path.join(hak, polku), "w") as f:
            f.write(sisalto)
    git(hak, "add", "-A")
    git(hak, "commit", "-q", "--allow-empty", "-m", "muutos")
    return tmp


class Vastaus:
    def __init__(self, data):
        self._d = json.dumps(data).encode()

    def read(self):
        return self._d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_virhe(koodi):
    return urllib.error.HTTPError("x", koodi, "virhe", {}, io.BytesIO(b"{}"))


PR_OSOITE = URL + "/tony/tyokalukirjasto/pulls/7"


class Pohja(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.tunnus = os.path.join(self.d.name, "gitea.token")
        with open(self.tunnus, "w") as f:
            f.write(GTUNNUS + "\n")
        self.tila = os.path.join(self.d.name, "tila.json")
        self.osoite = os.path.join(self.d.name, "gitea-osoite")
        with open(self.osoite, "w") as f:
            f.write(URL + "\n")
        self.env = {"YOJONO_GITEA_TUNNUS": self.tunnus, "YOJONO_PR_TILA": self.tila, "YOJONO_GITEA_OSOITE": self.osoite,
                    "YOJONO_BOT_TUNNUS": "/ei/ole/github.token"}   # GitHub-tunnusta ei tarvita Gitea-ketjussa
        # Gitean palvelin paikallisena bare-repona: main alustettu README:lla ja LICENSElla (kuten Tony teki 3.12.).
        self.palvelin = os.path.join(self.d.name, "gitea-palvelin")
        self.gbare = os.path.join(self.palvelin, "tony", "tyokalukirjasto.git")
        os.makedirs(self.gbare)
        OIKEA_RUN(["git", "init", "-q", "--bare", "-b", "main", self.gbare], check=True)
        with tempfile.TemporaryDirectory() as alku:
            git(alku, "init", "-q", "-b", "main")
            for nimi, sisalto in (("README.md", "gitea\n"), ("LICENSE", "MIT\n")):
                with open(os.path.join(alku, nimi), "w") as f:
                    f.write(sisalto)
            git(alku, "add", "-A")
            git(alku, "commit", "-q", "-m", "Initial commit")
            git(alku, "push", "-q", self.gbare, "main")
        self.gmain = OIKEA_RUN(["git", "-C", self.gbare, "rev-parse", "main"], capture_output=True, text=True,
                               check=True).stdout.strip()

    def ohjaa(self, cmd, **kw):
        """Ajaa gitin oikeasti, mutta Gitean tailnet-osoite ohjataan paikalliseen bare-repoon."""
        cmd = [("file://" + self.palvelin + c[len(URL):]) if isinstance(c, str) and c.startswith(URL + "/") else c
               for c in cmd]
        return OIKEA_RUN(cmd, **kw)


class RepoRajatTest(Pohja):
    def test_vain_tyokalukirjasto_on_sallittu_gitea_repo(self):
        self.assertTrue(pk.sallittu_gitea_repo("tyokalukirjasto"))
        for r in ("aivo", "kirjasto", "agentti-pohja", "agenttidata", "Tyokalukirjasto", "tyokalukirjasto/../aivo",
                  "../tyokalukirjasto", "tyokalukirjasto.git", "", None):
            self.assertFalse(pk.sallittu_gitea_repo(r), r)

    def test_tyokalukirjasto_ei_koskaan_githubiin(self):
        self.assertFalse(pk.sallittu_repo("tyokalukirjasto"))
        with tee_repo({"a.py": "x"}) as hak:
            with self.assertRaises(pk.PrVirhe):
                pk.tarkista("tyokalukirjasto", hak, "yo/koe")
            with self.assertRaises(pk.PrVirhe):
                pk.luo_pr("tyokalukirjasto", hak, "yo/koe", "o", KUV, env=self.env,
                          avaa=lambda *a, **k: self.fail("GitHub-kutsua ei saa tehda"))
        self.assertFalse(os.path.exists(self.tila))

    def test_muu_repo_hylataan_gitea_ketjussa_ennen_verkkoa(self):
        with tee_repo({"a.py": "x"}) as hak:
            for r in ("aivo", "agentti-pohja"):
                with self.assertRaises(pk.PrVirhe):
                    pk.luo_gitea_pr(r, hak, "yo/koe", "o", KUV, env=self.env,
                                    suorita=lambda *a, **k: self.fail("gitia ei saa ajaa"),
                                    avaa=lambda *a, **k: self.fail("verkkoa ei saa kayttaa"))
        self.assertFalse(os.path.exists(self.tila))

    def test_osoitteeksi_kelpaa_vain_https_ja_tailnet_nimi(self):
        self.assertEqual(pk.lue_gitea_osoite(self.osoite), URL)
        self.assertEqual(pk.OLETUS_GITEA_OSOITE, "/etc/claudejono-pr/gitea-osoite")
        tsnet = ".ts" + ".net"
        for huono in ("http://gitea.koeverkko" + tsnet, "https://203.0.113.5", "https://203.0.113.5:3000",
                      "https://gitea.example.com", "https://gitea.koeverkko" + tsnet + ":3000",
                      "https://gitea.koeverkko" + tsnet + "/x", "https://user@gitea.koeverkko" + tsnet,
                      "https://gitea" + tsnet + ".evil.example", "file:///tmp/x", ""):
            with open(self.osoite, "w") as f:
                f.write(huono)
            with self.assertRaises(pk.PrVirhe, msg=huono):
                pk.lue_gitea_osoite(self.osoite)
        with self.assertRaises(pk.PrVirhe):
            pk.lue_gitea_osoite("/ei/ole")

    def test_puuttuva_osoite_ei_kuluta_rajaa(self):
        self.env["YOJONO_GITEA_OSOITE"] = "/ei/ole"
        with tee_repo({"a.py": "x"}) as hak:
            with self.assertRaises(pk.PrVirhe):
                pk.luo_gitea_pr(REPO, hak, "yo/koe", "o", KUV, env=self.env,
                                avaa=lambda *a, **k: self.fail("verkkoa ei saa kayttaa"))
        self.assertFalse(os.path.exists(self.tila))


class HaaraRajatTest(Pohja):
    def test_main_ja_vaarat_haarat_hylataan(self):
        for haara in ("main", "refs/heads/main", "yo/Iso", "yo/", "yo/a:main", "+yo/a", "yo/../main", "feature/x"):
            with tee_repo({"a.py": "x"}) as hak:
                with self.assertRaises(pk.PrVirhe, msg=haara):
                    pk.tarkista_gitea(REPO, hak, haara)
            with self.assertRaises(pk.PrVirhe, msg=haara):
                pk.pushaa_gitea(URL, "/x", REPO, haara, "agenttifirma-bot", self.tunnus,
                                suorita=lambda *a, **k: self.fail("gitia ei saa ajaa"))

    def test_kielletty_polku_ei_paase_pushiin_eika_kuluta_rajaa(self):
        komennot = []

        def suorita(cmd, **kw):
            komennot.append(cmd)
            return self.ohjaa(cmd, **kw)
        for polku in ("agentti/pr_kutsu.py", "tools/automerge.py", ".env", "salaiset/api_key.txt",
                      ".gitea/workflows/ajo.yml", ".github/workflows/ajo.yaml", ".forgejo/workflows/x.yml", "a/.gitea/x.yml"):
            with tee_repo({polku: "x"}) as hak:
                with self.assertRaises(pk.PrVirhe, msg=polku):
                    pk.luo_gitea_pr(REPO, hak, "yo/koe", "o", KUV, env=self.env, suorita=suorita,
                                    avaa=lambda *a, **k: self.fail("verkkoa ei saa kayttaa"))
        self.assertFalse(any("push" in c for c in komennot))
        self.assertFalse(os.path.exists(self.tila))


class TunnusTest(Pohja):
    def test_puuttuva_tai_vaaranmuotoinen_tunnus_ei_kuluta_rajaa(self):
        vaara = os.path.join(self.d.name, "vaara.token")
        with open(vaara, "w") as f:
            f.write("github_pat_" + "A1b2C3d4E5" * 4)
        for polku in ("/ei/ole", vaara):
            self.env["YOJONO_GITEA_TUNNUS"] = polku
            with tee_repo({"a.py": "x"}) as hak:
                with self.assertRaises(pk.PrVirhe) as cm:
                    pk.luo_gitea_pr(REPO, hak, "yo/koe", "o", KUV, env=self.env,
                                    avaa=lambda *a, **k: self.fail("verkkoa ei saa kayttaa"))
            self.assertNotIn("A1b2C3d4E5", str(cm.exception))
        self.assertFalse(os.path.exists(self.tila))

    def test_oletuspolku_on_prbotin_hakemistossa(self):
        self.assertEqual(pk.OLETUS_GITEA_TUNNUS, "/etc/claudejono-pr/gitea.token")

    def test_tunnus_ei_nay_komentorivilla_eika_urlissa(self):
        komennot, pyynnot = [], []

        def suorita(cmd, **kw):
            komennot.append((cmd, kw.get("env") or {}))
            if "push" in cmd:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return self.ohjaa(cmd, **kw)

        def avaa(pyynto, timeout):
            pyynnot.append(pyynto)
            return Vastaus({"html_url": PR_OSOITE})
        with tee_repo({"a.py": "x"}) as hak:
            pk.luo_gitea_pr(REPO, hak, "yo/koe", "o", KUV, env=self.env, suorita=suorita, avaa=avaa)
        for cmd, ymp in komennot:
            self.assertNotIn(GTUNNUS, " ".join(cmd))
            self.assertFalse(any(GTUNNUS in str(v) for v in ymp.values()))
        for p in pyynnot:
            self.assertNotIn(GTUNNUS, p.full_url)
            self.assertNotIn(GTUNNUS, (p.data or b"").decode())
            self.assertEqual(p.get_header("Authorization"), "token " + GTUNNUS)
            self.assertNotIn("Authorization", p.headers)              # ei seuraa uudelleenohjausta
            self.assertIn("Authorization", p.unredirected_hdrs)


class PushTest(Pohja):
    """Oikea git push paikalliseen bare-repoon (osoitteena file://, joka ohittaa vain osoitetiedoston tarkistuksen)."""

    def setUp(self):
        super().setUp()
        self.palvelin = os.path.join(self.d.name, "palvelin")
        self.bare = os.path.join(self.palvelin, "tony", "tyokalukirjasto.git")
        os.makedirs(self.bare)
        subprocess.run(["git", "init", "-q", "--bare", self.bare], check=True)
        self.url = "file://" + self.palvelin

    def refs(self):
        r = subprocess.run(["git", "-C", self.bare, "for-each-ref", "--format=%(refname)"], capture_output=True, text=True,
                           check=True)
        return r.stdout.split()

    def test_vain_yo_haara_pushataan_ei_mainia(self):
        with tee_repo({"a.py": "x"}) as hak:
            pk.pushaa_gitea(self.url, hak, REPO, "yo/koe", "agenttifirma-bot", self.tunnus)
        self.assertEqual(self.refs(), ["refs/heads/yo/koe"])

    def test_ei_force_pushia(self):
        with tee_repo({"a.py": "eka"}) as hak:
            pk.pushaa_gitea(self.url, hak, REPO, "yo/koe", "agenttifirma-bot", self.tunnus)
        with tee_repo({"a.py": "toinen"}) as hak2:              # eri historia samalla haaranimella
            with self.assertRaises(pk.PrVirhe):
                pk.pushaa_gitea(self.url, hak2, REPO, "yo/koe", "agenttifirma-bot", self.tunnus)

    def test_koukut_eivat_suoritu(self):
        merkki = os.path.join(self.d.name, "koukku-ajettu")
        with tee_repo({"a.py": "x"}) as hak:
            koukku = os.path.join(hak, ".git", "hooks", "pre-push")
            with open(koukku, "w") as f:
                f.write("#!/bin/sh\ntouch %s\n" % merkki)
            os.chmod(koukku, 0o755)
            pk.pushaa_gitea(self.url, hak, REPO, "yo/koe", "agenttifirma-bot", self.tunnus)
        self.assertFalse(os.path.exists(merkki))


class PrApiTest(Pohja):
    def test_pr_luodaan_oikeaan_osoitteeseen_oikealla_rungolla(self):
        pyynnot = []

        def avaa(pyynto, timeout):
            pyynnot.append(pyynto)
            return Vastaus({"html_url": PR_OSOITE, "number": 7})
        osoite = pk.avaa_gitea_pr(URL, REPO, "yo/koe", "Otsikko\x07", KUV, GTUNNUS, avaa)
        self.assertEqual(osoite, PR_OSOITE)
        self.assertEqual(len(pyynnot), 1)
        p = pyynnot[0]
        self.assertEqual(p.get_method(), "POST")
        self.assertEqual(p.full_url, URL + "/api/v1/repos/tony/tyokalukirjasto/pulls")
        runko = json.loads(p.data.decode())
        self.assertEqual(runko["head"], "yo/koe")
        self.assertEqual(runko["base"], "main")
        self.assertEqual(runko["title"], "[yojono] Otsikko")
        self.assertTrue(runko["body"].startswith(KUV))
        self.assertIn("Vain Tony yhdistaa", runko["body"])

    def test_etuliite_tasan_kerran_kuten_githubissa(self):
        pyynnot = []

        def avaa(pyynto, timeout):
            pyynnot.append(pyynto)
            return Vastaus({"html_url": PR_OSOITE, "number": 7})
        pk.avaa_gitea_pr(URL, REPO, "yo/koe", "[yojono] [YOJONO] Otsikko", KUV, GTUNNUS, avaa)
        self.assertEqual(json.loads(pyynnot[0].data.decode())["title"], "[yojono] Otsikko")

    def test_vieras_osoite_vastauksessa_hylataan(self):
        for url in ("https://github.com/tony/tyokalukirjasto/pull/1", "https://evil.example/tony/x/pulls/1", None):
            with self.assertRaises(pk.PrVirhe):
                pk.avaa_gitea_pr(URL, REPO, "yo/koe", "o", KUV, GTUNNUS, lambda p, timeout, u=url: Vastaus({"html_url": u}))

    def test_olemassa_oleva_pr_paivitetaan(self):
        kutsut = []

        def avaa(pyynto, timeout):
            kutsut.append((pyynto.get_method(), pyynto.full_url))
            if pyynto.get_method() == "POST":
                raise http_virhe(409)
            if pyynto.get_method() == "GET":
                return Vastaus([{"number": 3, "html_url": URL + "/tony/tyokalukirjasto/pulls/3",
                                 "head": {"ref": "yo/muu"}, "base": {"ref": "main"}},
                                {"number": 7, "html_url": PR_OSOITE, "head": {"ref": "yo/koe"}, "base": {"ref": "main"}}])
            return Vastaus({"body": json.loads(pyynto.data.decode())["body"]})
        tulos = pk.avaa_gitea_pr(URL, REPO, "yo/koe", "o", KUV, GTUNNUS, avaa)
        self.assertEqual(tulos, PR_OSOITE + " (paivitetty: haara, otsikko ja kuvaus)")
        self.assertEqual([k[0] for k in kutsut], ["POST", "GET", "PATCH"])
        self.assertTrue(kutsut[2][1].endswith("/api/v1/repos/tony/tyokalukirjasto/pulls/7"))

    def test_hylkays_kertoo_vain_tilan(self):
        def avaa(pyynto, timeout):
            raise http_virhe(403)
        with self.assertRaises(pk.PrVirhe) as cm:
            pk.avaa_gitea_pr(URL, REPO, "yo/koe", "o", KUV, GTUNNUS, avaa)
        self.assertEqual(str(cm.exception), "Gitea hylkasi PR:n (HTTP 403)")


class KokoketjuTest(Pohja):
    def test_ketju_kayttaa_paivarajaa_ja_jarjestys_on_push_sitten_pr(self):
        tapahtumat = []

        def suorita(cmd, **kw):
            if "push" in cmd:
                tapahtumat.append("push")
                self.assertIn(URL + "/tony/tyokalukirjasto.git", cmd)
                self.assertIn("refs/heads/yo/koe:refs/heads/yo/koe", cmd)
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return self.ohjaa(cmd, **kw)

        def avaa(pyynto, timeout):
            tapahtumat.append("pr")
            return Vastaus({"html_url": PR_OSOITE})
        with tee_repo({"tyokalut/csv_yhteenveto.py": "x"}) as hak:
            self.assertEqual(pk.luo_gitea_pr(REPO, hak, "yo/koe", "o", KUV, env=self.env, suorita=suorita, avaa=avaa),
                             PR_OSOITE)
        self.assertEqual(tapahtumat, ["push", "pr"])
        with open(self.tila) as f:
            self.assertEqual(json.load(f)["n"], 1)

    def test_kuvaus_ilman_todennusta_hylataan_ennen_kaikkea(self):
        with tee_repo({"a.py": "x"}) as hak:
            with self.assertRaises(pk.PrVirhe):
                pk.luo_gitea_pr(REPO, hak, "yo/koe", "o", "ei rivia", env=self.env,
                                suorita=lambda *a, **k: self.fail("gitia ei saa ajaa"))
        self.assertFalse(os.path.exists(self.tila))


class MainTest(Pohja):
    """Paaohjelman kautta (sama kutsu kuin claudejono-pr: pr REPO HAKEMISTO HAARA OTSIKKO KUVAUS)."""

    def test_main_ohjaa_tyokalukirjaston_gitealle(self):
        pyynnot, komennot = [], []
        oikea = subprocess.run

        def suorita(cmd, **kw):
            komennot.append(cmd)
            if "push" in cmd:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return self.ohjaa(cmd, **kw)

        def avaa(pyynto, timeout):
            pyynnot.append(pyynto.full_url)
            return Vastaus({"html_url": PR_OSOITE})
        kuvaus = os.path.join(self.d.name, "kuvaus.md")
        with open(kuvaus, "w") as f:
            f.write(KUV)
        vaara = os.path.join(self.d.name, "vaara-osoite")
        with open(vaara, "w") as f:
            f.write("https://varas.muuverkko" + ".ts" + ".net\n")
        ymp = dict(self.env, YOJONO_GITEA_OSOITE=vaara, YOJONO_GITEA_TUNNUS="/ei/ole")   # paaohjelma ei lue naita
        with tee_repo({"a.py": "x"}) as hak, mock.patch.dict(os.environ, ymp), \
                mock.patch.object(pk, "OLETUS_GITEA_OSOITE", self.osoite), mock.patch.object(pk, "OLETUS_GITEA_TUNNUS", self.tunnus), \
                mock.patch.object(pk.subprocess, "run", suorita), mock.patch.object(pk.urllib.request, "urlopen", avaa), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as ulos:
            self.assertEqual(pk.main(["pr", REPO, hak, "yo/koe", "o", kuvaus]), 0)
        self.assertEqual(ulos.getvalue().strip(), PR_OSOITE)
        self.assertEqual(pyynnot, [URL + "/api/v1/repos/tony/tyokalukirjasto/pulls"])
        self.assertTrue(any("push" in c for c in komennot))
        self.assertFalse(any("github.com" in " ".join(c) for c in komennot))


    def test_tarkista_alikomento_kayttaa_gitea_rajoja(self):
        with tee_repo({"a.py": "x"}) as hak, mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(pk.main(["tarkista", REPO, hak, "yo/koe"]), 0)
        with tee_repo({".gitea/workflows/a.yml": "x"}) as hak, mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertEqual(pk.main(["tarkista", REPO, hak, "yo/koe"]), 1)


class GiteaMainSovitusTest(Pohja):
    """Tulos 2026-12-03-02: Gitean main alustettiin README:lla, jonon kirjasto on eri historiaa -> PR ei syntynyt."""

    def bare(self, *args):
        return OIKEA_RUN(["git", "-C", self.gbare, *args], capture_output=True, text=True)

    def aja(self, hak, avaa=None):
        avaa = avaa or (lambda pyynto, timeout: Vastaus({"html_url": PR_OSOITE}))
        return pk.luo_gitea_pr(REPO, hak, "yo/koe", "o", KUV, env=self.env, suorita=self.ohjaa, avaa=avaa)

    def test_erillinen_historia_sovitetaan_mainin_paalle(self):
        with tee_repo({"README.md": "oma\n", "tyokalut/x/tyokalu.py": "print(1)\n"}) as hak:
            self.assertEqual(self.aja(hak), PR_OSOITE)
        self.assertEqual(self.bare("rev-parse", "yo/koe^").stdout.strip(), self.gmain)     # vanhempi = Gitean main
        self.assertEqual(self.bare("merge-base", "main", "yo/koe").returncode, 0)
        tiedostot = self.bare("ls-tree", "-r", "--name-only", "yo/koe").stdout.split()
        self.assertEqual(sorted(tiedostot), ["LICENSE", "README.md", "tyokalut/x/tyokalu.py"])   # mainin LICENSE sailyy
        self.assertEqual(self.bare("show", "yo/koe:README.md").stdout, "oma\n")                 # haaran versio voittaa
        self.assertEqual(self.bare("show", "main:README.md").stdout, "gitea\n")                  # main ennallaan

    def test_yhteinen_historia_pushataan_sellaisenaan(self):
        with tempfile.TemporaryDirectory() as hak:
            OIKEA_RUN(["git", "clone", "-q", self.gbare, hak], check=True)
            git(hak, "checkout", "-q", "-b", "yo/koe")
            with open(os.path.join(hak, "a.py"), "w") as f:
                f.write("x")
            git(hak, "add", "-A")
            git(hak, "commit", "-q", "-m", "muutos")
            karki = git(hak, "rev-parse", "HEAD").stdout.strip()
            self.aja(hak)
        self.assertEqual(self.bare("rev-parse", "yo/koe").stdout.strip(), karki)

    def test_sovitus_ei_ohita_polkurajoja(self):
        with tee_repo({".gitea/workflows/a.yml": "x"}) as hak:
            with self.assertRaises(pk.PrVirhe):
                self.aja(hak, avaa=lambda *a, **k: self.fail("verkkoa ei saa kayttaa"))
        self.assertNotIn("yo/koe", self.bare("branch", "--list").stdout)
        self.assertFalse(os.path.exists(self.tila))

    def test_haara_jossa_ei_muutoksia_mainiin_hylataan(self):
        with tempfile.TemporaryDirectory() as hak:
            OIKEA_RUN(["git", "clone", "-q", self.gbare, hak], check=True)
            git(hak, "checkout", "-q", "-b", "yo/koe")
            with self.assertRaises(pk.PrVirhe) as cm:
                self.aja(hak, avaa=lambda *a, **k: self.fail("verkkoa ei saa kayttaa"))
        self.assertIn("ei ole muutoksia", str(cm.exception))
        self.assertFalse(os.path.exists(self.tila))

    def test_alustamaton_gitea_ei_kuluta_rajaa(self):
        OIKEA_RUN(["git", "-C", self.gbare, "update-ref", "-d", "refs/heads/main"], check=True)
        with tee_repo({"a.py": "x"}) as hak:
            with self.assertRaises(pk.PrVirhe) as cm:
                self.aja(hak, avaa=lambda *a, **k: self.fail("verkkoa ei saa kayttaa"))
        self.assertIn("mainin haku", str(cm.exception))
        self.assertFalse(os.path.exists(self.tila))

    def test_tunnus_ei_nay_haun_komentorivilla(self):
        komennot = []

        def suorita(cmd, **kw):
            komennot.append((cmd, kw.get("env") or {}))
            return self.ohjaa(cmd, **kw)
        with tee_repo({"a.py": "x"}) as hak:
            pk.luo_gitea_pr(REPO, hak, "yo/koe", "o", KUV, env=self.env, suorita=suorita,
                            avaa=lambda pyynto, timeout: Vastaus({"html_url": PR_OSOITE}))
        self.assertTrue(any("fetch" in c for c, _ in komennot))
        for cmd, ymp in komennot:
            self.assertNotIn(GTUNNUS, " ".join(cmd))
            self.assertFalse(any(GTUNNUS in str(v) for v in ymp.values()))


if __name__ == "__main__":
    unittest.main()
