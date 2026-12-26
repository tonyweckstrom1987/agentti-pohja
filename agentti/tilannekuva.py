"""Tilannekuva: tarkkailija-agenttien syote (VAIN LUKU, ei kirjoita mihinkaan muualle kuin annettuun hakemistoon).

Keraa tekstitiedostoiksi: GitHubin julkiset tiedot, yojonon tila ja raportit, kulut ja palvelimen perustila.
Isannan tila tulee CT115:n ssh-avaimella isannan pakotetusta vain luku -komennosta (isanta/snapshot_isanta.py). Agentti lukee vain nama tiedostot; salaisuuden nakoiset merkkijonot siivotaan pois ennen kirjoitusta.
Kaytto: python3 -m agentti.tilannekuva <kohdehakemisto>   (ymparisto: YOJONO_PERUS, PORTTI_TILA)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import github_luku
from .pr_kutsu import REPOT
from .yksikot import suodata_kohina

OMISTAJA = "tonyweckstrom1987"
RAJA_RIVEJA = 400
KAUPPA_HAKEMISTO = "/var/lib/claude-jono/kauppa"
KAUPPA_MAX_IKA_H = 26
MERGATUT_PAIVIA = 7
MERGATUT_MAX_RIVEJA = 40
MERGATUT_OTSIKKO_MAX = 80
SALAISUUDET = [
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password|bearer)\s*[:=]\s*\S{8,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"),
]


def siivoa(teksti):
    """Poistaa salaisuuden nakoiset merkkijonot ja rajaa pituuden."""
    for s in SALAISUUDET:
        teksti = s.sub("[poistettu]", teksti)
    rivit = teksti.splitlines()
    if len(rivit) > RAJA_RIVEJA:
        rivit = rivit[:RAJA_RIVEJA] + ["(katkaistu)"]
    return "\n".join(rivit) + "\n"


def _json(polku, oletus):
    try:
        return json.loads(Path(polku).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return oletus


def github_osio(hae=None):
    """Julkisten repojen viimeisimmat PR:t ja commitit (ilman tunnuksia)."""
    def oletushaku(url):
        pyynto = github_luku.pyynto(url, "agenttifirma-tilannekuva")
        with urllib.request.urlopen(pyynto, timeout=20) as v:
            return json.loads(v.read().decode("utf-8"))
    hae = hae or oletushaku
    rivit = ["# GitHub (julkiset repot)"]
    for repo in REPOT:
        rivit.append("\n## " + repo)
        try:
            prt = hae("https://api.github.com/repos/%s/%s/pulls?state=all&per_page=12&sort=updated" % (OMISTAJA, repo))
            for p in prt:
                tila = "mergattu" if p.get("merged_at") else p.get("state")
                rivit.append("- PR #%s [%s] %s (tekija %s, %s)" % (p.get("number"), tila, str(p.get("title"))[:90],
                                                                   (p.get("user") or {}).get("login"), str(p.get("updated_at"))[:10]))
            cs = hae("https://api.github.com/repos/%s/%s/commits?per_page=8" % (OMISTAJA, repo))
            for c in cs:
                rivit.append("- commit %s %s" % (str(c.get("sha"))[:7], str((c.get("commit") or {}).get("message", "")).splitlines()[0][:90]))
        except Exception as e:  # yksi repo ei saa kaataa kokonaisuutta
            rivit.append("(haku epaonnistui: %s)" % type(e).__name__)
    return "\n".join(rivit)


def mergatut_osio(hae=None, nyt=None):
    """Mergatut PR:t viimeisilta MERGATUT_PAIVIA paivalta (repo, numero, otsikko, merge-paiva). Vain luku; tarkkailija
    ei saa ehdottaa asiaa, joka nakyy jo tassa. Rivit rajattu MERGATUT_MAX_RIVEJA, otsikot MERGATUT_OTSIKKO_MAX merkkiin;
    yhden repon hakuvirhe ei estaa muita."""
    def oletushaku(url):
        pyynto = github_luku.pyynto(url, "agenttifirma-tilannekuva")
        with urllib.request.urlopen(pyynto, timeout=20) as v:
            return json.loads(v.read().decode("utf-8"))
    hae = hae or oletushaku
    raja = (nyt or datetime.now(timezone.utc)) - timedelta(days=MERGATUT_PAIVIA)
    rajaus = raja.strftime("%Y-%m-%dT%H:%M:%SZ")
    kohdat, virheet = [], []
    for repo in REPOT:
        try:
            prt = hae("https://api.github.com/repos/%s/%s/pulls?state=closed&sort=updated&direction=desc&per_page=30" % (OMISTAJA, repo))
            for p in prt:
                m = str(p.get("merged_at") or "")
                if m and m >= rajaus:
                    kohdat.append((m, repo, p.get("number"), " ".join(str(p.get("title")).split())[:MERGATUT_OTSIKKO_MAX]))
        except Exception as e:  # yksi repo ei saa kaataa kokonaisuutta
            virheet.append("(haku epaonnistui: %s: %s)" % (repo, type(e).__name__))
    kohdat.sort(reverse=True)
    rivit = ["# Mergatut PR:t, viimeiset %d paivaa" % MERGATUT_PAIVIA]
    for m, repo, nro, otsikko in kohdat[:MERGATUT_MAX_RIVEJA]:
        rivit.append("- %s #%s %s (mergattu %s)" % (repo, nro, otsikko, m[:10]))
    if len(kohdat) > MERGATUT_MAX_RIVEJA:
        rivit.append("(+%d vanhempaa jatetty pois)" % (len(kohdat) - MERGATUT_MAX_RIVEJA))
    if not kohdat:
        rivit.append("(ei mergattuja PR:ia)")
    return "\n".join(rivit + virheet)


VANHA_RAJA_PAIVIA = 7
VANHAT_OTSIKKO = "Vanhat (yli %d pv, ei ajankohtaisia)" % VANHA_RAJA_PAIVIA


def _on_vanha(pvm, tanaan):
    """Tosi, jos pvm (YYYY-MM-DD) on yli VANHA_RAJA_PAIVIA paivaa ennen tanaan-paivaa.
    Puuttuva tai jasentymaton pvm kasitellaan tuoreena."""
    if not isinstance(pvm, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", pvm):
        return False
    try:
        d = datetime.strptime(pvm, "%Y-%m-%d").date()
    except ValueError:
        return False
    return (tanaan - d).days > VANHA_RAJA_PAIVIA


def yojono_osio(perus, tanaan=None):
    perus = Path(perus)
    tanaan = tanaan or datetime.now(timezone.utc).date()
    tila = _json(perus / "tila.json", {})
    jono = _json(perus / "jono.json", {})
    rivit = ["# Yojono"]
    rivit.append("paivakatto: %s, kuukausikatto: %s" % (jono.get("paivakatto"), jono.get("kuukausikatto")))
    rivit.append("\n## Tehtavat (tila.json)")
    vanhat = []
    for tid, s in sorted((tila.get("tehtavat") or {}).items()):
        if _on_vanha(s.get("pvm"), tanaan):
            vanhat.append("- %s: %s, yrityksia %s, pvm %s" % (tid, s.get("tila"), s.get("yrityksia"), s.get("pvm")))
            continue
        rivit.append("- %s: %s, yrityksia %s, pvm %s, kulu %s, viesti: %s" % (
            tid, s.get("tila"), s.get("yrityksia"), s.get("pvm"), s.get("kulu"), str(s.get("viesti"))[:120]))
    if vanhat:
        rivit.append("\n## " + VANHAT_OTSIKKO)
        rivit.extend(vanhat)
    rivit.append("\n## Jonossa mutta ei ajettu")
    ajettu = set((tila.get("tehtavat") or {}))
    for t in jono.get("tehtavat", []):
        if t.get("id") not in ajettu:
            rivit.append("- %s [%s%s] %s" % (t.get("id"), t.get("tyyppi"), "/" + t["aihe"] if t.get("aihe") else "", t.get("repo")))
    rivit.append("\n## Viimeisimmat raportit")
    raportit = sorted((perus / "raportit").glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:12] if (perus / "raportit").is_dir() else []
    for r in raportit:
        try:
            teksti = r.read_text(encoding="utf-8")
            alku = [l for l in teksti.splitlines() if l.startswith(("- PR", "- Syy", "- Testit", "# "))][:5]
            koko = len(teksti)
        except OSError:
            alku, koko = [], 0
        rivit.append("- %s (%d merkkia): %s" % (r.name, koko, " | ".join(a.strip() for a in alku)))
    return "\n".join(rivit)


def _raporttikulut(perus):
    """{pvm: USD}: raporttitiedostojen (raportit/PVM-*.json) total_cost_usd -arvojen summa paivittain.
    Raportit eivat ylikirjoitu, kun sama tehtava ajetaan myohemmin uudelleen, toisin kuin tila.json:n tehtavarivi."""
    summat = {}
    hakemisto = Path(perus) / "raportit"
    if not hakemisto.is_dir():
        return summat
    for f in hakemisto.glob("????-??-??-*.json"):
        data = _json(f, {})
        kulu = data.get("total_cost_usd") if isinstance(data, dict) else None
        if isinstance(kulu, (int, float)) and not isinstance(kulu, bool):
            summat[f.name[:10]] = summat.get(f.name[:10], 0.0) + kulu
    return summat


PORTTI_SELITE = "selite: kirjaus syntyy vain kutsuista; tyhja jakso = ei kutsuja, ei vika"


def portti_tiivistelma(data, nyt=None):
    """Portin kirjanpidon vain luku -tiivistelma (rivit): kirjattujen paivien maara, viimeisin paiva ja
    paivat siita tahan paivaan. Vain YYYY-MM-DD-muotoiset avaimet lasketaan; rikkinainen tieto ei kaada."""
    nyt = nyt or datetime.now(timezone.utc)
    paivat = []
    if isinstance(data, dict):
        for avain in data:
            if isinstance(avain, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", avain):
                try:
                    paivat.append(datetime.strptime(avain, "%Y-%m-%d").date())
                except ValueError:
                    pass
    rivit = ["kirjattuja paivia: %d" % len(paivat)]
    if paivat:
        viim = max(paivat)
        rivit.append("viimeisin kirjattu paiva: %s, paivia siita tahan paivaan: %d" % (viim.isoformat(), max(0, (nyt.date() - viim).days)))
    else:
        rivit.append("viimeisin kirjattu paiva: ei yhtaan")
    rivit.append(PORTTI_SELITE)
    return rivit


def kulut_osio(perus, portti_tila, nyt=None):
    tila = _json(Path(perus) / "tila.json", {})
    rivit = ["# Kulut (USD)"]
    kulut = tila.get("kulut") or {}
    for pvm in sorted(kulut)[-14:]:
        rivit.append("- yojono %s: %s" % (pvm, kulut[pvm]))
    kk = {}
    for pvm, arvo in kulut.items():
        if isinstance(arvo, (int, float)):
            kk[pvm[:7]] = kk.get(pvm[:7], 0.0) + arvo
    jono = _json(Path(perus) / "jono.json", {})
    for kuu in sorted(kk)[-2:]:
        paivia = len([p for p in kulut if p.startswith(kuu)])
        ennuste = " (keskim. %.2f/pv, 30 pv ennuste %.1f)" % (kk[kuu] / paivia, kk[kuu] / paivia * 30) if paivia else ""
        rivit.append("kuukausi %s yhteensa: %.2f, kirjattuja paivia %d%s" % (kuu, kk[kuu], paivia, ennuste))
    rivit.append("paivakatto: %s, kuukausikatto: %s" % (jono.get("paivakatto"), jono.get("kuukausikatto")))
    rivit.append("\n## Taasmays (tehtavien kulut vs kirjattu paivakulu)")
    raportit = _raporttikulut(perus)
    for pvm in sorted(kulut)[-7:]:
        summa = sum(s.get("kulu") or 0 for s in (tila.get("tehtavat") or {}).values() if s.get("pvm") == pvm and isinstance(s.get("kulu"), (int, float)))
        kirjattu = kulut[pvm] if isinstance(kulut[pvm], (int, float)) else 0
        if abs(summa - kirjattu) < 0.01:
            merkki = "OK"
        elif pvm in raportit and abs(raportit[pvm] - kirjattu) < 0.01:
            merkki = "OK, raporttien summa %.2f tasmaa (tehtavarivi ylikirjoitettu myohemmalla ajolla)" % raportit[pvm]
        else:
            merkki = "ERO (uudelleenajot ja aiemmat yritykset voivat selittaa)"
        rivit.append("- %s: tehtavien viimeisimmat ajot %.2f, kirjattu %.2f -> %s" % (pvm, summa, kirjattu, merkki))
    if portti_tila:
        data = _json(Path(portti_tila) / "portti-kulu.json", {})
        rivit.append("\n## Portti (paivakirjanpito)")
        rivit.extend(portti_tiivistelma(data, nyt))
        rivit.append(json.dumps(data, ensure_ascii=True)[:1500])
    return "\n".join(rivit)


def kauppa_osio(hakemisto=None, nyt=None):
    """Kauppadatan kopion tuoreus (PAIVITETTY-tiedoston aikaleima). Hakemisto ymparistomuuttujasta KAUPPA_HAKEMISTO.
    Hakemiston puuttuessa ei halytysta; tiedoston puuttuessa, lukukelvottomalla tai yli KAUPPA_MAX_IKA_H vanhalla
    aikaleimalla tulee VAROITUS-rivi. Vain luku."""
    hakemisto = Path(hakemisto or os.environ.get("KAUPPA_HAKEMISTO", KAUPPA_HAKEMISTO))
    rivit = ["# Kauppadata"]
    if not hakemisto.is_dir():
        rivit.append("(ei kauppadataa talla koneella)")
        return "\n".join(rivit)
    nyt = nyt or datetime.now(timezone.utc)
    try:
        teksti = (hakemisto / "PAIVITETTY").read_text(encoding="utf-8").strip()
    except (OSError, ValueError) as e:
        rivit.append("VAROITUS: kauppadatan PAIVITETTY-tiedostoa ei voi lukea (%s)" % type(e).__name__)
        return "\n".join(rivit)
    try:
        aika = datetime.fromisoformat(teksti.replace("Z", "+00:00"))
        if aika.tzinfo is None:
            aika = aika.replace(tzinfo=timezone.utc)
    except ValueError:
        rivit.append("VAROITUS: kauppadatan PAIVITETTY-aikaleima on lukukelvoton")
        return "\n".join(rivit)
    ika_h = (nyt - aika).total_seconds() / 3600
    if ika_h > KAUPPA_MAX_IKA_H:
        rivit.append("VAROITUS: kauppadatan kopio on vanhentunut: paivitetty %s, ika %.1f h (raja %d h)" % (teksti, ika_h, KAUPPA_MAX_IKA_H))
    else:
        rivit.append("kauppadata tuore: paivitetty %s, ika %.1f h" % (teksti, ika_h))
    return "\n".join(rivit)


def _komento(*args):
    try:
        r = subprocess.run(list(args), capture_output=True, text=True, timeout=15, check=False)
        return (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired):
        return "(ei saatavilla)"


def palvelin_osio():
    rivit = ["# Palvelin (CT115)"]
    kokonais, kaytetty, vapaa = shutil.disk_usage("/")
    rivit.append("levy /: %.1f GB kaytetty / %.1f GB (vapaa %.1f GB)" % (kaytetty / 1e9, kokonais / 1e9, vapaa / 1e9))
    try:
        mem = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines() if ":" in l)
        rivit.append("muisti: yht %s, vapaana %s" % (mem.get("MemTotal", "?").strip(), mem.get("MemAvailable", "?").strip()))
        rivit.append("kuorma: " + Path("/proc/loadavg").read_text().strip())
    except OSError:
        rivit.append("(muisti/kuorma ei saatavilla)")
    rivit.append("\n## Epaonnistuneet palvelut (systemctl --failed)")
    rivit.append(suodata_kohina(_komento("systemctl", "list-units", "--failed", "--no-legend", "--no-pager")) or "(ei yhtaan)")
    rivit.append("\n## Ajastimet")
    rivit.append(_komento("systemctl", "list-timers", "--no-pager", "--no-legend")[:1500])
    rivit.append("\n## Versiot")
    for k in (("node", "--version"), ("npm", "--version"), ("python3", "--version"), ("git", "--version")):
        rivit.append("%s: %s" % (k[0], _komento(*k)[:60]))
    return "\n".join(rivit)


def isanta_osio(hae_tila=None):
    """Proxmox-isannan tila CT115:sta isannan pakotetun vain luku -komennon kautta. Epaonnistuminen ei kaada: osio kertoo syyn."""
    try:
        if hae_tila is None:
            from . import snapshot_kutsu
            hae_tila = snapshot_kutsu.tila
        return "# Proxmox-isanta ja kontit\n" + hae_tila()
    except Exception as e:
        return "# Proxmox-isanta ja kontit\n(isantaa ei saatavilla: %s)" % str(e)[:200]


def keraa_kaikki(kohde, perus="/var/lib/yojono", portti_tila="/var/lib/agentti/portti", hae=None, hae_isanta=None):
    """Kirjoittaa tilannekuvan tiedostot kohdehakemistoon; palauttaa kirjoitettujen nimien listan."""
    kohde = Path(kohde)
    kohde.mkdir(parents=True, exist_ok=True)
    osat = {
        "github.md": lambda: github_osio(hae) + "\n\n" + mergatut_osio(hae),
        "yojono.md": lambda: yojono_osio(perus),
        "kulut.md": lambda: kulut_osio(perus, portti_tila),
        "palvelin.md": palvelin_osio,
        "kauppa.md": kauppa_osio,
        "isanta.md": lambda: isanta_osio(hae_isanta),
    }
    nimet = []
    for nimi, f in osat.items():
        try:
            teksti = f()
        except Exception as e:
            teksti = "(osio epaonnistui: %s)" % type(e).__name__
        (kohde / nimi).write_text(siivoa(teksti), encoding="utf-8")
        nimet.append(nimi)
    (kohde / "aika.txt").write_text(time.strftime("%Y-%m-%d %H:%M:%S") + "\n", encoding="utf-8")
    return nimet


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("kaytto: python3 -m agentti.tilannekuva <kohdehakemisto>", file=sys.stderr)
        return 2
    nimet = keraa_kaikki(argv[0], os.environ.get("YOJONO_PERUS", "/var/lib/yojono"), os.environ.get("PORTTI_TILA", "/var/lib/agentti/portti"))
    print("tilannekuva: " + ", ".join(nimet))
    return 0


if __name__ == "__main__":
    sys.exit(main())
