import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from tools import poista_klooni as pk

# Poisto vaatii /procin (muiden prosessien avoimet viittaukset); ilman sita tyokalu kieltaytyy.
_PROC = os.path.isdir("/proc/self/fd")


def git(k, *args):
    p = subprocess.run(["git", "-C", k, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise AssertionError(p.stdout + p.stderr)


class PoistaKlooniTesti(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # tuotannossa vain https/ssh; testien etapaa on paikallinen hakemisto
        p = mock.patch.object(pk, "SALLITUT_PROTOKOLLAT", ("https", "ssh", "file"))
        p.start()
        self.addCleanup(p.stop)
        self.juuri = os.path.join(os.path.realpath(self._tmp.name), "tyo")
        self.origin = os.path.join(os.path.realpath(self._tmp.name), "origin.git")
        os.makedirs(self.juuri)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        self.k = os.path.join(self.juuri, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", self.k], check=True)
        git(self.k, "remote", "add", "origin", self.origin)
        with open(os.path.join(self.k, "a.txt"), "w") as f:
            f.write("a\n")
        git(self.k, "add", "a.txt")
        git(self.k, "commit", "-q", "-m", "alku")
        git(self.k, "push", "-q", "origin", "main")

    def tarkista(self, polku=None):
        return pk.tarkista(polku or self.k, self.juuri)

    def aja(self, *args):
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            rc = pk.main(["--juuri", self.juuri, *args])
        return rc, ulos.getvalue()

    def test_puhdas_sallitaan(self):
        self.assertEqual(self.tarkista(), [])

    def test_kuiva_ajo_ei_poista(self):
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 0)
        self.assertIn("KUIVA-AJO", ulos)
        self.assertTrue(os.path.isdir(self.k))

    @unittest.skipUnless(_PROC, "ilman /proc-hakemistoa (esim. macOS) tyokalu kieltaytyy poistosta")
    def test_poista_poistaa_puhtaan(self):
        rc, ulos = self.aja("--poista", self.k)
        self.assertEqual(rc, 0)
        self.assertIn("POISTETTU", ulos)
        self.assertFalse(os.path.exists(self.k))

    def test_pushaamaton_commit_kieltaa(self):
        git(self.k, "checkout", "-q", "-b", "yo/x")
        with open(os.path.join(self.k, "b.txt"), "w") as f:
            f.write("b\n")
        git(self.k, "add", "b.txt")
        git(self.k, "commit", "-q", "-m", "pushaamaton")
        rc, ulos = self.aja("--poista", self.k)
        self.assertEqual(rc, 2)
        self.assertIn("etapaassa", ulos)
        self.assertTrue(os.path.isdir(self.k))

    def test_pushattu_haara_sallitaan(self):
        git(self.k, "checkout", "-q", "-b", "yo/x")
        git(self.k, "push", "-q", "origin", "yo/x")
        self.assertEqual(self.tarkista(), [])

    def test_muutos_ja_seuraamaton_kieltaa(self):
        with open(os.path.join(self.k, "a.txt"), "a") as f:
            f.write("muutos\n")
        self.assertTrue(any("muutosta" in s for s in self.tarkista()))
        git(self.k, "checkout", "--", "a.txt")
        with open(os.path.join(self.k, "uusi.txt"), "w") as f:
            f.write("x\n")
        self.assertTrue(any("muutosta" in s for s in self.tarkista()))

    def test_stash_kieltaa(self):
        with open(os.path.join(self.k, "a.txt"), "a") as f:
            f.write("muutos\n")
        git(self.k, "stash", "-q")
        self.assertTrue(any("stash" in s for s in self.tarkista()))

    def test_juuren_ulkopuolinen_kieltaa(self):
        self.assertTrue(self.tarkista(self.origin))
        self.assertTrue(self.tarkista(self.juuri))
        self.assertTrue(self.tarkista(self.juuri + "-sisar/repo"))

    def test_symlink_kieltaa(self):
        linkki = os.path.join(self.juuri, "linkki")
        os.symlink(self.k, linkki)
        self.assertTrue(any("symlinkki" in s for s in self.tarkista(linkki)))
        rc, _ = self.aja("--poista", linkki)
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.isdir(self.k))

    def test_symlinkattu_ylahakemisto_kieltaa(self):
        os.makedirs(os.path.join(self.juuri, "oikea"))
        os.symlink(os.path.join(self.juuri, "oikea"), os.path.join(self.juuri, "ryhma"))
        self.assertTrue(any("symlinkki" in s for s in self.tarkista(os.path.join(self.juuri, "ryhma", "x"))))

    def test_ei_gitti_kieltaa(self):
        d = os.path.join(self.juuri, "tavallinen")
        os.makedirs(d)
        self.assertTrue(any("git-klooni" in s for s in self.tarkista(d)))

    def test_kloonin_alihakemisto_kieltaa(self):
        d = os.path.join(self.k, "ali")
        os.makedirs(d)
        self.assertTrue(self.tarkista(d))
        self.assertTrue(self.tarkista(d))

    def test_olematon_polku_kieltaa(self):
        self.assertTrue(self.tarkista(os.path.join(self.juuri, "ei-ole")))

    # --- tarkastajan loydokset (PR #607, commit 827044b) ---

    def _kirjoita(self, nimi, sisalto="x\n"):
        with open(os.path.join(self.k, nimi), "w") as f:
            f.write(sisalto)

    def test_ohitettu_tiedosto_kieltaa(self):
        self._kirjoita(".gitignore", "*.env\n")
        git(self.k, "add", ".gitignore")
        git(self.k, "commit", "-q", "-m", "ignore")
        git(self.k, "push", "-q", "origin", "main")
        self.assertEqual(self.tarkista(), [])
        self._kirjoita("paikallinen.env", "ARVO=1\n")
        syyt = self.tarkista()
        self.assertTrue(any("ohitettu" in s for s in syyt), syyt)
        rc, _ = self.aja("--poista", self.k)
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.exists(os.path.join(self.k, "paikallinen.env")))

    def test_pushaamaton_tagi_kieltaa(self):
        git(self.k, "checkout", "-q", "--detach")
        self._kirjoita("b.txt")
        git(self.k, "add", "b.txt")
        git(self.k, "commit", "-q", "-m", "vain tagissa")
        git(self.k, "tag", "vain-tagi")
        git(self.k, "checkout", "-q", "main")
        syyt = self.tarkista()
        self.assertTrue(any("etapaassa" in s for s in syyt), syyt)
        rc, _ = self.aja("--poista", self.k)
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.isdir(self.k))

    def test_pushattu_tagi_sallitaan(self):
        git(self.k, "tag", "-a", "-m", "v", "v1")
        git(self.k, "push", "-q", "origin", "v1")
        self.assertEqual(self.tarkista(), [])

    def test_etapaasta_poistettu_haara_kieltaa(self):
        git(self.k, "checkout", "-q", "-b", "yo/x")
        self._kirjoita("b.txt")
        git(self.k, "add", "b.txt")
        git(self.k, "commit", "-q", "-m", "haarassa")
        git(self.k, "push", "-q", "-u", "origin", "yo/x")
        git(self.k, "checkout", "-q", "main")
        self.assertEqual(self.tarkista(), [])
        # haara poistuu etapaasta; paikallinen seurantaref origin/yo/x jaa vanhentuneena
        git(self.origin, "branch", "-q", "-D", "yo/x")
        syyt = self.tarkista()
        self.assertTrue(any("etapaassa" in s for s in syyt), syyt)

    def test_etapaan_tila_ei_selvia_kieltaa(self):
        git(self.k, "remote", "set-url", "origin", os.path.join(self._tmp.name, "ei-ole.git"))
        syyt = self.tarkista()
        self.assertTrue(any("etapaan tilaa ei saatu" in s for s in syyt), syyt)

    def test_ei_etapaata_kieltaa(self):
        git(self.k, "remote", "remove", "origin")
        syyt = self.tarkista()
        self.assertTrue(any("etapaata ei ole" in s for s in syyt), syyt)

    def test_linkitetty_worktree_kieltaa(self):
        wt = os.path.join(os.path.realpath(self._tmp.name), "wt")
        git(self.k, "worktree", "add", "-q", "-b", "yo/wt", wt)
        syyt = self.tarkista()
        self.assertTrue(any("worktree" in s for s in syyt), syyt)
        rc, _ = self.aja("--poista", self.k)
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.isdir(self.k))

    @unittest.skipUnless(_PROC, "ilman /proc-hakemistoa (esim. macOS) tyokalu kieltaytyy poistosta")
    def test_karanteeni_siivotaan_onnistuneen_poiston_jalkeen(self):
        rc, _ = self.aja("--poista", self.k)
        self.assertEqual(rc, 0)
        self.assertEqual(os.listdir(self.juuri), [])

    def test_aikaikkuna_samanaikainen_muutos_palauttaa_hakemiston(self):
        oikea = os.rename

        def rinnakkainen(a, b):
            oikea(a, b)
            with open(os.path.join(b, "kesken.txt"), "w") as f:  # toinen agentti ehti kirjoittaa
                f.write("tyo\n")

        with mock.patch.object(pk.os, "rename", rinnakkainen):
            rc, ulos = self.aja("--poista", self.k)
        self.assertEqual(rc, 2, ulos)
        self.assertTrue(os.path.exists(os.path.join(self.k, "kesken.txt")))
        self.assertEqual(os.listdir(self.juuri), ["repo"])

    # --- tarkastajan loydokset (PR #607, commit f62d25b) ---

    def _alimoduuli(self):
        sub = os.path.join(os.path.realpath(self._tmp.name), "sub.git")
        tyo = os.path.join(os.path.realpath(self._tmp.name), "subtyo")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", sub], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", tyo], check=True)
        with open(os.path.join(tyo, "s.txt"), "w") as f:
            f.write("s\n")
        git(tyo, "add", "s.txt")
        git(tyo, "commit", "-q", "-m", "sub alku")
        git(tyo, "push", "-q", sub, "main")
        git(self.k, "-c", "protocol.file.allow=always", "submodule", "add", "-q", sub, "sub")
        git(self.k, "commit", "-q", "-m", "lisaa alimoduuli")
        git(self.k, "push", "-q", "origin", "main")
        return sub

    def test_alimoduulin_pushaamaton_commit_kieltaa(self):
        self._alimoduuli()
        self.assertEqual(self.tarkista(), [])
        s = os.path.join(self.k, "sub")
        with open(os.path.join(s, "s.txt"), "a") as f:
            f.write("paikallinen\n")
        git(s, "commit", "-q", "-a", "-m", "vain alimoduulissa")
        git(self.k, "add", "sub")
        git(self.k, "commit", "-q", "-m", "osoitin")
        git(self.k, "push", "-q", "origin", "main")  # superprojekti puhdas ja pushattu
        syyt = self.tarkista()
        self.assertTrue(any("alimoduuli" in x for x in syyt), syyt)
        rc, _ = self.aja("--poista", self.k)
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.isdir(self.k))

    def test_reflogin_commit_kieltaa(self):
        git(self.k, "checkout", "-q", "--detach")
        self._kirjoita("b.txt")
        git(self.k, "add", "b.txt")
        git(self.k, "commit", "-q", "-m", "irrotetun HEADin commit")
        git(self.k, "checkout", "-q", "main")
        syyt = self.tarkista()
        self.assertTrue(any("reflog" in x for x in syyt), syyt)

    def test_reset_hard_reflog_kieltaa(self):
        self._kirjoita("b.txt")
        git(self.k, "add", "b.txt")
        git(self.k, "commit", "-q", "-m", "hukattu reset --hardilla")
        git(self.k, "reset", "-q", "--hard", "origin/main")
        syyt = self.tarkista()
        self.assertTrue(any("reflog" in x for x in syyt), syyt)
        rc, _ = self.aja("--poista", self.k)
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.isdir(self.k))

    def _merkki(self):
        return os.path.join(os.path.realpath(self._tmp.name), "ajettu.txt")

    def _asetus(self, avain, arvo):
        subprocess.run(["git", "-C", self.k, "config", avain, arvo], check=True)

    def test_fsmonitor_ei_suoriudu(self):
        skr = os.path.join(os.path.realpath(self._tmp.name), "fsm.sh")
        with open(skr, "w") as f:
            f.write("#!/bin/sh\ntouch %s\n" % self._merkki())
        os.chmod(skr, 0o755)
        self._asetus("core.fsmonitor", skr)
        syyt = self.tarkista()
        self.assertTrue(syyt)
        self.assertFalse(os.path.exists(self._merkki()))
        rc, _ = self.aja("--poista", self.k)
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(self._merkki()))
        self.assertTrue(os.path.isdir(self.k))

    def test_ssh_komento_ei_suoriudu(self):
        skr = os.path.join(os.path.realpath(self._tmp.name), "ssh.sh")
        with open(skr, "w") as f:
            f.write("#!/bin/sh\ntouch %s\nexit 1\n" % self._merkki())
        os.chmod(skr, 0o755)
        self._asetus("core.sshCommand", skr)
        git(self.k, "remote", "set-url", "origin", "ssh://palvelin.invalid/repo.git")
        syyt = self.tarkista()
        self.assertTrue(syyt)
        self.assertFalse(os.path.exists(self._merkki()))

    def test_ext_protokolla_ei_suoriudu(self):
        self._asetus("protocol.ext.allow", "always")
        git(self.k, "remote", "set-url", "origin", "ext::sh -c 'touch %s; false'" % self._merkki())
        syyt = self.tarkista()
        self.assertTrue(any("osoite" in x or "asetus" in x for x in syyt), syyt)
        self.assertFalse(os.path.exists(self._merkki()))

    def test_tuntematon_asetus_kieltaa_ilman_ajoa(self):
        self._asetus("diff.external", "touch " + self._merkki())
        self._asetus("core.pager", "touch " + self._merkki())
        syyt = self.tarkista()
        self.assertTrue(any("asetus" in x for x in syyt), syyt)
        self.assertFalse(os.path.exists(self._merkki()))

    def test_valtetty_etapaan_nimi_kieltaa(self):
        self._asetus("remote.--upload-pack=x.url", "https://example.invalid/r.git")
        syyt = self.tarkista()
        self.assertTrue(any("asetus" in x for x in syyt), syyt)

    def test_aikaikkuna_kirjoitus_tarkistuksen_jalkeen_palauttaa(self):
        def kirjoittaa(kar):
            with open(os.path.join(kar, "myohainen.txt"), "w") as f:  # kirjoitus uudelleentarkistuksen jalkeen
                f.write("tyo\n")
            return []

        with mock.patch.object(pk, "_avoimet_viittaukset", kirjoittaa):
            rc, ulos = self.aja("--poista", self.k)
        self.assertEqual(rc, 2, ulos)
        self.assertTrue(os.path.exists(os.path.join(self.k, "myohainen.txt")))
        self.assertEqual(os.listdir(self.juuri), ["repo"])

    def test_avoin_prosessi_kloonissa_kieltaa(self):
        proc = subprocess.Popen(["sleep", "30"], cwd=self.k)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        rc, ulos = self.aja("--poista", self.k)
        self.assertEqual(rc, 2, ulos)
        self.assertIn("prosessi", ulos)
        self.assertTrue(os.path.isdir(self.k))


    # --- squash-yhdistaminen ja forkki (#607 jatko) ---

    def _haara_kahdella_commitilla(self):
        git(self.k, "checkout", "-q", "-b", "yo/x")
        self._kirjoita("b.txt", "b\n")
        git(self.k, "add", "b.txt")
        git(self.k, "commit", "-q", "-m", "eka")
        self._kirjoita("a.txt", "a muutettu\n")
        git(self.k, "commit", "-q", "-am", "toka")

    def _squashaa_mainiin(self, haara="yo/x"):
        """Kuten GitHubin squash-yhdistaminen: uusi commit mainiin, eri SHA, sama sisalto."""
        git(self.k, "checkout", "-q", "main")
        git(self.k, "merge", "-q", "--squash", haara)
        git(self.k, "commit", "-q", "-m", "squash (#1)")
        git(self.k, "push", "-q", "origin", "main")

    def test_a_squashattu_haara_sallitaan(self):
        self._haara_kahdella_commitilla()
        self._squashaa_mainiin()
        # main jatkuu: myohempi muutos toiseen tiedostoon
        self._kirjoita("c.txt")
        git(self.k, "add", "c.txt")
        git(self.k, "commit", "-q", "-m", "myohempi")
        git(self.k, "push", "-q", "origin", "main")
        git(self.k, "checkout", "-q", "yo/x")
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 0, ulos)
        self.assertIn("tallessa: yhdistetty squashilla mainiin", ulos)
        self.assertIn("sama sisalto kohteen commitissa", ulos)  # usea commit: patch-id ei tasmaa
        self.assertNotIn("pushaamaton", ulos)
        self.assertTrue(os.path.isdir(self.k))

    def test_a_squash_ja_myohempi_muutos_samaan_tiedostoon_git_cherry(self):
        git(self.k, "checkout", "-q", "-b", "yo/x")
        self._kirjoita("a.txt", "a\nb\n")
        git(self.k, "commit", "-q", "-am", "yksi commit")
        self._squashaa_mainiin()
        self._kirjoita("a.txt", "a\nb\nc\n")
        git(self.k, "commit", "-q", "-am", "myohempi samaan tiedostoon")
        git(self.k, "push", "-q", "origin", "main")
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 0, ulos)
        self.assertIn("git cherry", ulos)

    def test_a_squashin_jalkeen_uusi_commit_kieltaa(self):
        self._haara_kahdella_commitilla()
        self._squashaa_mainiin()
        git(self.k, "checkout", "-q", "yo/x")
        self._kirjoita("d.txt")
        git(self.k, "add", "d.txt")
        git(self.k, "commit", "-q", "-m", "squashin jalkeen")
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 2, ulos)
        self.assertIn("pushaamaton", ulos)

    def test_a_vanhentunut_kohde_ei_kelpaa(self):
        # squash on etapaassa, mutta paikallinen origin/main ei tieda siita (ei fetchia): kieltaydytaan
        self._haara_kahdella_commitilla()
        muu = os.path.join(self.juuri, "muu")
        subprocess.run(["git", "clone", "-q", self.origin, muu], check=True)
        git(muu, "fetch", "-q", self.k, "yo/x:yo/x")
        git(muu, "merge", "-q", "--squash", "yo/x")
        git(muu, "commit", "-q", "-m", "squash muualla")
        git(muu, "push", "-q", "origin", "main")
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 2, ulos)
        self.assertIn("pushaamaton", ulos)
        git(self.k, "fetch", "-q", "origin")  # testi hakee; tyokalu ei koskaan
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 0, ulos)
        self.assertIn("tallessa: yhdistetty squashilla mainiin", ulos)

    def test_a_vaarennetty_kohde_ei_kelpaa(self):
        # paikallinen origin/main siirretty pushaamattomaan committiin: kohteeseen ei luoteta
        self._haara_kahdella_commitilla()
        git(self.k, "update-ref", "refs/remotes/origin/main", "yo/x")
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 2, ulos)
        self.assertIn("kohdehaara origin/main ei ole etapaassa", ulos)
        self.assertNotIn("tallessa:", ulos)

    def test_b_forkkiin_pushattu_sallitaan(self):
        forkki = os.path.join(os.path.realpath(self._tmp.name), "forkki.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", forkki], check=True)
        git(self.k, "remote", "add", "forkki", forkki)
        self._haara_kahdella_commitilla()
        git(self.k, "push", "-q", "forkki", "yo/x")
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 0, ulos)
        self.assertNotIn("pushaamaton", ulos)
        # forkin haara poistetaan (kuten PR:n jalkeen) eika muutosta ole mainissa: kieltaydytaan
        git(forkki, "branch", "-q", "-D", "yo/x")
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 2, ulos)
        self.assertIn("pushaamaton", ulos)

    def test_c_pushaamaton_eika_mainissa_kieltaa(self):
        forkki = os.path.join(os.path.realpath(self._tmp.name), "forkki.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", forkki], check=True)
        git(self.k, "remote", "add", "forkki", forkki)
        self._haara_kahdella_commitilla()
        rc, ulos = self.aja("--poista", self.k)
        self.assertEqual(rc, 2, ulos)
        self.assertIn("pushaamaton", ulos)
        self.assertNotIn("tallessa:", ulos)
        self.assertTrue(os.path.isdir(self.k))

    def test_c_reset_hard_squashin_jalkeen_sallitaan(self):
        # haara poistettu paikallisesti; commitit jaavat vain reflogiin, mutta muutos on mainissa
        self._haara_kahdella_commitilla()
        self._squashaa_mainiin()
        git(self.k, "branch", "-q", "-D", "yo/x")
        rc, ulos = self.aja(self.k)
        self.assertEqual(rc, 0, ulos)
        self.assertIn("tallessa:", ulos)

    # --- neljas tarkastus (PR #607, commit 30c6cb2) ja macOS-CI ---

    def test_d_alimoduulin_ohitettu_tiedosto_kieltaa(self):
        self._alimoduuli()
        self.assertEqual(self.tarkista(), [])
        s = os.path.join(self.k, "sub")
        with open(os.path.join(s, ".gitignore"), "w") as f:
            f.write("*.env\n")
        git(s, "add", ".gitignore")
        git(s, "commit", "-q", "-m", "ohitus")
        git(s, "push", "-q", "origin", "HEAD:main")
        git(self.k, "add", "sub")
        git(self.k, "commit", "-q", "-m", "osoitin")
        git(self.k, "push", "-q", "origin", "main")
        self.assertEqual(self.tarkista(), [])
        self._kirjoita(os.path.join("sub", "salainen.env"), "vain taalla\n")
        syyt = self.tarkista()
        self.assertTrue(any("ohitettu" in x and "sub" in x for x in syyt), syyt)
        rc, _ = self.aja("--poista", self.k)
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.exists(os.path.join(self.k, "sub", "salainen.env")))

    def test_d_gitmodules_ignore_all_ei_piilota(self):
        self._alimoduuli()
        git(self.k, "config", "--file", ".gitmodules", "submodule.sub.ignore", "all")
        git(self.k, "commit", "-q", "-am", "ignore=all")
        git(self.k, "push", "-q", "origin", "main")
        self.assertEqual(self.tarkista(), [])
        self._kirjoita(os.path.join("sub", "uusi.txt"), "tallentamaton\n")
        syyt = self.tarkista()
        self.assertTrue(syyt, "seuraamaton tiedosto alimoduulissa jai huomaamatta")
        with open(os.path.join(self.k, "sub", "s.txt"), "a") as f:
            f.write("muutos\n")
        os.remove(os.path.join(self.k, "sub", "uusi.txt"))
        syyt = self.tarkista()
        self.assertTrue(syyt, "alimoduulin muutos jai huomaamatta")

    def test_d_commondir_kieltaa(self):
        muu = os.path.join(os.path.realpath(self._tmp.name), "muu")
        subprocess.run(["git", "clone", "-q", "--mirror", self.origin, muu], check=True)
        with open(os.path.join(self.k, ".git", "commondir"), "w") as f:
            f.write(muu + "\n")
        syyt = self.tarkista()
        self.assertTrue(any("commondir" in x for x in syyt), syyt)

    def test_d_alimoduulin_commondir_ja_worktree_kieltaa(self):
        self._alimoduuli()
        gd = os.path.join(self.k, ".git", "modules", "sub")
        with open(os.path.join(gd, "commondir"), "w") as f:
            f.write("/tmp/ei-ole\n")
        syyt = self.tarkista()
        self.assertTrue(any("commondir" in x for x in syyt), syyt)
        os.remove(os.path.join(gd, "commondir"))
        os.makedirs(os.path.join(gd, "worktrees", "wt"))
        syyt = self.tarkista()
        self.assertTrue(any("worktree" in x for x in syyt), syyt)

    def test_d_alimoduulin_gitdir_muualle_kieltaa(self):
        self._alimoduuli()
        with open(os.path.join(self.k, "sub", ".git"), "w") as f:
            f.write("gitdir: %s\n" % os.path.join(os.path.realpath(self._tmp.name), "sub.git"))
        syyt = self.tarkista()
        self.assertTrue(any("alimoduuli" in x for x in syyt), syyt)

    def test_d_git_symlinkki_kieltaa(self):
        muu = os.path.join(os.path.realpath(self._tmp.name), "muu-git")
        os.rename(os.path.join(self.k, ".git"), muu)
        os.symlink(muu, os.path.join(self.k, ".git"))
        syyt = self.tarkista()
        self.assertTrue(any("symlinkki" in x for x in syyt), syyt)

    def test_d_ilman_proc_kieltaytyy(self):
        oikea = pk.os.listdir

        def listdir(p):
            if p == "/proc":
                raise FileNotFoundError(p)
            return oikea(p)

        with mock.patch.object(pk.os, "listdir", listdir):
            rc, ulos = self.aja("--poista", self.k)
        self.assertEqual(rc, 2, ulos)
        self.assertIn("/proc", ulos)
        self.assertTrue(os.path.isdir(self.k))

if __name__ == "__main__":
    unittest.main()
