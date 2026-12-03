"""PR-kutsu: pushaa agentin `yo/`-haaran botti-tilin forkkiin ja avaa siita PR alkuperaiseen julkiseen repoon.

Miksi fork: botilla ei ole mitaan oikeuksia Tonyn repoihin. Se kirjoittaa vain omiin forkkeihinsa, ja PR tulee forkista,
joten automerge (vain saman repon haarat) ei koske siihen: Tony yhdistaa aina itse.

Turva ("koodi on laki"):
- repo mika tahansa Tonyn oma repo paitsi KIELLETYT_REPOT (Tonyn paatos 4.11.2026: kaikki omat repot; REPOT on mittareiden
  seurantalista), haara vain `yo/<nimi>`
- tunnus luetaan tiedostosta (oletus /etc/yojono/github-bot.token), ei koskaan argumenttina, URL:ssa tai tulosteessa;
  git saa sen vain tilapaiselta askpass-skriptilta (0700), joten tunnus ei nay prosessilistassa
- ei force-pushia (refspec ilman `+`), ei paikallisia koukkuja (core.hooksPath=/dev/null)
- agentti ei muuta omia suojakaiteitaan (AGENTILTA_KIELLETYT: automerge, PR-tyokalu, oikeudet, salaisuudet); muut polut,
  myos isanta/, tools/ ja .github/, saa ehdottaa PR:lla (Tonyn paatos 4.11.2026). Rajatut (suojattu()) yhdistaa Tony,
  muut automerge riippumattoman tarkastajan hyvaksynnalla (tools/automerge.py)
- enintaan RAJA_PAIVASSA PR-yritysta paivassa; vain stdlib
- forkin synkkaus (synkkaa_fork): vain kyseisen repon pohjahaara (main; ai-pr-reviewer-action: master), vain fast-forward, ei force-pushia
  (refspec ilman `+`), ei muita haaroja; jos fork-main eroaa ylavirrasta, ei tehda mitaan (fork_ei_ff); sama tunnus kuin PR:ssa, ei uusia oikeuksia

Kaytto:
    python3 -m agentti.pr_kutsu tarkista REPO HAKEMISTO HAARA          # vain paikalliset tarkistukset, ei verkkoa
    python3 -m agentti.pr_kutsu pr REPO HAKEMISTO HAARA OTSIKKO KUVAUSTIEDOSTO
Ymparisto: YOJONO_BOT_KAYTTAJA (oletus agenttifirma-bot), YOJONO_BOT_TUNNUS, YOJONO_PR_TILA. Gitean osoite- ja tunnuspolku ovat kiinteat.

Gitea (A1175, A1191): REPO `tyokalukirjasto` kulkee aina Gitean kautta (GITEA_REPOT), ei koskaan GitHubiin. Botti on repon
yhteistyokumppani (ei forkkia): push suoraan samaan repoon vain haaraan `yo/<nimi>` (ei mainia, ei force), PR kutsulla
POST /api/v1/repos/{omistaja}/{repo}/pulls. Ennen pushia haetaan Gitean main (sovita_gitea_mainiin); jos haaralla ei ole
sen kanssa yhteista historiaa, haaran tiedostot kopioidaan yhdeksi commitiksi mainin paalle. Omistaja ja repo ovat kovakoodattuja (GITEA_OMISTAJA, GITEA_REPOT). Osoite luetaan
tiedostosta (oletus /etc/claudejono-pr/gitea-osoite; vain https:// + tailnet-nimi kelpaa, ei IP:ta, ei julkista nimea).
Tunnus luetaan tiedostosta (oletus /etc/claudejono-pr/gitea.token, prbotti 0400), ei koskaan argumenttina, URL:ssa tai tulosteessa.
Sama paivaraja kuin GitHub-PR:issa. Mainin suojaus Giteassa (yhdistaa vain Tony) on varsinainen raja.
"""
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from . import github_app

OMISTAJA = "tonyweckstrom1987"
OLETUS_BOTTI = "agenttifirma-bot"
# tyokalukirjasto: vain Gitea (S6, A1191), ei koskaan GitHubiin; ks. Gitea-osio alempana.
KIELLETYT_REPOT = ("tonyweckstrom1987.github.io", "agenttifirma-docs", "tyokalukirjasto")   # julkaisu Tonyn nimissa / Tonyn paatokset
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
REPOT = ("agentti-pohja", "mcp-model-router", "ai-pr-reviewer-action", "llm-stopcheck", "ideapankki", "evalkit", "kauppatiimi", "mcp-doctor", "llm-cassette")
HAARA_RE = re.compile(r"^yo/[a-z0-9][a-z0-9._-]{0,59}$")
BOTTI_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
TUNNUS_RE = re.compile(r"^(github_pat_|ghp_|ghs_)[A-Za-z0-9_]{20,}$")      # ghs_ = GitHub Appin asennustunnus (1 h)
OLETUS_TUNNUS = "/etc/yojono/github-bot.token"
OLETUS_TILA = "/var/lib/yojono/pr-tila.json"
RAJA_PAIVASSA = 100
MAX_TIEDOSTOJA = 40
OTSIKKO_MAX = 120
KUVAUS_MAX = 4000
# Tonyn yhdistettavat polut (sama luokka kuin tools/automerge.py:n RAJATUT; aamupaketti ja autonomia luokittelevat taman mukaan).
SUOJATUT_ALKUOSAT = (".github/", "yojono/")
SUOJATUT_NIMET = ("rajat.py", "config.py", "pr_kutsu.py", "github_app.py", "claudejono-pr", "asenna-kayttaja.sh", "automerge.py",
                  "varaus.py")
SUOJATUT_RE = re.compile(r"(^|/)sudoers|nftables|iptables|ufw|palomuuri|firewall")
# Naita agentti ei saa edes ehdottaa: omat suojakaiteet (agentit eivat muuta omia rajojaan; Claude kirjoittaa, Tony yhdistaa).
AGENTILTA_KIELLETYT_RE = re.compile(
    r"^(tools/automerge\.py|\.github/workflows/automerge\.ya?ml|agentti/(pr_kutsu|github_app)\.py|claudejono/claudejono-pr)$|(^|/)sudoers")
# Repokohtaiset lisasuojaukset (yleisten suojattujen lisaksi). kauppatiimi (Tonyn paatos 31.10.2026, "vapaat kadet paperilla"):
# agentti saa muuttaa strategiaa, analyysia, testeja ja paperiasetuksia, mutta oikean rahan lukot pysyvat Tonyn kasissa:
# riskivahti, salkku, kirjanpito, asetusten valitsin (fail closed), palvelu-/ajastintiedostot, data/ ja tietokannat.
REPON_SUOJATUT = {"kauppatiimi": re.compile(
    r"(^|/)(riskivahti\.py|salkku\.py|kirjanpito\.py|asetukset\.py|rajat\.py|config\.py)$|\.(service|timer|db|sqlite3?)$|^data/"),
    # tyokalukirjasto (Gitea): botti pushaa samaan repoon (ei forkkia), joten tyonkulkutiedosto kaynnistyisi pushista. Ei tyonkulkuja.
    "tyokalukirjasto": re.compile(r"(^|/)\.(gitea|github|forgejo)(/|$)")}
SALAINEN_RE = re.compile(r"(\.env|token|secret|api_?key|\.pem|id_ed25519|id_rsa)", re.IGNORECASE)
# Koodiportti (virheiden ehkaisy, tehtava 2026-11-03-04): PR:n kuvauksessa pitaa olla rivi "Todennettu kaytossa: miten".
# Tyhja arvo, viiva tai pelkka paikkamerkki ei kelpaa. Tarkistus koskee vain sita osaa, joka oikeasti paatyy PR:n runkoon.
TODENNETTU_RE = re.compile(r"^[ \t>*_-]*Todennettu k(?:\u00e4|a)yt(?:\u00f6|o)ss(?:\u00e4|a)[ \t]*:(?:\*\*|__)?[ \t]*(.*)$",
                           re.IGNORECASE | re.MULTILINE)
TODENNETTU_TYHJA_RE = re.compile(r"^[\s\-\u2013\u2014.:*_]*(?:tbd|todo|n/?a|ei mit(?:\u00e4|a)(?:\u00e4|a)n|ei ole)?[\s\-\u2013\u2014.:*_]*$", re.IGNORECASE)
ALAKUULO = ("\n\n---\nAgentin tekema ehdotus. Riippumaton tarkastaja katselmoi; automerge yhdistaa rajattujen ulkopuoliset, "
            "rajatut (oikeudet, kulukatot, salaisuudet, raha, tyonkulut) yhdistaa Tony.")


class PrVirhe(Exception):
    """Odotettu virhe: viesti on turvallinen tulostaa (ei sisalla tunnusta)."""


class ForkVirhe(PrVirhe):
    """Forkin synkkaus ei onnistunut tai sita ei voi tehda. `koodi` on vakaa (tapahtumaloki ja viikkoraportti), `viesti` selitys ilman koodia;
    str(virhe) on `koodi: viesti`, joten koodi nakyy myos kehitys.sh:n kautta kulkevassa viestissa.
    Koodit: fork_jaljessa (fork jaa jaljelle push-yrityksen jalkeen), fork_ei_ff (fork-main eroaa ylavirrasta: ei tehda mitaan),
    fork_push_epaonnistui (push hylatty tai ei onnistunut), fork_workflow_oikeus (push hylatty, koska botin tunnuksella ei ole
    workflow-oikeutta ja ylavirran commitit muuttavat .github/workflows-tiedostoja), fork_tarkistus_epaonnistui (tilaa ei saatu luettua)."""

    def __init__(self, koodi, viesti):
        super().__init__("%s: %s" % (koodi, viesti))
        self.koodi, self.viesti = koodi, viesti


def _normalisoi(polku):
    p = posixpath.normpath(polku.strip()).lower()
    while p.startswith("./"):
        p = p[2:]
    return p


def suojattu(polku):
    """Onko polku rajattu: Tony yhdistaa (oikeudet, kulukatot, palomuuri, salaisuudet, tyonkulut, automerge)."""
    p = _normalisoi(polku)
    nimi = p.rsplit("/", 1)[-1]
    osat = p.split("/")
    alut = tuple(a.rstrip("/") for a in SUOJATUT_ALKUOSAT)
    if osat[0] == "yojono" and re.match(r"^test_[a-z0-9_]+\.py$", nimi) and len(osat) == 2:
        return False                                       # yojonon testit eivat ole kulukattoja (sama kuin automerge)
    return (p.startswith("/") or ".." in osat or osat[0] in alut or ".github" in osat
            or nimi in SUOJATUT_NIMET or bool(SUOJATUT_RE.search(p)) or bool(SALAINEN_RE.search(nimi)))


def agentilta_kielletty(polku):
    """Polku, jota agentti ei saa muuttaa PR:ssa lainkaan (omat suojakaiteet, salaisuudet, polkukikat)."""
    p = _normalisoi(polku)
    osat = p.split("/")
    return (p.startswith("/") or ".." in osat or bool(AGENTILTA_KIELLETYT_RE.search(p))
            or bool(SALAINEN_RE.search(p.rsplit("/", 1)[-1])))


def sallittu_repo(repo):
    """Kaikki Tonyn omat repot paitsi KIELLETYT_REPOT (fork botin tilille pitaa olla olemassa)."""
    return isinstance(repo, str) and bool(REPO_RE.match(repo)) and repo not in KIELLETYT_REPOT and ".." not in repo


def sallittu_polku(repo, polku):
    """Saako polkua muuttaa repon lisasuojausten puolesta (repot ilman lisasuojausta: aina True)."""
    saanto = REPON_SUOJATUT.get(repo)
    if saanto is None:
        return True
    p = posixpath.normpath(polku.strip()).lower()
    while p.startswith("./"):
        p = p[2:]
    if p.startswith("/") or ".." in p.split("/"):
        return False
    return not saanto.search(p)


def lue_tunnus(polku):
    """Lukee tunnuksen tiedostosta ja tarkistaa muodon. Virheilmoitus ei sisalla tunnusta."""
    try:
        with open(polku, encoding="ascii") as f:
            tunnus = f.read().strip()
    except (OSError, UnicodeDecodeError):
        raise PrVirhe("tunnustiedostoa ei voi lukea: " + polku)
    if not TUNNUS_RE.match(tunnus):
        raise PrVirhe("tunnustiedoston muoto ei kelpaa")
    return tunnus


def tunnus_tiedosto(env, repo, rooli, tmp):
    """Polku tiedostoon, jossa on kaytettava tunnus. rooli: 'fork' (push, forkin synkkaus) tai 'pr' (PR:n avaus).

    Jos YOJONO_APP_ASETUKSET on asetettu, haetaan lyhytikainen GitHub App -asennustunnus (vain tama repo, vain rooliin tarvittava oikeus)
    ja kirjoitetaan se tmp-hakemistoon (600). Jos haku epaonnistuu, kaytetaan vanhaa PAT-tiedostoa varalla (virheesta tulostetaan vain tyyppi/tila).
    Ilman asetusta kaytetaan PAT:ia kuten ennen."""
    asetukset = env.get("YOJONO_APP_ASETUKSET")
    if asetukset:
        try:
            tila = os.path.dirname(env.get("YOJONO_PR_TILA", OLETUS_TILA))
            tunnus = github_app.hae_tunnus(asetukset, rooli, repo, tila)
            polku = os.path.join(tmp, "app-" + rooli + ".tok")
            with open(os.open(polku, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="ascii") as f:
                f.write(tunnus)
            return polku
        except (github_app.AppVirhe, OSError, UnicodeEncodeError) as e:
            print("pr_kutsu: App-tunnus ei saatavilla (%s), kaytetaan PAT-varaa" % (e if isinstance(e, github_app.AppVirhe) else type(e).__name__),
                  file=sys.stderr)
    return env.get("YOJONO_BOT_TUNNUS", OLETUS_TUNNUS)


def botti_kayttaja(env=None):
    nimi = (os.environ if env is None else env).get("YOJONO_BOT_KAYTTAJA", OLETUS_BOTTI)
    if not BOTTI_RE.match(nimi):
        raise PrVirhe("YOJONO_BOT_KAYTTAJA ei kelpaa")
    return nimi


def _git(hakemisto, *args, suorita=subprocess.run):
    r = suorita(["git", "-C", hakemisto, *args], capture_output=True, text=True, timeout=60, check=False)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


# Repot, joiden oletushaara ei ole main (kovakoodattu: ei API-hakua, ei arvausta). Havainto 24.10.: ai-pr-reviewer-action kayttaa
# haaraa master, ja kovakoodattu main kaatoi sen kaikki PR:t.
OLETUSHAARAT = {"ai-pr-reviewer-action": "master"}


def pohja_haara(repo):
    return OLETUSHAARAT.get(repo, "main")


def tarkista(repo, hakemisto, haara, pohja=None, suorita=subprocess.run):
    """Paikalliset tarkistukset ilman verkkoa. Palauttaa muutetut tiedostot tai nostaa PrVirhen."""
    if not sallittu_repo(repo):
        raise PrVirhe("repo ei ole sallittu: " + str(repo))
    return _tarkista_paikallinen(repo, hakemisto, haara, pohja or pohja_haara(repo), suorita)


def _tarkista_paikallinen(repo, hakemisto, haara, pohja, suorita):
    """Haaran muoto, erotus pohjaan, tiedostomaara ja polkurajat (yhteinen GitHubille ja Gitealle)."""
    if not isinstance(haara, str) or not HAARA_RE.match(haara):
        raise PrVirhe("haaran pitaa olla muotoa yo/<nimi> (pienet kirjaimet, numerot, . _ -)")
    if not os.path.isdir(os.path.join(hakemisto, ".git")):
        raise PrVirhe("hakemisto ei ole git-repo")
    if _git(hakemisto, "rev-parse", "--verify", "refs/heads/" + haara, suorita=suorita)[0] != 0:
        raise PrVirhe("haaraa ei ole paikallisesti: " + haara)
    koodi, ulos, _ = _git(hakemisto, "diff", "--name-only", "--no-renames", f"{pohja}...{haara}", suorita=suorita)
    if koodi != 0:
        raise PrVirhe("erotuksen laskenta epaonnistui (onko pohjahaara %s olemassa?)" % pohja)
    tiedostot = [r for r in ulos.splitlines() if r.strip()]
    if not tiedostot:
        raise PrVirhe("haarassa ei ole muutoksia pohjaan nahden")
    if len(tiedostot) > MAX_TIEDOSTOJA:
        raise PrVirhe("liikaa tiedostoja (%d > %d)" % (len(tiedostot), MAX_TIEDOSTOJA))
    huonot = [t for t in tiedostot if agentilta_kielletty(t)]
    if huonot:
        raise PrVirhe("agentin omia suojakaiteita tai salaisuuksia muutettu, kirjaa tarve Tonylle: " + ", ".join(huonot[:5]))
    rajatut = [t for t in tiedostot if not sallittu_polku(repo, t)]
    if rajatut:
        raise PrVirhe("repon %s suojattuja polkuja muutettu (repon lisasuojaus: kauppatiimissa oikean rahan lukot, tyokalukirjastossa tyonkulut), tee kasin: %s" % (repo, ", ".join(rajatut[:5])))
    return tiedostot


def paikkoja_jaljella(tilapolku=None, pvm=None):
    """Montako PR-yritysta on viela jaljella tanaan (vain luku). Ajuri tarkistaa taman ennen kalliin mallikutsun alkua."""
    pvm = pvm or date.today().isoformat()
    try:
        with open(tilapolku or os.environ.get("YOJONO_PR_TILA", OLETUS_TILA), encoding="utf-8") as f:
            tila = json.load(f)
    except (OSError, ValueError):
        return RAJA_PAIVASSA
    n = tila.get("n", 0) if tila.get("pvm") == pvm and isinstance(tila.get("n"), int) else 0
    return max(RAJA_PAIVASSA - n, 0)


def varaa_paikka(tilapolku, pvm=None):
    """Kirjaa PR-yrityksen paivalaskuriin. Palauttaa False, jos paivaraja on taynna."""
    pvm = pvm or date.today().isoformat()
    try:
        with open(tilapolku, encoding="utf-8") as f:
            tila = json.load(f)
    except (OSError, ValueError):
        tila = {}
    n = tila.get("n", 0) if tila.get("pvm") == pvm and isinstance(tila.get("n"), int) else 0
    if n >= RAJA_PAIVASSA:
        return False
    tmp = tilapolku + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"pvm": pvm, "n": n + 1}, f)
    os.replace(tmp, tilapolku)
    return True


def _git_ymparisto(tmp, botti, tunnuspolku):
    """Gitin ymparisto pushia varten: tunnus kulkee vain tilapaisen askpass-skriptin (0700, hakemistossa tmp) kautta, GH_/GITHUB_-muuttujat poistetaan."""
    skripti = os.path.join(tmp, "askpass.sh")
    with open(os.open(skripti, os.O_CREAT | os.O_WRONLY, 0o700), "w", encoding="ascii") as f:
        f.write("#!/bin/sh\ncase \"$1\" in\n  Username*) echo %s ;;\n  *) cat %s ;;\nesac\n"
                % (shlex.quote(botti), shlex.quote(tunnuspolku)))
    ymp = {k: v for k, v in os.environ.items() if not k.startswith(("GH_", "GITHUB_", "GIT_ASKPASS"))}
    ymp.update({"GIT_ASKPASS": skripti, "GIT_TERMINAL_PROMPT": "0"})
    return ymp


def pushaa(hakemisto, repo, haara, botti, tunnuspolku, suorita=subprocess.run, sync=True):
    """Pushaa haaran botin forkkiin (ei force). Tunnus kulkee vain tilapaisen askpass-skriptin kautta."""
    with tempfile.TemporaryDirectory() as tmp:
        ymp = _git_ymparisto(tmp, botti, tunnuspolku)
        kohde = f"https://github.com/{botti}/{repo}.git"
        refspec = f"refs/heads/{haara}:refs/heads/{haara}"
        r = suorita(["git", "-C", hakemisto, "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null",
                     "push", kohde, refspec], capture_output=True, text=True, timeout=180, check=False, env=ymp)
    if r.returncode != 0:
        loppu = ((r.stderr or "") + (r.stdout or "")).strip()[-300:]
        if "workflow" in loppu and "scope" in loppu:
            raise PrVirhe("fork on jaljessa ylavirrasta (ylavirran tyonkulkutiedostot muuttuneet; tokenilla ei ole eika pida olla "
                          "workflow-oikeutta). Synkkaa fork kasin botin tililla: github.com/%s/%s -> Sync fork -> Update branch. "
                          "API-synkronointi: %s. Push: %s" % (botti, repo, "ok" if sync is True else sync, loppu))
        raise PrVirhe("push epaonnistui (onko fork olemassa ja token voimassa?): " + loppu)


def paivita_fork(repo, botti, tunnus, avaa=urllib.request.urlopen):
    """Paivittaa botin forkin main-haaran alkuperaisen perusteella (GitHubin merge-upstream, vain fast-forward).

    Ilman tata uusi haara vie forkkiin myos ylavirran tyonkulkutiedostomuutokset, ja GitHub hylkaa pushin,
    koska tunnuksella ei ole `workflow`-oikeutta (eika sen kuulu olla). Virheet eivat kaada ketjua: jos paivitys
    ei onnistu, itse push nostaa selkean virheen.
    """
    pyynto = urllib.request.Request(
        f"https://api.github.com/repos/{botti}/{repo}/merge-upstream", data=json.dumps({"branch": pohja_haara(repo)}).encode(),
        method="POST", headers={"Authorization": "Bearer " + tunnus, "Accept": "application/vnd.github+json",
                                "Content-Type": "application/json", "User-Agent": "yojono-pr-kutsu"})
    try:
        with avaa(pyynto, timeout=30) as vastaus:
            vastaus.read()
        return True
    except urllib.error.HTTPError as e:
        return "HTTP %s" % e.code
    except (urllib.error.URLError, ValueError, OSError) as e:
        return type(e).__name__


SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SYNKKA_REFS = ("refs/synkka/ylavirta", "refs/synkka/fork")      # vain valiaikaisen bare-repon sisalla


def _github_url(omistaja, repo):
    return "https://github.com/%s/%s.git" % (omistaja, repo)


def _luku_ymparisto():
    """Julkisten repojen luku (ls-remote, fetch): ei tunnuksia, ei kyselyja."""
    ymp = {k: v for k, v in os.environ.items() if not k.startswith(("GH_", "GITHUB_", "GIT_ASKPASS"))}
    ymp["GIT_TERMINAL_PROMPT"] = "0"
    return ymp


def _git_ajo(suorita, argv, koodi, aika, ymp):
    try:
        return suorita(argv, capture_output=True, text=True, timeout=aika, check=False, env=ymp)
    except subprocess.TimeoutExpired:
        raise ForkVirhe(koodi, "git aikakatkaisu (%d s)" % aika) from None
    except OSError as e:
        raise ForkVirhe(koodi, "git ei kaynnisty: " + type(e).__name__) from None


def _paa_sha(suorita, osoite, haara, ymp):
    """Haaran karki ls-remote:lla (julkinen luku) tai None, jos sita ei saada luettua."""
    r = _git_ajo(suorita, ["git", "-c", "credential.helper=", "ls-remote", "--heads", osoite, "refs/heads/" + haara], "fork_tarkistus_epaonnistui", 60, ymp)
    rivit = [x.split() for x in (r.stdout or "").splitlines() if x.strip()]
    if r.returncode != 0 or len(rivit) != 1 or len(rivit[0]) != 2 or rivit[0][1] != "refs/heads/" + haara or not SHA_RE.match(rivit[0][0]):
        return None
    return rivit[0][0]


def _on_esivanhempi(suorita, bare, a, b, ymp):
    """0 = a on b:n esivanhempi, 1 = ei ole; muu = virhe (ForkVirhe)."""
    r = _git_ajo(suorita, ["git", "-C", bare, "merge-base", "--is-ancestor", a, b], "fork_tarkistus_epaonnistui", 60, ymp)
    if r.returncode not in (0, 1):
        raise ForkVirhe("fork_tarkistus_epaonnistui", "historian vertailu epaonnistui")
    return r.returncode


def synkkaa_fork(repo, botti, tunnuspolku, suorita=subprocess.run, url=_github_url):
    """Kelaa botin forkin pohjahaaran (main; ai-pr-reviewer-action: master) ylavirran tasalle, VAIN fast-forwardina.

    Vaiheet: ls-remote (ylavirta ja fork) -> samat = valmis; muuten fetch molemmat valiaikaiseen bare-repoon -> fork on ylavirran esivanhempi = push
    (refspec ilman `+`, ei force-pushia, vain tama yksi haara, botin tunnuksella) -> tarkistus ls-remote:lla. Jos fork-main eroaa ylavirrasta
    (ei fast-forward), ei tehda mitaan (fork_ei_ff). Palauttaa "ajan_tasalla", "kelattu" tai "edella" (fork on vain edella: ei tarvitse tehda mitaan);
    muuten ForkVirhe(koodi). Tunnus luetaan vain pushia varten, eika se nay prosessilistassa, URL:ssa tai viestissa."""
    if not sallittu_repo(repo):
        raise ForkVirhe("fork_tarkistus_epaonnistui", "repo ei ole sallittu: " + str(repo))
    haara = pohja_haara(repo)
    ylavirta, fork = url(OMISTAJA, repo), url(botti, repo)
    luku = _luku_ymparisto()
    u, f = _paa_sha(suorita, ylavirta, haara, luku), _paa_sha(suorita, fork, haara, luku)
    if u is None or f is None:
        raise ForkVirhe("fork_tarkistus_epaonnistui", "%s ei ole luettavissa" % ("ylavirran " + haara if u is None else "forkin " + haara))
    if u == f:
        return "ajan_tasalla"
    with tempfile.TemporaryDirectory() as tmp:
        bare = os.path.join(tmp, "synkka.git")
        if _git_ajo(suorita, ["git", "init", "-q", "--bare", bare], "fork_tarkistus_epaonnistui", 60, luku).returncode != 0:
            raise ForkVirhe("fork_tarkistus_epaonnistui", "valiaikaisen repon luonti epaonnistui")
        for osoite, ref in ((ylavirta, SYNKKA_REFS[0]), (fork, SYNKKA_REFS[1])):
            r = _git_ajo(suorita, ["git", "-C", bare, "-c", "credential.helper=", "fetch", "-q", "--no-tags", osoite, "refs/heads/%s:%s" % (haara, ref)],
                         "fork_tarkistus_epaonnistui", 180, luku)
            if r.returncode != 0:
                raise ForkVirhe("fork_tarkistus_epaonnistui", "fetch epaonnistui: " + ((r.stderr or "") + (r.stdout or "")).strip()[-200:])
        if _on_esivanhempi(suorita, bare, SYNKKA_REFS[1], SYNKKA_REFS[0], luku) != 0:      # fork ei ole ylavirran esivanhempi
            if _on_esivanhempi(suorita, bare, SYNKKA_REFS[0], SYNKKA_REFS[1], luku) == 0:
                return "edella"
            raise ForkVirhe("fork_ei_ff", "fork-%s on erkaantunut ylavirrasta (ei fast-forward): mitaan ei tehty, synkkaa kasin" % haara)
        try:
            lue_tunnus(tunnuspolku)                                                        # muoto tarkistetaan ennen pushia; itse tunnus ei jaa muistiin
        except PrVirhe as e:
            raise ForkVirhe("fork_push_epaonnistui", "tunnus: " + str(e)) from None
        ymp = _git_ymparisto(tmp, botti, tunnuspolku)
        r = _git_ajo(suorita, ["git", "-C", bare, "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null", "push", fork, "%s:refs/heads/%s" % (SYNKKA_REFS[0], haara)],
                     "fork_push_epaonnistui", 180, ymp)
    if r.returncode != 0:
        koko = ((r.stderr or "") + (r.stdout or "")).strip()          # luokittelu koko tulosteesta (hint-rivit voivat tyontaa [rejected]-rivin pois lopusta)
        loppu = koko[-300:]
        if "workflow" in koko and "scope" in koko:
            raise ForkVirhe("fork_workflow_oikeus", "ylavirran commitit muuttavat .github/workflows-tiedostoja, eika botin tunnuksella ole workflow-oikeutta "
                            "(tunnukselle ei anneta sita itse): synkkaa fork kasin. Push: " + loppu)
        if "non-fast-forward" in koko or "fetch first" in koko or "contains work that you do not" in koko:
            raise ForkVirhe("fork_ei_ff", "fork-%s muuttui synkkauksen aikana (push ei ollut fast-forward): mitaan ei tehty. Push: %s" % (haara, loppu))
        raise ForkVirhe("fork_push_epaonnistui", "push forkin %s-haaraan epaonnistui: %s" % (haara, loppu))
    if _paa_sha(suorita, fork, haara, luku) != u:
        raise ForkVirhe("fork_jaljessa", "push onnistui, mutta fork-%s ei vastaa ylavirtaa" % haara)
    return "kelattu"


def fork_valmis(repo, env=None, suorita=subprocess.run, url=_github_url):
    """Esitarkistus ennen mallikutsua: synkkaa botin fork ylavirran tasalle (vain fast-forward). Palauttaa (ok, koodi, selitys); ok=False -> tehtava ohitetaan
    ilman kulua ja yritysta, ja koodi (fork_*) kirjataan tapahtumalokiin ja raporttiin. Ei lukukelpoista tilaa tai tunnusta = fail closed (mallikutsu menisi hukkaan)."""
    env = os.environ if env is None else env
    try:
        botti = botti_kayttaja(env)
        with tempfile.TemporaryDirectory() as tmp:
            tulos = synkkaa_fork(repo, botti, tunnus_tiedosto(env, repo, "fork", tmp), suorita=suorita, url=url)
    except ForkVirhe as e:
        return False, e.koodi, e.viesti
    except PrVirhe as e:
        return False, "fork_tarkistus_epaonnistui", str(e)
    return True, "", tulos


def olemassa_oleva_pr(repo, haara, botti, tunnus, avaa=urllib.request.urlopen):
    """Avoimen PR:n osoite haaralle botti:haara, tai None (myos virheissa)."""
    kysely = urllib.parse.urlencode({"head": f"{botti}:{haara}", "state": "open"})
    pyynto = urllib.request.Request(
        f"https://api.github.com/repos/{OMISTAJA}/{repo}/pulls?{kysely}",
        headers={"Authorization": "Bearer " + tunnus, "Accept": "application/vnd.github+json", "User-Agent": "yojono-pr-kutsu"})
    try:
        with avaa(pyynto, timeout=30) as vastaus:
            lista = json.loads(vastaus.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, OSError):
        return None
    if isinstance(lista, list) and lista and isinstance(lista[0], dict):
        osoite = lista[0].get("html_url")
        if isinstance(osoite, str) and osoite.startswith("https://github.com/"):
            return osoite
    return None


def tarkista_todennus(kuvaus):
    """Nostaa PrVirhe, jos kuvauksesta puuttuu rivi 'Todennettu kaytossa: <miten>' tai arvo on tyhja tai '-'."""
    runko = str(kuvaus)[:KUVAUS_MAX]
    arvot = [m.group(1) for m in TODENNETTU_RE.finditer(runko)]
    if not arvot:
        raise PrVirhe("kuvauksesta puuttuu rivi 'Todennettu kaytossa: miten' (koodiportti)")
    if not any(not TODENNETTU_TYHJA_RE.match(a) for a in arvot):
        raise PrVirhe("rivin 'Todennettu kaytossa:' arvo on tyhja tai '-' (koodiportti)")


# K7/11: kutsuja (tai agentti) kirjoittaa usein etuliitteen itse, jolloin otsikoksi tuli "[yojono] [yojono] ...".
ETULIITE = "[yojono] "
ETULIITE_RE = re.compile(r"^(?:\s*\[yojono\]\s*)+", re.IGNORECASE)


def pr_otsikko(otsikko):
    """Siistitty otsikko, jossa etuliite "[yojono] " on tasan kerran (aiemmat etuliitteet poistetaan alusta)."""
    puhdas = "".join(c for c in str(otsikko) if c >= " " and c != "\x7f").strip()
    return ETULIITE + ETULIITE_RE.sub("", puhdas).strip()[:OTSIKKO_MAX]


def kuvaus_varoitus(kuvaus):
    """K7/18: varoitusteksti, jos kuvaus on yli KUVAUS_MAX merkkia (loppu katkeaa PR:sta ja todennusportista). Muuten ""."""
    pituus = len(str(kuvaus))
    if pituus <= KUVAUS_MAX:
        return ""
    return ("varoitus: kuvaus on %d merkkia, PR:iin menee vain %d ensimmaista; loppu (%d merkkia) katkeaa "
            "eika sen Todennettu-rivia lasketa" % (pituus, KUVAUS_MAX, pituus - KUVAUS_MAX))


PR_NUMERO_RE = re.compile(r"^https://github\.com/[^/]+/[^/]+/pull/([0-9]+)$")


def paivita_pr_kuvaus(repo, osoite, otsikko, runko, tunnus, avaa=urllib.request.urlopen):
    """Paivittaa olemassa olevan PR:n otsikon ja kuvauksen (PATCH). Palauttaa "" onnistuessa, muuten syyn.

    Vika 14.11.2026 (tulos 14-49, mcp-model-router #54): kun haaralle oli jo PR, avaa_pr ilmoitti "(paivitetty)",
    mutta vain haara paivittyi; uusi kuvaus jai GitHubiin lahettamatta, ja raportti luuli sen menneen perille.
    """
    osuma = PR_NUMERO_RE.match(osoite)
    if not osuma:
        return "PR:n numero puuttuu osoitteesta"
    pyynto = urllib.request.Request(
        f"https://api.github.com/repos/{OMISTAJA}/{repo}/pulls/{osuma.group(1)}",
        data=json.dumps({"title": otsikko, "body": runko}).encode(), method="PATCH",
        headers={"Authorization": "Bearer " + tunnus, "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "User-Agent": "yojono-pr-kutsu"})
    try:
        with avaa(pyynto, timeout=30) as vastaus:
            tieto = json.loads(vastaus.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return "HTTP %s" % e.code
    except (urllib.error.URLError, ValueError, OSError) as e:
        return type(e).__name__
    def sama(a, b):
        return isinstance(a, str) and a.replace("\r\n", "\n").strip() == b.replace("\r\n", "\n").strip()
    if not isinstance(tieto, dict) or not sama(tieto.get("body"), runko) or not sama(tieto.get("title"), otsikko):
        return "GitHubin vastaus ei vastaa lahetettya kuvausta"
    return ""


def avaa_pr(repo, haara, botti, otsikko, kuvaus, tunnus, avaa=urllib.request.urlopen):
    """Avaa PR forkista alkuperaiseen repoon. Palauttaa PR:n osoitteen.

    Jos haaralle on jo avoin PR, push on paivittanyt sen koodin; otsikko ja kuvaus paivitetaan erikseen PATCHilla.
    Jos kuvauksen paivitys ei onnistu, paluuarvo kertoo sen (ei virhetta, koska haara on jo paivitetty).
    """
    runko = {
        "title": pr_otsikko(otsikko),
        "head": f"{botti}:{haara}",
        "base": pohja_haara(repo),
        "body": str(kuvaus)[:KUVAUS_MAX] + ALAKUULO,
        "maintainer_can_modify": False,
    }
    pyynto = urllib.request.Request(
        f"https://api.github.com/repos/{OMISTAJA}/{repo}/pulls", data=json.dumps(runko).encode(), method="POST",
        headers={"Authorization": "Bearer " + tunnus, "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "User-Agent": "yojono-pr-kutsu"})
    try:
        with avaa(pyynto, timeout=30) as vastaus:
            osoite = json.loads(vastaus.read().decode("utf-8")).get("html_url")
    except urllib.error.HTTPError as e:
        if e.code == 422:
            # Yleisin syy: haaralle on jo avoin PR. Push on silloin jo paivittanyt sen (vika 31.10.: raportit luulivat epaonnistuneen).
            olemassa = olemassa_oleva_pr(repo, haara, botti, tunnus, avaa=avaa)
            if olemassa:
                syy = paivita_pr_kuvaus(repo, olemassa, runko["title"], runko["body"], tunnus, avaa=avaa)
                if syy:
                    return olemassa + " (haara paivitetty; otsikkoa ja kuvausta EI paivitetty: %s)" % syy
                return olemassa + " (paivitetty: haara, otsikko ja kuvaus)"
        raise PrVirhe("GitHub hylkasi PR:n (HTTP %s)" % e.code)
    except (urllib.error.URLError, ValueError, OSError) as e:
        raise PrVirhe("PR-pyynto epaonnistui: " + type(e).__name__)
    if not isinstance(osoite, str) or not osoite.startswith("https://github.com/"):
        raise PrVirhe("GitHubin vastauksesta puuttuu PR:n osoite")
    return osoite


# --- Gitea (tyokalukirjasto) -----------------------------------------------------------------------------------------
# Tonyn paatokset A1175 (vaihtoehto B) ja A1191 (rajattu Gitea-tunnus). Ainoa sallittu Gitea-repo on tyokalukirjasto.
# Osoite ei ole repossa (julkinen repo: ei tailnet-nimia, test_repo). Tony kirjoittaa sen tiedostoon OLETUS_GITEA_OSOITE.
OLETUS_GITEA_OSOITE = "/etc/claudejono-pr/gitea-osoite"
GITEA_URL_RE = re.compile(r"^https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.[a-z0-9-]{1,63}\.ts\.net$")   # vain tailnet-nimi
GITEA_OMISTAJA = "tony"
GITEA_REPOT = ("tyokalukirjasto",)
GITEA_POHJA = "main"
OLETUS_GITEA_TUNNUS = "/etc/claudejono-pr/gitea.token"
GITEA_TUNNUS_RE = re.compile(r"^[0-9a-f]{40}$")             # Gitean henkilokohtainen paasytunnus (40 heksamerkkia)
GITEA_ALAKUULO = "\n\n---\nAgentin tekema ehdotus. Vain Tony yhdistaa (mainin suojaus Giteassa)."


def sallittu_gitea_repo(repo):
    return isinstance(repo, str) and repo in GITEA_REPOT


def lue_gitea_tunnus(polku):
    """Lukee Gitea-tunnuksen tiedostosta ja tarkistaa muodon. Virheilmoitus ei sisalla tunnusta."""
    try:
        with open(polku, encoding="ascii") as f:
            tunnus = f.read().strip()
    except (OSError, UnicodeDecodeError):
        raise PrVirhe("Gitea-tunnustiedostoa ei voi lukea: " + polku)
    if not GITEA_TUNNUS_RE.match(tunnus):
        raise PrVirhe("Gitea-tunnustiedoston muoto ei kelpaa")
    return tunnus


def lue_gitea_osoite(polku):
    """Lukee Gitean osoitteen (https://<nimi>.<tailnet>.ts.net) tiedostosta. Muu muoto (IP, http, polku, portti) hylataan."""
    try:
        with open(polku, encoding="ascii") as f:
            osoite = f.read().strip().rstrip("/")
    except (OSError, UnicodeDecodeError):
        raise PrVirhe("Gitean osoitetiedostoa ei voi lukea: " + polku)
    if not GITEA_URL_RE.match(osoite):
        raise PrVirhe("Gitean osoite ei kelpaa (vain https:// ja tailnet-nimi)")
    return osoite


def _gitea_api(url, polku):
    return "%s/api/v1/repos/%s/%s" % (url, GITEA_OMISTAJA, polku)


def _gitea_pyynto(osoite, tunnus, data=None, method=None):
    """Pyynto, jonka Authorization-otsake ei seuraa uudelleenohjausta toiseen osoitteeseen (add_unredirected_header)."""
    pyynto = urllib.request.Request(osoite, data=data, method=method, headers={
        "Accept": "application/json", "Content-Type": "application/json", "User-Agent": "yojono-pr-kutsu"})
    pyynto.add_unredirected_header("Authorization", "token " + tunnus)
    return pyynto


def tarkista_gitea(repo, hakemisto, haara, suorita=subprocess.run):
    """Paikalliset tarkistukset Gitea-PR:lle (ei verkkoa): vain GITEA_REPOT, haara yo/<nimi>, samat polkurajat kuin GitHubissa."""
    if not sallittu_gitea_repo(repo):
        raise PrVirhe("Gitea-repo ei ole sallittu: " + str(repo))
    return _tarkista_paikallinen(repo, hakemisto, haara, GITEA_POHJA, suorita)


GITEA_MAIN_REF = "refs/remotes/gitea/main"


def _gitea_kohde(url, repo):
    return "%s/%s/%s.git" % (url, GITEA_OMISTAJA, repo)


def sovita_gitea_mainiin(url, hakemisto, repo, haara, botti, tunnuspolku, suorita=subprocess.run):
    """Hakee Gitean mainin (GITEA_MAIN_REF) ja varmistaa, etta haaralla on sen kanssa yhteinen historia.

    Tausta (tulos 2026-12-03-02): Tony alusti Gitean repon README:lla, mutta jono rakensi kirjaston omaan historiaansa. Ilman
    yhteista committia Gitea ei voi muodostaa PR:aa, eika jonolla ole lukuoikeutta mainiin (tunnus on vain prbotilla).
    Jos yhteista historiaa ei ole, haaran kaikki tiedostot kopioidaan yhdeksi commitiksi Gitean mainin paalle (lisaa ja
    korvaa, ei poista). Muussa tapauksessa haaraa ei muuteta. Hakemisto on claudejono-pr:n oma tilapainen repo.
    Palauttaa "ennallaan" tai "sovitettu"."""
    if not sallittu_gitea_repo(repo) or not HAARA_RE.match(haara):
        raise PrVirhe("Gitea-sovitus: repo tai haara ei kelpaa")
    with tempfile.TemporaryDirectory() as tmp:
        ymp = _git_ymparisto(tmp, botti, tunnuspolku)
        r = suorita(["git", "-C", hakemisto, "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null", "fetch", "-q",
                     "--no-tags", _gitea_kohde(url, repo), "+refs/heads/%s:%s" % (GITEA_POHJA, GITEA_MAIN_REF)],
                    capture_output=True, text=True, timeout=180, check=False, env=ymp)
    if r.returncode != 0:
        loppu = ((r.stderr or "") + (r.stdout or "")).strip()[-300:]
        raise PrVirhe("Gitean mainin haku epaonnistui (onko repo alustettu ja tunnus voimassa?): " + loppu)
    if _git(hakemisto, "merge-base", GITEA_MAIN_REF, "refs/heads/" + haara, suorita=suorita)[0] == 0:
        return "ennallaan"
    koodi, vanha, _ = _git(hakemisto, "rev-parse", "--verify", "refs/heads/" + haara, suorita=suorita)
    if koodi != 0:
        raise PrVirhe("haaraa ei ole paikallisesti: " + haara)
    koodi, puu, _ = _git(hakemisto, "ls-tree", "-r", "-z", "--full-tree", "refs/heads/" + haara, suorita=suorita)
    if koodi != 0:
        raise PrVirhe("haaran tiedostolistaa ei saatu")
    with tempfile.TemporaryDirectory() as tmp:
        ymp = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        ymp.update({"GIT_INDEX_FILE": os.path.join(tmp, "index"), "GIT_AUTHOR_NAME": botti, "GIT_COMMITTER_NAME": botti,
                    "GIT_AUTHOR_EMAIL": botti + "@tyokalukirjasto.invalid",
                    "GIT_COMMITTER_EMAIL": botti + "@tyokalukirjasto.invalid"})

        def aja(*args, syote=None):
            t = suorita(["git", "-C", hakemisto, "-c", "core.hooksPath=/dev/null", *args], capture_output=True, text=True,
                        timeout=60, check=False, env=ymp, input=syote)
            if t.returncode != 0:
                raise PrVirhe("Gitea-sovitus epaonnistui (git %s)" % args[0])
            return (t.stdout or "").strip()
        aja("read-tree", GITEA_MAIN_REF)
        aja("update-index", "-z", "--index-info", syote=puu.rstrip("\0") + "\0")
        uusi_puu = aja("write-tree")
        viesti = "%s\n\nSovitettu Gitean mainin paalle (ei yhteista historiaa); alkuperainen karki %s.\n" % (haara, vanha[:12])
        uusi = aja("commit-tree", uusi_puu, "-p", GITEA_MAIN_REF, "-m", viesti)
        aja("update-ref", "refs/heads/" + haara, uusi, vanha)
    return "sovitettu"


def pushaa_gitea(url, hakemisto, repo, haara, botti, tunnuspolku, suorita=subprocess.run):
    """Pushaa haaran yo/<nimi> suoraan Gitean repoon (ei force, ei mainia). Tunnus kulkee vain askpass-skriptin kautta."""
    if not sallittu_gitea_repo(repo) or not HAARA_RE.match(haara):
        raise PrVirhe("Gitea-push: repo tai haara ei kelpaa")
    with tempfile.TemporaryDirectory() as tmp:
        ymp = _git_ymparisto(tmp, botti, tunnuspolku)
        kohde = _gitea_kohde(url, repo)
        refspec = "refs/heads/%s:refs/heads/%s" % (haara, haara)
        r = suorita(["git", "-C", hakemisto, "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null",
                     "push", kohde, refspec], capture_output=True, text=True, timeout=180, check=False, env=ymp)
    if r.returncode != 0:
        loppu = ((r.stderr or "") + (r.stdout or "")).strip()[-300:]
        raise PrVirhe("Gitea-push epaonnistui (onko botti yhteistyokumppani ja tunnus voimassa?): " + loppu)


def _gitea_pr_osoite(url, tieto):
    osoite = tieto.get("html_url") if isinstance(tieto, dict) else None
    if isinstance(osoite, str) and osoite.startswith("%s/%s/" % (url, GITEA_OMISTAJA)):
        return osoite
    return None


def olemassa_oleva_gitea_pr(url, repo, haara, tunnus, avaa):
    """(numero, osoite) avoimelle PR:lle haarasta haara -> main samassa repossa, tai None (myos virheissa)."""
    kysely = urllib.parse.urlencode({"state": "open", "limit": 50})
    pyynto = _gitea_pyynto(_gitea_api(url, "%s/pulls?%s" % (repo, kysely)), tunnus)
    try:
        with avaa(pyynto, timeout=30) as vastaus:
            lista = json.loads(vastaus.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, OSError):
        return None
    for pr in lista if isinstance(lista, list) else []:
        if not isinstance(pr, dict):
            continue
        head, base = pr.get("head") or {}, pr.get("base") or {}
        if (isinstance(head, dict) and head.get("ref") == haara and isinstance(base, dict) and base.get("ref") == GITEA_POHJA
                and isinstance(pr.get("number"), int) and _gitea_pr_osoite(url, pr)):
            return pr["number"], _gitea_pr_osoite(url, pr)
    return None


def avaa_gitea_pr(url, repo, haara, otsikko, kuvaus, tunnus, avaa):
    """Avaa PR:n haarasta yo/<nimi> mainiin. Jos haaralle on jo avoin PR (Gitea: 409), paivittaa otsikon ja kuvauksen PATCHilla."""
    runko = {
        "title": pr_otsikko(otsikko),
        "head": haara,
        "base": GITEA_POHJA,
        "body": str(kuvaus)[:KUVAUS_MAX] + GITEA_ALAKUULO,
    }
    pyynto = _gitea_pyynto(_gitea_api(url, repo + "/pulls"), tunnus, data=json.dumps(runko).encode(), method="POST")
    try:
        with avaa(pyynto, timeout=30) as vastaus:
            osoite = _gitea_pr_osoite(url, json.loads(vastaus.read().decode("utf-8")))
    except urllib.error.HTTPError as e:
        if e.code in (409, 422):
            olemassa = olemassa_oleva_gitea_pr(url, repo, haara, tunnus, avaa)
            if olemassa:
                numero, osoite = olemassa
                paivitys = _gitea_pyynto(_gitea_api(url, "%s/pulls/%d" % (repo, numero)), tunnus, method="PATCH",
                                         data=json.dumps({"title": runko["title"], "body": runko["body"]}).encode())
                try:
                    with avaa(paivitys, timeout=30) as vastaus:
                        tieto = json.loads(vastaus.read().decode("utf-8"))
                except urllib.error.HTTPError as e2:
                    return osoite + " (haara paivitetty; otsikkoa ja kuvausta EI paivitetty: HTTP %s)" % e2.code
                except (urllib.error.URLError, ValueError, OSError) as e2:
                    return osoite + " (haara paivitetty; otsikkoa ja kuvausta EI paivitetty: %s)" % type(e2).__name__
                if not isinstance(tieto, dict) or str(tieto.get("body", "")).strip() != runko["body"].strip():
                    return osoite + " (haara paivitetty; otsikkoa ja kuvausta EI paivitetty: vastaus ei vastaa lahetettya)"
                return osoite + " (paivitetty: haara, otsikko ja kuvaus)"
        raise PrVirhe("Gitea hylkasi PR:n (HTTP %s)" % e.code)
    except (urllib.error.URLError, ValueError, OSError) as e:
        raise PrVirhe("Gitea-PR-pyynto epaonnistui: " + type(e).__name__)
    if not osoite:
        raise PrVirhe("Gitean vastauksesta puuttuu PR:n osoite")
    return osoite


def luo_gitea_pr(repo, hakemisto, haara, otsikko, kuvaus, env=None, suorita=None, avaa=None):
    """Koko Gitea-ketju: tarkistukset, paivaraja, push (vain yo/-haara), PR. Palauttaa PR:n osoitteen.

    Osoite- ja tunnuspolun voi vaihtaa vain antamalla env-parametrin, jossa on YOJONO_GITEA_OSOITE tai YOJONO_GITEA_TUNNUS
    (testit). Paaohjelma (env=None) kayttaa aina kiinteita polkuja OLETUS_GITEA_*, vaikka prosessin ymparistossa olisi
    YOJONO_GITEA_*-muuttujia. YOJONO_PR_TILA ja YOJONO_BOT_KAYTTAJA luetaan ymparistosta kuten GitHub-polulla."""
    polut = {} if env is None else env
    env = os.environ if env is None else env
    suorita = suorita or subprocess.run
    avaa = avaa or urllib.request.urlopen
    tarkista_todennus(kuvaus)
    botti = botti_kayttaja(env)
    if not sallittu_gitea_repo(repo):
        raise PrVirhe("Gitea-repo ei ole sallittu: " + str(repo))
    if not isinstance(haara, str) or not HAARA_RE.match(haara):
        raise PrVirhe("haaran pitaa olla muotoa yo/<nimi> (pienet kirjaimet, numerot, . _ -)")
    if not os.path.isdir(os.path.join(hakemisto, ".git")):
        raise PrVirhe("hakemisto ei ole git-repo")
    url = lue_gitea_osoite(polut.get("YOJONO_GITEA_OSOITE", OLETUS_GITEA_OSOITE))
    tunnuspolku = polut.get("YOJONO_GITEA_TUNNUS", OLETUS_GITEA_TUNNUS)
    tunnus = lue_gitea_tunnus(tunnuspolku)                 # puuttuva/virheellinen osoite tai tunnus ei kuluta paivarajaa
    # Erotus ja polkurajat lasketaan Gitean oikeaa mainia vasten (ei paikallista mainia, joka voi olla eri historiaa).
    sovita_gitea_mainiin(url, hakemisto, repo, haara, botti, tunnuspolku, suorita=suorita)
    _tarkista_paikallinen(repo, hakemisto, haara, GITEA_MAIN_REF, suorita)
    if not varaa_paikka(env.get("YOJONO_PR_TILA", OLETUS_TILA)):
        raise PrVirhe("paivaraja %d PR-yritysta taynna" % RAJA_PAIVASSA)
    pushaa_gitea(url, hakemisto, repo, haara, botti, tunnuspolku, suorita=suorita)
    return avaa_gitea_pr(url, repo, haara, otsikko, kuvaus, tunnus, avaa)


def luo_pr(repo, hakemisto, haara, otsikko, kuvaus, env=None, suorita=subprocess.run, avaa=urllib.request.urlopen):
    """Koko ketju: tarkistukset, paivaraja, push, PR. Palauttaa PR:n osoitteen."""
    env = os.environ if env is None else env
    tarkista_todennus(kuvaus)                              # ensin: hylkays ei kuluta paivarajaa eika pushaa mitaan
    botti = botti_kayttaja(env)
    tarkista(repo, hakemisto, haara, suorita=suorita)
    with tempfile.TemporaryDirectory() as tmp:
        forkpolku = tunnus_tiedosto(env, repo, "fork", tmp)
        forktunnus = lue_tunnus(forkpolku)                 # puuttuva/virheellinen tunnus ei kuluta paivarajaa
        if not varaa_paikka(env.get("YOJONO_PR_TILA", OLETUS_TILA)):
            raise PrVirhe("paivaraja %d PR-yritysta taynna" % RAJA_PAIVASSA)
        sync = paivita_fork(repo, botti, forktunnus, avaa=avaa)
        pushaa(hakemisto, repo, haara, botti, forkpolku, suorita=suorita, sync=sync)
        return avaa_pr(repo, haara, botti, otsikko, kuvaus, lue_tunnus(tunnus_tiedosto(env, repo, "pr", tmp)), avaa=avaa)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if len(argv) == 4 and argv[0] == "tarkista":
            tiedostot = (tarkista_gitea if sallittu_gitea_repo(argv[1]) else tarkista)(argv[1], argv[2], argv[3])
            print("ok: %d tiedostoa" % len(tiedostot))
            return 0
        if len(argv) == 6 and argv[0] == "pr":
            with open(argv[5], encoding="utf-8") as f:
                kuvaus = f.read()
            varoitus = kuvaus_varoitus(kuvaus)
            if varoitus:
                print("pr_kutsu: " + varoitus, file=sys.stderr)
            if sallittu_gitea_repo(argv[1]):
                print(luo_gitea_pr(argv[1], argv[2], argv[3], argv[4], kuvaus))
            else:
                print(luo_pr(argv[1], argv[2], argv[3], argv[4], kuvaus))
            return 0
    except PrVirhe as e:
        print("pr_kutsu: %s" % e, file=sys.stderr)
        return 1
    except OSError as e:
        print("pr_kutsu: tiedostovirhe: %s" % type(e).__name__, file=sys.stderr)
        return 1
    print("kaytto: pr_kutsu tarkista REPO HAKEMISTO HAARA | pr REPO HAKEMISTO HAARA OTSIKKO KUVAUSTIEDOSTO", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
