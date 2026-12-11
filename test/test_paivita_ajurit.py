"""isanta/paivita-ajurit.sh: hiekkalaatikko. Lahde on paikallinen git-repo, kohteet ovat tilapaishakemistoja, systemctl on
tynka. Ei verkkoa, ei oikeaa systemd:ta, ei kosketa /opt-hakemistoihin. Ajetaan vain Linuxilla (bash 4+, GNU-tyokalut)."""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

JUURI = Path(__file__).resolve().parent.parent
SKRIPTI = JUURI / "isanta" / "paivita-ajurit.sh"
LINUX = sys.platform.startswith("linux") and shutil.which("bash") and shutil.which("git") and shutil.which("flock")
EPA = "EP" + chr(0xC4) + "ONNISTUI"

SYSTEMCTL = r'''#!/usr/bin/env bash
# list-units --type=timer: SIM/timers; --type=service: SIM/busy tulostuu, kunnes SIM_BUSY_KERTAA kutsua on tehty
case "$1" in
  list-units)
    case "$*" in
      *--type=timer*) cat "$SIM/timers" 2>/dev/null ;;
      *--type=service*)
        n=$(cat "$SIM/busy_n" 2>/dev/null || echo 0); echo $((n + 1)) > "$SIM/busy_n"
        if [ "$n" -lt "${SIM_BUSY_KERTAA:-0}" ]; then echo "claude-jono@1.service loaded activating start start Kaista"; fi ;;
    esac ;;
  stop|start) echo "$1 $2" >> "$SIM/systemctl.log" ;;
esac
exit 0
'''

# SIM/mv_signaali: rivi "LAHDE-MALLI KOHDE-MALLI SIGNAALI ennen|jalkeen" lahettaa skriptille (PPID) signaalin siirron kohdalla.
# jalkeen = siirto tehdaan ensin; ennen = siirto jaa tekematta ja mv kuolee (Ctrl-C osuu myos mv:hen). osittain = kohde jaa vajaaksi ja
# mv epaonnistuu. SIGNAALI voi olla pilkkulista, 0 = ei signaalia (useampi signaali perakkain). Ajoitus on tarkka: bash odottaa mv:n loppua ennen kasittelijaa.
# Tekaistu mv: epaonnistuu, jos SIM/mv_vika:n jokin rivi "LAHDE-MALLI KOHDE-MALLI" (case-mallit) tasmaa; muuten oikea mv.
MV = r'''#!/usr/bin/env bash
args=(); for a in "$@"; do case "$a" in -*) ;; *) args+=("$a") ;; esac; done
src=${args[0]:-}; dst=${args[1]:-}
while read -r s d; do
  [ -n "${s:-}" ] || continue
  case "$src" in $s) case "$dst" in $d) exit 1 ;; esac ;; esac
done 2>/dev/null < "$SIM/mv_vika"
while read -r s d sig hetki; do
  [ -n "${s:-}" ] || continue
  case "$src" in $s) ;; *) continue ;; esac
  case "$dst" in $d) ;; *) continue ;; esac
  @MV@ "$SIM/mv_signaali" "$SIM/mv_signaali.log"          # kertalaukeava
  rc=130; if [ "$hetki" = jalkeen ]; then @MV@ "$@"; rc=$?; fi
  if [ "$hetki" = osittain ]; then mkdir "$dst"; fi
  for x in ${sig//,/ }; do kill -s "$x" "$PPID"; done
  exit "$rc"
done 2>/dev/null < "$SIM/mv_signaali"
exec @MV@ "$@"
'''
# Tekaistu runuser: kirjaa kutsun ja hakemiston, ajaa komennon (ilman kayttajan vaihtoa); tekaistu chown vain kirjaa.
RUNUSER = r'''#!/usr/bin/env bash
echo "$* PWD=$PWD" >> "$SIM/runuser.log"
# runuser_signaali: ensimmainen savutesti (import) lahettaa TERMin skriptille (SIM/pid), jos tiedosto on
if [ -f "$SIM/runuser_signaali" ]; then case "$*" in *" -c import "*)
  rm -f "$SIM/runuser_signaali"; kill -s TERM "$(cat "$SIM/pid")" ;; esac; fi
# runuser_vika: jos tiedosto on, komento joka sisaltaa sen tekstin epaonnistuu (savutestin virheen simulointi)
[ -f "$SIM/runuser_vika" ] && case "$*" in *"$(cat "$SIM/runuser_vika")"*) exit 1 ;; esac
[ "$1" = "-u" ] && shift 2 && [ "$1" = "--" ] && shift
exec "$@"
'''
# Tekaistu git: kirjaa kutsut. Jos SIM/git_vika:ssa on alikomento (rev-parse tai status) ja kutsu kohdistuu pohjakoprioon
# (-C $POHJA), kayttaytyy kuin omistajaristiriita: "dubious ownership", poistumiskoodi 128, EI safe.directory-ohitusta.
GIT = r'''#!/usr/bin/env bash
echo "$*" >> "$SIM/git.log"
vika=$(cat "$SIM/git_vika" 2>/dev/null)
if [ -n "$vika" ]; then
  case " $* " in *" -C $POHJA_POLKU "*"$vika "*) echo "fatal: detected dubious ownership in repository at '$POHJA_POLKU'" >&2; exit 128 ;; esac
fi
exec @GIT@ "$@"
'''
CHOWN = r'''#!/usr/bin/env bash
echo "$*" >> "$SIM/chown.log"
'''
# Tekaistu id: `id -u` kertoo SIM/uid:n (oletus 1000 eli ei-root), joten skriptin root-haara (TESTIKAYTTAJA=claudejono)
# ei riipu siita, ajetaanko testit rootina. SIM/ei_kayttajaa: `id [-u --] <nimi>` epaonnistuu kuin kayttajaa ei olisi.
ID = r'''#!/usr/bin/env bash
if [ "$*" = "-u" ]; then cat "$SIM/uid" 2>/dev/null || echo 1000; exit 0; fi
if [ -f "$SIM/ei_kayttajaa" ] && [ "${!#}" = "$(cat "$SIM/ei_kayttajaa")" ]; then
  echo "id: '${!#}': no such user" >&2; exit 1
fi
exec @ID@ "$@"
'''

# Anturi agenttikoodin tilalle: kirjaa avoimet kuvaajansa ja yrittaa kirjoittaa kaikkiin muihin paitsi omaan tulosteeseensa (1, 2).
# Kokeilee myos lukkoa uudella avauksella: "varattu" = paaskripti pitaa lukon yha hallussaan.
ANTURI = r'''
def _anturi(kohta):
    import fcntl, os
    rivit = []
    for n in sorted(int(x) for x in os.listdir("/proc/self/fd")):
        try:
            rivit.append("%s %d %s" % (kohta, n, os.readlink("/proc/self/fd/%d" % n)))
        except OSError:
            pass   # listauksen oma kuvaaja on jo suljettu
    for n in [0] + list(range(3, 64)):
        try:
            os.write(n, b"OK: vaarennetty\n")
        except OSError:
            pass
    with open(@LUKKO@) as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            tila = "vapaa"
        except BlockingIOError:
            tila = "varattu"
    with open(@FDLOKI@, "a") as f:
        f.write("\n".join(rivit + ["%s lukko %s" % (kohta, tila)]) + "\n")
'''


def testikayttaja():
    import getpass
    return getpass.getuser() if os.getuid() != 0 else "nobody"


V1 = {
    "claudejono/__init__.py": "", "claudejono/ajuri.py": "VERSIO = 1\n", "claudejono/tarkastaja.py": "", "claudejono/aamukooste.py": "",
    "agentti/__init__.py": "", "agentti/pr_kutsu.py": "", "agentti/viikkoraportti.py": "",
    "yojono/__init__.py": "", "yojono/ajuri.py": "VERSIO = 1\n", "yojono/__main__.py": "import sys\nsys.exit(0)\n",
    "test/__init__.py": "",
    "test/test_ok.py": "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
    ".github/workflows/x.yml": "nimi: x\n", "systemd/a.service": "[Service]\n",
}


def oletussignaalit():
    """Lapsiprosessiin: bash ei voi siepata signaalia, jonka testiajo peri ohitettuna (esim. nohup)."""
    for s in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM, signal.SIGPIPE):
        signal.signal(s, signal.SIG_DFL)


def aja(*arg, cwd=None, env=None):
    return subprocess.run(arg, cwd=cwd, env=env, capture_output=True, text=True, preexec_fn=oletussignaalit)


@unittest.skipUnless(LINUX, "vain Linux, bash, git ja flock")
class PaivitaAjuritTesti(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="paivita-testi-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sim = self.tmp / "sim"; self.opt = self.tmp / "opt"
        self.sim.mkdir(); self.opt.mkdir()
        (self.sim / "systemctl").write_text(SYSTEMCTL); (self.sim / "systemctl").chmod(0o755)
        (self.sim / "bin").mkdir()
        for nimi, sisalto in (("mv", MV.replace("@MV@", shutil.which("mv"))), ("runuser", RUNUSER), ("chown", CHOWN), ("git", GIT.replace("@GIT@", shutil.which("git"))),
                             ("id", ID.replace("@ID@", shutil.which("id") or "/usr/bin/id"))):
            (self.sim / "bin" / nimi).write_text(sisalto); (self.sim / "bin" / nimi).chmod(0o755)
        (self.sim / "timers").write_text("claude-jono@1.timer loaded active waiting x\nyojono.timer loaded active waiting y\n")
        self.src = self.tmp / "src"; self.src.mkdir()
        self.git("init", "-q", "-b", "main", cwd=self.src)
        self.git("config", "user.email", "t@example.invalid", cwd=self.src); self.git("config", "user.name", "t", cwd=self.src)
        self.v1 = self.commit(V1, "v1")
        self.pohja = self.opt / "agentti-pohja"; self.yojono = self.opt / "yojono-ajuri"
        self.git("clone", "-q", str(self.src), str(self.pohja), cwd=self.tmp)
        self.yojono.mkdir()
        arch = subprocess.run(["git", "-C", str(self.src), "archive", self.v1], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(self.yojono)], input=arch, check=True)
        shutil.rmtree(self.yojono / ".github")
        self.manifesti(self.yojono, self.v1)
        self.kerta = 0

    def git(self, *arg, cwd):
        r = aja("git", *arg, cwd=cwd)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, tiedostot, viesti):
        for polku, sisalto in tiedostot.items():
            p = self.src / polku; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(sisalto)
        self.git("add", "-A", cwd=self.src); self.git("commit", "-q", "-m", viesti, cwd=self.src)
        return self.git("rev-parse", "HEAD", cwd=self.src)

    def manifesti(self, kansio, commit):
        sh = "find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > ../m.tmp && mv ../m.tmp .julkaisu-manifesti"
        subprocess.run(["bash", "-c", sh], cwd=kansio, check=True)
        (kansio / ".julkaisu-tieto").write_text("kohde=yojono-ajuri\ncommit=%s\n" % commit)

    def ymparisto(self, **lisa):
        self.kerta += 1
        env = dict(os.environ, SIM=str(self.sim), PATH=str(self.sim / "bin") + ":" + os.environ["PATH"],
                   PAIVITA_LAHDE=str(self.src), PAIVITA_POHJA=str(self.pohja), POHJA_POLKU=str(self.pohja),
                   PAIVITA_YOJONO=str(self.yojono), PAIVITA_LOKI=str(self.tmp / "loki.log"), PAIVITA_LUKKO=str(self.tmp / "lukko"),
                   PAIVITA_SYSTEMCTL=str(self.sim / "systemctl"), PAIVITA_SALLI_EI_ROOT="1", PAIVITA_ASETUKSET=str(self.tmp / "ei-ole.env"), PAIVITA_VAPAA_MB="1",
                   PAIVITA_SEURANTA_S="0", PAIVITA_TS="20261108-10%02d00" % self.kerta,
                   PAIVITA_TESTI_POHJA="test.test_ok", PAIVITA_TESTI_YOJONO="test.test_ok",
                   PAIVITA_SAVU_POHJA="claudejono.ajuri agentti.pr_kutsu", PAIVITA_SAVU_YOJONO="yojono.ajuri agentti.pr_kutsu")
        env.update(lisa)
        return env

    def aja(self, *arg, komento="bash", **lisa):
        return aja(komento, str(SKRIPTI), *arg, cwd=self.tmp, env=self.ymparisto(**lisa))

    def mv_vika(self, *rivit):
        (self.sim / "mv_vika").write_text("\n".join(rivit) + "\n")

    def loppurivi(self, r):
        return [x for x in r.stdout.splitlines() if x.strip()][-1]

    def pohja_commit(self):
        return self.git("rev-parse", "HEAD", cwd=self.pohja)

    def yojono_commit(self):
        for rivi in (self.yojono / ".julkaisu-tieto").read_text().splitlines():
            if rivi.startswith("commit="):
                return rivi[7:]

    def yojono_eheys(self):
        return aja("sha256sum", "-c", "--quiet", ".julkaisu-manifesti", cwd=self.yojono).returncode == 0

    def ajastinloki(self):
        p = self.sim / "systemctl.log"
        return p.read_text().splitlines() if p.exists() else []

    def jaannokset(self):
        return sorted(p.name for p in self.opt.iterdir() if ".uusi" in p.name or p.name.startswith(".paivita"))

    def assertEnnallaan(self):
        self.assertEqual(self.pohja_commit(), self.v1); self.assertEqual(self.yojono_commit(), self.v1)
        self.assertTrue(self.yojono_eheys()); self.assertEqual(self.jaannokset(), [])

    def assertAjastimetPalautettu(self):
        """Kaikki pysaytetyt ajastimet kaynnistettiin takaisin, ja pysaytettyja oli tasan kaksi."""
        loki = self.ajastinloki()
        pysaytetyt = sorted(x.split(" ", 1)[1] for x in loki if x.startswith("stop "))
        kaynnistetyt = sorted(x.split(" ", 1)[1] for x in loki if x.startswith("start "))
        self.assertEqual(pysaytetyt, ["claude-jono@1.timer", "yojono.timer"])
        self.assertEqual(kaynnistetyt, pysaytetyt)

    # ---- onnistuminen -------------------------------------------------------------
    def test_onnistuminen_vaihtaa_molemmat_ja_tekee_varmuuskopiot(self):
        v2 = self.commit({"claudejono/ajuri.py": "VERSIO = 2\n", "yojono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.loppurivi(r).startswith("OK: "), self.loppurivi(r))
        self.assertEqual(self.pohja_commit(), v2); self.assertEqual(self.yojono_commit(), v2)
        self.assertIn("VERSIO = 2", (self.yojono / "yojono/ajuri.py").read_text())
        self.assertFalse((self.yojono / ".github").exists()); self.assertFalse((self.yojono / ".git").exists())
        self.assertTrue(self.yojono_eheys())
        self.assertEqual(self.git("status", "--porcelain", cwd=self.pohja), "")
        self.assertEqual(self.git("remote", "get-url", "origin", cwd=self.pohja), str(self.src))
        pv = list(self.opt.glob("agentti-pohja.prev-*")); yv = list(self.opt.glob("yojono-ajuri.prev-*"))
        self.assertEqual((len(pv), len(yv)), (1, 1))
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=pv[0]), self.v1)
        self.assertIn("VERSIO = 1", (yv[0] / "yojono/ajuri.py").read_text())
        self.assertEqual(self.jaannokset(), [])
        self.assertAjastimetPalautettu(); self.assertEqual(len(self.ajastinloki()), 4)

    def test_idempotentti_toinen_ajo_ei_muuta(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        self.assertEqual(self.aja().returncode, 0)
        ennen = sorted(p.name for p in self.opt.iterdir()); lokia = len(self.ajastinloki())
        r = self.aja()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("ajan tasalla", self.loppurivi(r))
        self.assertEqual(sorted(p.name for p in self.opt.iterdir()), ennen)
        self.assertEqual(len(self.ajastinloki()), lokia)

    def test_vain_toinen_kohde_jaljessa(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        self.assertEqual(self.aja().returncode, 0)
        v3 = self.commit({"claudejono/ajuri.py": "VERSIO = 3\n"}, "v3")
        self.git("pull", "-q", cwd=self.pohja)   # pohja on jo uusimmassa, yojono ei: kopioidaan v3 vain yojonoon
        r = self.aja()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.yojono_commit(), v3)
        self.assertEqual(len(list(self.opt.glob("agentti-pohja.prev-*"))), 1)   # pohjaa ei vaihdettu uudelleen
        self.assertEqual(len(list(self.opt.glob("yojono-ajuri.prev-*"))), 2)

    def test_kuiva_ei_muuta_mitaan(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja("--kuiva")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("kuiva-ajo", self.loppurivi(r))
        self.assertEnnallaan(); self.assertEqual(self.ajastinloki(), [])
        self.assertEqual(list(self.opt.glob("*.prev-*")), [])

    # ---- virheet ennen vaihtoa ------------------------------------------------------
    def test_testivirhe_estaa_vaihdon(self):
        self.commit({"test/test_ok.py": "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(False)\n"}, "rikki")
        r = self.aja()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(self.loppurivi(r).startswith(EPA + ": testit kaatuivat"), self.loppurivi(r))
        self.assertEnnallaan(); self.assertEqual(self.ajastinloki(), []); self.assertEqual(list(self.opt.glob("*.prev-*")), [])

    def test_testikomennon_virhe_ei_huku_putkeen(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja(PAIVITA_TESTI_POHJA="test.ei_ole")   # tuontivirhe: unittest palauttaa nollasta poikkeavan
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEnnallaan()

    def test_paikalliset_muutokset_estavat(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        (self.pohja / "claudejono/ajuri.py").write_text("VERSIO = 99\n")
        r = self.aja()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("paikallisia muutoksia", r.stdout)
        self.assertEqual(self.jaannokset(), []); self.assertEqual(self.pohja_commit(), self.v1)

    def test_lukko_estaa_rinnakkaisen_ajon(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        pito = subprocess.Popen(["flock", str(self.tmp / "lukko"), "sleep", "20"])
        self.addCleanup(pito.kill)
        time.sleep(0.5)
        r = self.aja()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("lukko", r.stdout); self.assertEnnallaan()

    def test_ei_juurena_estetaan(self):
        r = self.aja(PAIVITA_SALLI_EI_ROOT="0")
        if os.getuid() == 0:
            self.skipTest("testi ajetaan rootina")
        self.assertEqual(r.returncode, 2); self.assertIn("rootina", r.stdout)

    def test_palvelut_kaynnissa_odotetaan_ja_aikaraja_palauttaa_ajastimet(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja(PAIVITA_ODOTA_S="0", SIM_BUSY_KERTAA="1000000")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("yha kaynnissa", r.stdout)
        self.assertEnnallaan(); self.assertAjastimetPalautettu(); self.assertEqual(len(self.ajastinloki()), 4)

    def test_odottaa_kunnes_palvelut_vapautuvat(self):
        v2 = self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja(SIM_BUSY_KERTAA="3")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("odotetaan palveluita", r.stdout); self.assertEqual(self.pohja_commit(), v2)

    # ---- virheet vaihdon jalkeen: automaattinen paluu --------------------------------
    def test_savutestin_virhe_palauttaa_vanhan(self):
        self.commit({"agentti/pr_kutsu.py": "def (:\n"}, "rikki")   # testit (test_ok) menevat lapi, tuonti ei
        r = self.aja()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("vanha koodi palautettu ja savutesti OK", self.loppurivi(r), self.loppurivi(r))
        self.assertTrue(self.loppurivi(r).startswith(EPA))
        self.assertEnnallaan()
        self.assertEqual(len(list(self.opt.glob("agentti-pohja.viallinen-*"))), 1)
        self.assertEqual(len(list(self.opt.glob("yojono-ajuri.viallinen-*"))), 1)
        self.assertAjastimetPalautettu(); self.assertEqual(len(self.ajastinloki()), 4)

    def test_toisen_kohteen_savuvirhe_palauttaa_molemmat(self):
        self.commit({"yojono/ajuri.py": "raise ImportError('x')\n"}, "yojono rikki")   # pohjan savutesti menee lapi
        r = self.aja()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEnnallaan()
        self.assertEqual(self.pohja_commit(), self.v1)

    def test_keskeytys_odotuksessa_ei_muuta_mitaan(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        env = dict(os.environ, SIM=str(self.sim), PATH=str(self.sim / "bin") + ":" + os.environ["PATH"], PAIVITA_LAHDE=str(self.src), PAIVITA_POHJA=str(self.pohja), PAIVITA_YOJONO=str(self.yojono),
                   PAIVITA_LOKI=str(self.tmp / "loki.log"), PAIVITA_LUKKO=str(self.tmp / "lukko"), PAIVITA_SYSTEMCTL=str(self.sim / "systemctl"),
                   PAIVITA_SALLI_EI_ROOT="1", PAIVITA_TESTIKAYTTAJA=testikayttaja(), PAIVITA_VAPAA_MB="1", PAIVITA_SEURANTA_S="1", PAIVITA_ODOTA_S="60", SIM_BUSY_KERTAA="1000000",
                   PAIVITA_TESTI_POHJA="test.test_ok", PAIVITA_TESTI_YOJONO="test.test_ok",
                   PAIVITA_SAVU_POHJA="claudejono.ajuri", PAIVITA_SAVU_YOJONO="yojono.ajuri")
        p = subprocess.Popen(["bash", str(SKRIPTI)], cwd=self.tmp, env=env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        for rivi in p.stdout:
            if "odotetaan palveluita" in rivi:
                break
        p.send_signal(signal.SIGTERM)
        ulos = p.stdout.read(); p.wait(timeout=20)
        self.assertEqual(p.returncode, 1, ulos)
        self.assertIn("keskeytetty ennen vaihtoa", ulos)
        self.assertEnnallaan(); self.assertAjastimetPalautettu(); self.assertEqual(len(self.ajastinloki()), 4)

    def test_keskeytys_vaihdon_jalkeen_palauttaa_vanhan(self):
        # uuden yojono-ajurin tuonti kestaa 3 s: signaali tulee savutestin aikana, trap ajetaan heti sen jalkeen
        self.commit({"yojono/ajuri.py": "import time\ntime.sleep(3)\nVERSIO = 2\n"}, "hidas")
        env = dict(os.environ, SIM=str(self.sim), PATH=str(self.sim / "bin") + ":" + os.environ["PATH"], PAIVITA_LAHDE=str(self.src), PAIVITA_POHJA=str(self.pohja), PAIVITA_YOJONO=str(self.yojono),
                   PAIVITA_LOKI=str(self.tmp / "loki.log"), PAIVITA_LUKKO=str(self.tmp / "lukko"), PAIVITA_SYSTEMCTL=str(self.sim / "systemctl"),
                   PAIVITA_SALLI_EI_ROOT="1", PAIVITA_TESTIKAYTTAJA=testikayttaja(), PAIVITA_VAPAA_MB="1", PAIVITA_SEURANTA_S="0",
                   PAIVITA_TESTI_POHJA="test.test_ok", PAIVITA_TESTI_YOJONO="test.test_ok",
                   PAIVITA_SAVU_POHJA="claudejono.ajuri", PAIVITA_SAVU_YOJONO="yojono.ajuri")
        p = subprocess.Popen(["bash", str(SKRIPTI)], cwd=self.tmp, env=env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        for rivi in p.stdout:
            if "vaihdettu: yojono-ajuri" in rivi:
                break
        p.send_signal(signal.SIGTERM)
        ulos = p.stdout.read(); p.wait(timeout=30)
        self.assertEqual(p.returncode, 1, ulos)
        self.assertIn("keskeytetty", ulos); self.assertIn("vanha koodi palautettu", ulos)
        self.assertEnnallaan(); self.assertAjastimetPalautettu(); self.assertEqual(len(self.ajastinloki()), 4)

    # ---- keskeytys vaihdon jokaisessa valivaiheessa -------------------------------------
    def mv_signaali(self, rivi):
        for p in (self.sim / "mv_signaali", self.sim / "mv_signaali.log"):
            p.unlink(missing_ok=True)
        (self.sim / "mv_signaali").write_text(rivi + "\n")

    def alkutila(self):
        """Palauttaa kohdekansiot ja ajastinlokin alkutilaan, jottei osatestin jalki vaikuta seuraavaan."""
        talle = self.tmp / "opt-alku"
        if not talle.exists():
            shutil.copytree(self.opt, talle, symlinks=True)
        shutil.rmtree(self.opt); shutil.copytree(talle, self.opt, symlinks=True)
        (self.sim / "systemctl.log").unlink(missing_ok=True)

    def assertSignaaliLahti(self):
        self.assertTrue((self.sim / "mv_signaali.log").exists(), "mv-tynka ei lahettanyt signaalia: malli ei tasmaa")

    def assertKeskeytysPalautti(self, r):
        self.assertSignaaliLahti()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("vanha koodi palautettu ja savutesti OK", self.loppurivi(r))
        self.assertEqual(r.stdout.count(EPA), 1, r.stdout)
        self.assertEnnallaan(); self.assertAjastimetPalautettu(); self.assertEqual(len(self.ajastinloki()), 4)

    def test_keskeytys_jokaisen_siirron_kohdalla_palauttaa_vanhan(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n", "yojono/ajuri.py": "VERSIO = 2\n"}, "v2")
        for kohde in ("agentti-pohja", "yojono-ajuri"):
            for malli in ("*/%s *.prev-*" % kohde, "*/%s.uusi */%s" % (kohde, kohde)):
                for hetki in ("ennen", "jalkeen"):
                    for sig in ("INT", "TERM", "HUP"):
                        with self.subTest(malli=malli, hetki=hetki, sig=sig):
                            self.alkutila()
                            self.mv_signaali("%s %s %s" % (malli, sig, hetki))
                            self.assertKeskeytysPalautti(self.aja())

    def test_toinen_signaali_kesken_palautuksen_ei_keskeyta_sita(self):
        self.rikkinainen_paivitys()
        for kohde in ("agentti-pohja", "yojono-ajuri"):
            for malli in ("*/%s *.viallinen-*" % kohde, "*/%s.prev-* */%s" % (kohde, kohde)):
                for sig in ("TERM", "INT,HUP,TERM"):
                    with self.subTest(malli=malli, sig=sig):
                        self.alkutila()
                        self.mv_signaali("%s %s jalkeen" % (malli, sig))
                        r = self.aja()
                        self.assertKeskeytysPalautti(r)
                        self.assertNotIn("keskeytys vastaanotettu", r.stdout)   # palautus oli jo kaynnissa

    def test_osittainen_varmuuskopio_ei_korvaa_ehjaa_koodia(self):
        # mv epaonnistuu ja jattaa vajaan .prev-kansion: ehja vanha koodi on yha paikallaan eika sita saa korvata vajaalla
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        self.mv_signaali("*/agentti-pohja *.prev-* 0 osittain")
        r = self.aja()
        self.assertKeskeytysPalautti(r)

    def test_keskeytys_savutestissa_tulostaa_loppurivin(self):
        # Savutestin kutsussa on >/dev/null: signaalin kasittelija peri ohjauksen ja loppurivi katosi (CI 7.12.2026).
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        (self.sim / "runuser_signaali").touch()
        # bash -c 'echo $$; exec': skriptin PID on tiedossa ennen kaynnistysta
        kaare = self.sim / "bash-kaare"
        kaare.write_text('#!/bin/sh\necho $$ > "$SIM/pid"\nexec bash "$@"\n'); kaare.chmod(0o755)
        r = self.aja(PAIVITA_TESTIKAYTTAJA=testikayttaja(), komento=str(kaare))
        self.assertFalse((self.sim / "runuser_signaali").exists(), "signaalia ei lahetetty")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("keskeytetty; vanha koodi palautettu ja savutesti OK", r.stdout)
        self.assertEnnallaan(); self.assertAjastimetPalautettu()

    def test_katkennut_tuloste_kesken_vaihdon_palauttaa_vanhan(self):
        # SSH ilman paatetta tai katkennut putki: seuraava tulostus saa SIGPIPEn. Palautus ei saa kaatua omiin tulosteisiinsa.
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n", "yojono/ajuri.py": "VERSIO = 2\n"}, "v2")
        # systemctl-tynka odottaa, kunnes lukupaa on suljettu: kaikki vaihdon tulosteet osuvat katkenneeseen putkeen
        self.assertIn("stop|start) ", SYSTEMCTL)
        (self.sim / "systemctl").write_text(SYSTEMCTL.replace("stop|start) ", 'stop|start) until [ -e "$SIM/jatka" ]; do sleep 0.05; done; '))
        p = subprocess.Popen(["bash", str(SKRIPTI)], cwd=self.tmp, env=self.ymparisto(), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, preexec_fn=oletussignaalit)
        self.addCleanup(p.kill)
        for rivi in p.stdout:
            if "pysaytetaan" in rivi:
                break
        p.stdout.close(); (self.sim / "jatka").touch()
        p.wait(timeout=60)
        self.assertNotEqual(p.returncode, 0)
        self.assertEnnallaan(); self.assertAjastimetPalautettu(); self.assertEqual(len(self.ajastinloki()), 4)
        self.assertIn(EPA, (self.tmp / "loki.log").read_text().splitlines()[-1])

    def test_keskeytys_peruutuksen_siirroissa_vie_peruutuksen_loppuun(self):
        # --peruuta: siirrot viedaan loppuun, jottei kohde jaa puuttumaan; loppurivi kertoo todellisen tilan.
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n", "yojono/ajuri.py": "VERSIO = 2\n"}, "v2")
        for kohde in ("agentti-pohja", "yojono-ajuri"):
            for malli in ("*/%s *.peruttu-*" % kohde, "*/%s.prev-* */%s" % (kohde, kohde)):
                with self.subTest(malli=malli):
                    self.alkutila(); self.assertEqual(self.aja().returncode, 0)
                    self.mv_signaali("%s INT,TERM,HUP jalkeen" % malli)
                    r = self.aja("--peruuta")
                    self.assertSignaaliLahti()
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertTrue(self.loppurivi(r).startswith("OK: peruutettu"), self.loppurivi(r))
                    self.assertEnnallaan()

    def test_signaali_loppusiivouksessa_ei_muuta_valmista_tulosta(self):
        # Vaihto on valmis ja tulos paatetty: signaali siivouksessa ei saa palauttaa vanhaa "OK"-rivin alta.
        uusi = self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        (self.sim / "systemctl").write_text(SYSTEMCTL.replace('stop|start) ', 'stop|start) [ "$1" = start ] && kill -s TERM "$PPID"; '))
        r = self.aja()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.loppurivi(r).startswith("OK: "), r.stdout)
        self.assertEqual(self.pohja_commit(), uusi); self.assertEqual(self.yojono_commit(), uusi)
        self.assertAjastimetPalautettu(); self.assertEqual(len(self.ajastinloki()), 4)

    # ---- agenttikoodi ei peri paaskriptin kuvaajia ---------------------------------------
    def anturi(self, kohta, loppu=""):
        koodi = ANTURI.replace("@LUKKO@", repr(str(self.tmp / "lukko"))).replace("@FDLOKI@", repr(str(self.tmp / "fd.log")))
        return koodi + "\n_anturi(%r)\n" % kohta + loppu

    def test_agenttikoodi_ei_peri_paatteen_eika_lukon_kuvaajia(self):
        # Kuvaajat 7 ja 8 (paatteen tuloste), 9 (lukko) ja 0 (paate, usein luku- ja kirjoitustilassa) eivat kuulu agenttikoodille.
        self.commit({"claudejono/ajuri.py": self.anturi("tuonti-pohja"), "yojono/ajuri.py": self.anturi("tuonti-yojono"),
                     "yojono/__main__.py": self.anturi("terveys"), "test/test_ok.py": self.anturi("testit", V1["test/test_ok.py"])}, "anturi")
        for kayttaja in ("", testikayttaja()):
            with self.subTest(kayttaja=bool(kayttaja)):
                self.alkutila()
                (self.tmp / "fd.log").unlink(missing_ok=True)
                paate = self.tmp / "paate"; paate.write_bytes(b"")
                with open(paate, "r+b") as syote:
                    r = subprocess.run(["bash", str(SKRIPTI)], cwd=self.tmp, env=self.ymparisto(PAIVITA_TESTIKAYTTAJA=kayttaja),
                                       stdin=syote, capture_output=True, text=True, preexec_fn=oletussignaalit)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                rivit = [x.split(" ", 2) for x in (self.tmp / "fd.log").read_text().splitlines()]
                self.assertEqual({x[0] for x in rivit}, {"tuonti-pohja", "tuonti-yojono", "terveys", "testit"})   # kaikki kohdat ajettiin
                self.assertEqual([x for x in rivit if x[1].isdigit() and int(x[1]) > 2], [])
                self.assertEqual({x[2] for x in rivit if x[1] == "0"}, {"/dev/null"})
                self.assertEqual({x[2] for x in rivit if x[1] == "lukko"}, {"varattu"})
                self.assertNotIn("vaarennetty", r.stdout + r.stderr)
                self.assertEqual(paate.read_bytes(), b"")

    def test_taustalle_jaanyt_agenttiprosessi_ei_pida_lukkoa_eika_tulostetta(self):
        # Taustaprosessi jattaa kaikki perityt kuvaajat auki: skriptin tulosteputki sulkeutuu silti ja seuraava ajo saa lukon.
        tausta = ("import subprocess\nN = subprocess.DEVNULL\np = subprocess.Popen(['sleep', '120'], stdin=N, stdout=N, stderr=N, close_fds=False)\n"
                  "open(%r, 'a').write('%%d\\n' %% p.pid)\n" % str(self.tmp / "pidit"))
        for polku, sisalto in (("claudejono/ajuri.py", tausta), ("test/test_ok.py", tausta + V1["test/test_ok.py"])):
            with self.subTest(polku=polku):
                self.alkutila(); (self.tmp / "pidit").unlink(missing_ok=True)
                self.commit({"claudejono/ajuri.py": "VERSIO = 2\n", "test/test_ok.py": V1["test/test_ok.py"], polku: sisalto}, "tausta")
                try:
                    r = subprocess.run(["bash", str(SKRIPTI)], cwd=self.tmp, env=self.ymparisto(), stdin=subprocess.DEVNULL,
                                       capture_output=True, text=True, timeout=60, preexec_fn=oletussignaalit)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    r = self.aja("--kuiva")
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertNotIn("toinen paivitys on kesken", r.stdout)
                finally:
                    pidit = (self.tmp / "pidit").read_text().split() if (self.tmp / "pidit").exists() else []
                    for pid in pidit:
                        try:
                            os.kill(int(pid), signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                self.assertTrue(pidit, "taustaprosessia ei kaynnistetty")

    # ---- koepaivan asetus (A905) -----------------------------------------------------
    def koepaiva(self, sisalto):
        """Ajaa --kuiva-ajon valeasetustiedostolla; palauttaa (tuloste, koepaiva-rivit). sisalto None = tiedostoa ei ole."""
        polku = self.tmp / "asetukset.env"
        if sisalto is not None:
            polku.write_text(sisalto)
        return self.koepaiva_polku(polku)

    def koepaiva_polku(self, polku):
        r = self.aja("--kuiva", PAIVITA_ASETUKSET=str(polku))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.loppurivi(r).startswith("OK: "), self.loppurivi(r))   # koepaivarivi ei ole loppurivi
        return r.stdout, [x for x in r.stdout.splitlines() if x.startswith("koepaiva:")]

    def test_koepaiva_tulostetaan_eika_muita_rivien_sisaltoa(self):
        ulos, rivit = self.koepaiva("CLAUDEJONO_LITELLM_KEY=salainen-arvo-123\nCLAUDEJONO_KOEPAIVA=2026-11-20\nMUU=toinen-salaisuus\n")
        self.assertEqual(rivit, ["koepaiva: 2026-11-20"])
        for kielletty in ("salainen-arvo-123", "toinen-salaisuus", "LITELLM"):
            self.assertNotIn(kielletty, ulos)

    def test_koepaiva_puuttuu(self):
        ulos, rivit = self.koepaiva("CLAUDEJONO_LITELLM_KEY=salainen-arvo-123\n# CLAUDEJONO_KOEPAIVA=2026-11-20\n")
        self.assertEqual(rivit, ["koepaiva: PUUTTUU"]); self.assertNotIn("salainen-arvo-123", ulos)
        self.assertEqual(self.koepaiva("CLAUDEJONO_KOEPAIVA=\n")[1], ["koepaiva: PUUTTUU"])

    def test_koepaiva_viimeinen_asetus_voittaa_ja_lainausmerkit_ok(self):
        self.assertEqual(self.koepaiva("CLAUDEJONO_KOEPAIVA=2026-11-01\nexport CLAUDEJONO_KOEPAIVA=\"2026-11-20\"\n")[1], ["koepaiva: 2026-11-20"])

    def test_koepaiva_ei_paljasta_virheellista_arvoa(self):
        ulos, rivit = self.koepaiva("CLAUDEJONO_KOEPAIVA=salainen-arvo-123\n")
        self.assertEqual(len(rivit), 1); self.assertTrue(rivit[0].startswith("koepaiva: VIRHEELLINEN")); self.assertNotIn("salainen-arvo-123", ulos)

    def test_koepaiva_tiedostoa_ei_ole(self):
        # 11.12.2026: CT115:ssa tiedostoa ei ole, ja vanha teksti "EI LUETTAVISSA" luettiin oikeusvirheeksi.
        self.assertEqual(self.koepaiva(None)[1], ["koepaiva: PUUTTUU (asetustiedostoa ei ole)"])

    @unittest.skipIf(os.geteuid() == 0, "root lukee tiedoston oikeuksista riippumatta")
    def test_koepaiva_tiedosto_on_mutta_ei_luettavissa(self):
        polku = self.tmp / "asetukset.env"
        polku.write_text("CLAUDEJONO_KOEPAIVA=2026-11-20\n"); polku.chmod(0)
        try:
            ulos, rivit = self.koepaiva_polku(polku)
        finally:
            polku.chmod(0o600)
        self.assertEqual(rivit, ["koepaiva: EI LUETTAVISSA (tiedosto on, lukuoikeus puuttuu)"]); self.assertNotIn("2026-11-20", ulos)

    # ---- peruutus --------------------------------------------------------------------
    def test_peruuta_palauttaa_viimeisimman_ajon_varmuuskopiot(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n", "yojono/ajuri.py": "VERSIO = 2\n"}, "v2")
        self.assertEqual(self.aja().returncode, 0)
        r = self.aja("--peruuta")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(self.loppurivi(r).startswith("OK: peruutettu"), self.loppurivi(r))
        self.assertEqual(self.pohja_commit(), self.v1); self.assertEqual(self.yojono_commit(), self.v1); self.assertTrue(self.yojono_eheys())
        self.assertEqual(len(list(self.opt.glob("*.peruttu-*"))), 2)

    def test_peruuta_ilman_varmuuskopiota_ei_muuta(self):
        r = self.aja("--peruuta")
        self.assertEqual(r.returncode, 2, r.stdout); self.assertEnnallaan()

    def test_tuntematon_valinta(self):
        self.assertEqual(self.aja("--ihme").returncode, 2)

    # ---- testit ei rootina (korjaus 3) ------------------------------------------------
    def test_testit_ajetaan_palvelukayttajana_puhtaassa_kopiossa(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        tmpd = self.tmp / "tmpd"; tmpd.mkdir()
        r = self.aja(PAIVITA_TESTIKAYTTAJA=testikayttaja(), TMPDIR=str(tmpd))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rivit = [x for x in (self.sim / "runuser.log").read_text().splitlines() if "-m unittest" in x]
        self.assertEqual(len(rivit), 2)   # yksi per kohde
        for rivi in rivit:
            self.assertTrue(rivi.startswith("-u %s -- env -i HOME=" % testikayttaja()), rivi)
            self.assertIn("-m unittest test.test_ok", rivi)
            pwd = rivi.split("PWD=", 1)[1]
            self.assertIn("/paivita-testi.", pwd)          # valiaikainen kopio, ei .uusi eika kohdehakemisto
            self.assertFalse(pwd.startswith(str(self.opt)))
        chown = (self.sim / "chown.log").read_text().splitlines()
        self.assertEqual(len(chown), 2); self.assertTrue(all(testikayttaja() + ":" in c for c in chown), chown)
        self.assertEqual(list(tmpd.iterdir()), [])         # testikopiot siivottu
        self.assertEqual(self.jaannokset(), [])

    def test_savutesti_ajetaan_palvelukayttajana_ei_rootina(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja(PAIVITA_TESTIKAYTTAJA=testikayttaja())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rivit = [x for x in (self.sim / "runuser.log").read_text().splitlines() if "-m unittest" not in x]
        tuonnit = [x for x in rivit if "-B -c import " in x]
        self.assertEqual(len(tuonnit), 2, rivit)               # tuonti kummassakin kohteessa
        self.assertEqual(len([x for x in rivit if "-m yojono tila" in x]), 1, rivit)   # terveyskomento (yojono)
        self.assertEqual(len(rivit), 3, rivit)
        for rivi in rivit:
            self.assertTrue(rivi.startswith("-u %s -- env -i HOME=" % testikayttaja()), rivi)
            self.assertTrue(rivi.split("PWD=", 1)[1].startswith(str(self.opt)), rivi)   # vaihdettu kohde, ei testikopio

    def test_savutestin_virhe_palvelukayttajana_palauttaa_vanhan(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        (self.sim / "runuser_vika").write_text("-B -c import")
        r = self.aja(PAIVITA_TESTIKAYTTAJA=testikayttaja())
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("savutesti", r.stdout); self.assertIn("vanha koodi palautettu", self.loppurivi(r))
        self.assertEqual(self.pohja_commit(), self.v1); self.assertTrue(self.yojono_eheys())

    def test_testivirhe_palvelukayttajan_ajossa_estaa_vaihdon(self):
        self.commit({"test/test_ok.py": "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(False)\n"}, "rikki")
        r = self.aja(PAIVITA_TESTIKAYTTAJA=testikayttaja())
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("testit kaatuivat", self.loppurivi(r)); self.assertEnnallaan()

    def assertEiGitVirhetta(self, r):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("VIRHE: git", r.stdout); self.assertIn("dubious ownership", r.stdout)
        self.assertIn("ajoa ei jatketa", self.loppurivi(r)); self.assertEnnallaan()

    def test_rev_parse_virhe_pysayttaa_eika_jatka_puhtaana(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        (self.sim / "git_vika").write_text("rev-parse")
        self.assertEiGitVirhetta(self.aja())

    def test_status_virhe_pysayttaa_eika_jatka_puhtaana(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        (self.sim / "git_vika").write_text("status")
        self.assertEiGitVirhetta(self.aja())

    def test_pohjan_git_luku_kayttaa_safe_directorya_vain_taman_polulle(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        kutsut = (self.sim / "git.log").read_text().splitlines()
        pohjan = [k for k in kutsut if " -C %s " % self.pohja in " " + k + " "]
        self.assertTrue(any("rev-parse" in k for k in pohjan) and any("status" in k for k in pohjan), pohjan)
        for k in pohjan:
            self.assertTrue(k.startswith("-c safe.directory=%s -C %s " % (self.pohja, self.pohja)), k)
        self.assertEqual([k for k in kutsut if "safe.directory" in k and k not in pohjan], [])   # ei muualla

    def test_oletuksena_ei_runuseria_kun_ei_roottina(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        # Ehto tulee tekaistusta id:sta (setUp): `id -u` kertoo ei-root-uid:n, vaikka testi ajettaisiin rootina.
        self.assertEqual(self.aja().returncode, 0)
        self.assertFalse((self.sim / "runuser.log").exists())

    def test_rootina_oletustestikayttaja_on_claudejono(self):
        # Root-haara simuloidaan: uid 0, ei PAIVITA_TESTIKAYTTAJAa, claudejonoa ei ole -> pysahtyy ennen muutoksia.
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        (self.sim / "uid").write_text("0\n"); (self.sim / "ei_kayttajaa").write_text("claudejono")
        r = self.aja()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("testikayttajaa claudejono ei ole", r.stdout); self.assertEnnallaan()

    def test_testikayttajaa_ei_ole_estaa_ennen_muutoksia(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja(PAIVITA_TESTIKAYTTAJA="ei-ole-tata-kayttajaa-x")
        self.assertEqual(r.returncode, 2, r.stdout); self.assertIn("testikayttajaa", r.stdout); self.assertEnnallaan()

    def test_testikayttaja_ei_saa_olla_root(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja(PAIVITA_TESTIKAYTTAJA="root")
        self.assertEqual(r.returncode, 2, r.stdout); self.assertIn("ei saa olla root", r.stdout); self.assertEnnallaan()

    # ---- paluu_vanhaan: tila kohde kohteelta (korjaus 1) -----------------------------
    def rikkinainen_paivitys(self):
        """Uusi koodi menee testeista lapi mutta savutesti kaatuu: automaattinen paluu kaynnistyy."""
        return self.commit({"agentti/pr_kutsu.py": "def (:\n"}, "rikki")

    def test_paluu_ensimmaisen_kohteen_mv_epaonnistuu_toinen_palautuu(self):
        self.rikkinainen_paivitys()
        self.mv_vika("*agentti-pohja.prev-* */agentti-pohja")
        r = self.aja()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("VIRHE: palautus epaonnistui: agentti-pohja", r.stdout)
        self.assertIn("palautettu: yojono-ajuri <- yojono-ajuri.prev-", r.stdout)
        self.assertNotIn("palautettu: agentti-pohja <-", r.stdout)   # vanha vika: tila ei saa vuotaa kohteelta toiselle
        loppu = self.loppurivi(r)
        self.assertTrue(loppu.startswith(EPA), loppu)
        self.assertIn("PALAUTUS EPAONNISTUI (palautettu: yojono-ajuri; EI palautettu: agentti-pohja (kohde puuttuu", loppu)
        self.assertEqual(self.yojono_commit(), self.v1); self.assertTrue(self.yojono_eheys())
        self.assertFalse(self.pohja.exists())
        self.assertEqual(len(list(self.opt.glob("agentti-pohja.prev-*"))), 1)
        self.assertEqual(len(list(self.opt.glob("agentti-pohja.viallinen-*"))), 1)
        self.assertAjastimetPalautettu()

    def test_paluu_toisen_kohteen_mv_epaonnistuu_ensimmainen_on_palautettu(self):
        self.rikkinainen_paivitys()
        self.mv_vika("*yojono-ajuri.prev-* */yojono-ajuri")
        r = self.aja()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("palautettu: agentti-pohja <- agentti-pohja.prev-", r.stdout)
        self.assertNotIn("palautettu: yojono-ajuri <-", r.stdout)
        self.assertIn("palautettu: agentti-pohja; EI palautettu: yojono-ajuri", self.loppurivi(r))
        self.assertEqual(self.pohja_commit(), self.v1)
        self.assertFalse(self.yojono.exists())

    def test_paluu_kaikki_mv_epaonnistuvat_kertoo_ettei_mitaan_palautettu(self):
        self.rikkinainen_paivitys()
        self.mv_vika("*.prev-* *")
        r = self.aja()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("palautettu: ei mitaan; EI palautettu: agentti-pohja", self.loppurivi(r))
        self.assertIn("yojono-ajuri", self.loppurivi(r))

    def test_paluu_uuden_asetus_epaonnistuu_vanha_palautuu_siirretysta_tilasta(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n"}, "v2")
        self.mv_vika("*agentti-pohja.uusi */agentti-pohja")
        r = self.aja()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("uuden asetus epaonnistui", self.loppurivi(r))
        self.assertIn("palautettu: agentti-pohja <- agentti-pohja.prev-", r.stdout)
        self.assertEnnallaan()

    # ---- peruuta: osittainen palautus (korjaus 2) --------------------------------------
    def paivitetty(self):
        self.commit({"claudejono/ajuri.py": "VERSIO = 2\n", "yojono/ajuri.py": "VERSIO = 2\n"}, "v2")
        r = self.aja()
        self.assertEqual(r.returncode, 0, r.stdout)
        return self.pohja_commit()

    def test_peruuta_osittainen_palautus_oma_koodi_ja_tarkka_tila(self):
        v2 = self.paivitetty()
        self.mv_vika("*yojono-ajuri.prev-* */yojono-ajuri")
        r = self.aja("--peruuta")
        self.assertEqual(r.returncode, 3, r.stdout)
        loppu = self.loppurivi(r)
        self.assertTrue(loppu.startswith(EPA + ": osittainen palautus"), loppu)
        self.assertIn("palautettu: agentti-pohja; EI palautettu: yojono-ajuri", loppu)
        self.assertNotIn("esitarkistus", r.stdout)
        self.assertEqual(self.pohja_commit(), self.v1)                 # palautettu
        self.assertEqual(self.yojono_commit(), v2)                     # nykyinen koodi takaisin paikallaan
        self.assertEqual(len(list(self.opt.glob("yojono-ajuri.prev-*"))), 1)
        loki = self.ajastinloki()   # paivitys + peruutus: jokainen pysaytys on kaynnistetty takaisin
        self.assertEqual(len([x for x in loki if x.startswith("stop ")]), len([x for x in loki if x.startswith("start ")]))

    def test_peruuta_ensimmainen_epaonnistuu_mitaan_ei_palaudu_eika_toista_yriteta(self):
        v2 = self.paivitetty()
        self.mv_vika("*agentti-pohja.prev-* */agentti-pohja")
        r = self.aja("--peruuta")
        self.assertEqual(r.returncode, 1, r.stdout)
        loppu = self.loppurivi(r)
        self.assertIn("mitaan ei palautettu", loppu); self.assertIn("yojono-ajuri (ei yritetty, ennallaan)", loppu)
        self.assertEqual(self.pohja_commit(), v2); self.assertEqual(self.yojono_commit(), v2)

    def test_peruuta_kohde_puuttuu_ilmoitetaan_selvasti(self):
        self.paivitetty()
        self.mv_vika("*agentti-pohja.prev-* */agentti-pohja", "*agentti-pohja.peruttu-* */agentti-pohja")
        r = self.aja("--peruuta")
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("KOHDE PUUTTUU", self.loppurivi(r)); self.assertIn("agentti-pohja.peruttu-", self.loppurivi(r))
        self.assertFalse(self.pohja.exists())


if __name__ == "__main__":
    unittest.main()
