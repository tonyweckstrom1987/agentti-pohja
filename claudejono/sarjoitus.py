"""PR-sarjoitus (Tonyn paatos A1174, 1.12.2026): jono ei aloita uutta PR-tehtavaa tiedostoon, jolla on jo avoin PR.

Syy: 1.12. aamulla kuusi yon PR:aa samaan tiedostoon rakentui eri vanhoista maineista eika yksikaan yhdistynyt
yhdessa. Sarjoitus estaa ruuhkan syntymisen: ennen kuin ajuri varaa PR-tehtavan, se lukee kohderepon avoimet PR:t
ja niiden tiedostot (GitHub REST, vain GET, github_luku: vain luku -tunnus, ETag-valimuisti, rajavartija).

Saannot (tarkista()):
1. Tehtava jatkaa avointa PR:aa, jos se viittaa sen numeroon (#N, PR N, /pull/N): sen PR:n tiedostot ja raja eivat esta.
2. Jos tehtavan mainitsema tiedosto on avoimessa PR:ssa, jota tehtava ei jatka: tehtava odottaa (jaa jonoon ilman tulosta).
3. Jos repossa on RAJA_AVOIMIA tai enemman avoimia PR:ia eika tehtava jatka niista mitaan: tehtava odottaa.

Kohde: rivin `Kohderepo: <repo>` repot, jos rivi on (muut maininnat ovat silloin taustaa). Muuten tehtavassa
nimetyt repot (OLETUS_REPOT); jos repoa ei nimeta mutta tehtava mainitsee polun, jonka hakemisto on
agentti-pohjassa, OLETUS_REPO. Muut (esim. docs-repon koulu/-polut) eivat kuulu sarjoitukseen.
Kieltolause ("Ei muutoksia tiedostoon X", "Ala muuta X:aa") ei ole muutos: sen polkuja ei lueta (vika 8.12.2026:
tehtava 2026-12-08-09 odotti 5 h #578:n takana, koska Rajat-kohta kielsi muuttamasta claudejono/ajuri.py:ta).
Sarjoitus koskee vain PR-tehtavia (teksti mainitsee PR:n eika kiella sita: "Ei PR:aa,") ja vain Claude-reittia (ajuri.aja).
Lukuvirhe (verkko, raja, JSON) ei esta ajoa: sarjoitus on ruuhkan ehkaisy, ei turvaraja (PR-tyokalun omat rajat
pysyvat). Virheesta kirjataan vain tyypin nimi.
"""
import re
from pathlib import Path

RAJA_AVOIMIA = 10           # avoimia PR:ia per repo (A1174 5 -> A1245 10, Tony 5.12.2026); vanha PR-jarru (silmukka.PR_JARRU_RAJA) koskee vain suunnittelua
OLETUS_REPO = "agentti-pohja"
REPO_JUURI = Path(__file__).resolve().parent.parent   # agentti-pohjan juuri, josta ajuri ajetaan
OMISTAJA = "tonyweckstrom1987"
OLETUS_REPOT = ("agentti-pohja", "mcp-model-router", "ai-pr-reviewer-action", "llm-stopcheck", "ideapankki", "evalkit",
                "kauppatiimi", "mcp-doctor", "llm-cassette")

PR_TEHTAVA_RE = re.compile(r"\bPR\b|(?i:pull request)")   # isot kirjaimet: "pr-tila", "pr_kutsu" eivat ole PR-tehtavia
# Polku: vahintaan yksi kauttaviiva ja paate, tai pelkka nimi.paate lainausmerkeissa. Ei URL:ia eika absoluuttista polkua.
POLKU_RE = re.compile(r"(?<![\w/.:~-])((?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]*\.[A-Za-z0-9]{1,6})(?![\w/])")
NIMI_RE = re.compile(r"`([A-Za-z0-9_-][A-Za-z0-9_.-]*\.[A-Za-z0-9]{1,6})`")
OHITETUT_ALUT = ("docs-ulos/", "docs/muutokset/")   # docs-repoon menevat ja haarakohtaiset muutosrivit eivat ole jaettuja
# Kohderepo-rivi rajaa sarjoituksen sen repoihin. Vika 4.12.2026: agentti-pohjan tehtava 2026-12-04-01 mainitsi
# taustana routerin raportin, ja routerin 5/5 avointa PR:aa piti sen ODOTTAA-tilassa 3,5 h.
KOHDEREPO_RE = re.compile(r"(?im)^[\s>*#_-]*kohderepo\b[*_]*\s*:[ \t]*(.+)$")
# Kieltolause: kasky, joka kieltaa muuttamasta ("Ei muutoksia tiedostoon X", "Ala muuta X:aa"). Kielto lasketaan vain
# lauseen tai sivulauseen alussa (kuvaileva "korjaus ei muuta API:a" ei ole kasky), eika rajaus "ala muuta muita kuin X"
# tai "ei mitaan paitsi X" ole kielto, koska se tarkoittaa "muuta vain X:aa" (tarkastajan loydos #580).
KIELTO_RE = re.compile(r"\b(?:ei|\u00e4l\u00e4|ala)\s+(?:saa\s+)?(?:muutoksia|muuttaa|muuteta|muuta|kosketa|koskea|koske)\b",
                       re.IGNORECASE)
# Sivulauseen raja: pilkku tai sidesana, jota ei seuraa polku, koodinimi tai lainaus (silloin luettelo jatkuu).
SIVULAUSE_RAJA_RE = re.compile(r"(?:,|;|\s(?:ja|vaan|mutta|sek\u00e4|seka|eli))\s+"
                               r"(?![`'\"(]|[\w.-]*/|[\w-]+\.[A-Za-z0-9]{1,6}\b)", re.IGNORECASE)
RAJAUS_RE = re.compile(r"\b(?:kuin|paitsi)\b", re.IGNORECASE)
LAUSEEN_ALKU_RE = re.compile(r"(?:^|[:(;,*>#\u2013-]|\b(?:ja|mutta|vaan|eli)|\brajat)$", re.IGNORECASE)
LAUSE_RAJA_RE = re.compile(r"(?<=[.!?;])\s+|\n")
VIITE_RE = re.compile(r"(?:#|\bPR(?::[a-z\u00e4\u00f6]+)?\s+#?|/pull/)(\d{1,6})\b", re.IGNORECASE)


# Nimenomainen kielto "Ei PR:aa", "eika PR:aa", "Ala avaa PR:aa" (lauseen tai luettelon kohdan loppuun): tehtava ei
# avaa PR:aa, joten se ei kuulu sarjoitukseen. Vika 13.12.2026: dokumenttitehtava 2026-12-13-20 (PR:ien
# yhdistamisjarjestys docs-ulos-sivuksi) ja yllapitotehtava 2026-12-13-29 (tyokloonien siivous) odottivat
# agentti-pohjan 10/10 PR-rajan takana, vaikka kumpikin kielsi PR:n ("Ei PR:aa, ei commitia agentti-pohjaan");
# itsesuunnittelu laski ne avoimiksi, joten jono jai tyhjakaynnille. Kielto vaatii peraan valimerkin, rivin lopun
# tai jatkokiellon ("Ei PR:aa ennen testeja" ei ole kielto). PR isoilla kirjaimilla kuten PR_TEHTAVA_RE.
EI_PR_RE = re.compile(r"(?<![\w-])(?i:ei|eik\u00e4|eika|\u00e4l\u00e4\s+avaa|ala\s+avaa)\s+(?i:uutta\s+|omaa\s+)?"
                      r"PR(?::(?i:\u00e4\u00e4|aa|i\u00e4|ia))?(?=\s*(?:[,.;)]|$)|\s+(?i:eik\u00e4|eika|ei)\b)",
                      re.MULTILINE)


def on_pr_tehtava(teksti):
    """Teksti mainitsee PR:n eika kiella sita nimenomaisesti (EI_PR_RE)."""
    teksti = teksti or ""
    return bool(PR_TEHTAVA_RE.search(teksti)) and not EI_PR_RE.search(teksti)


def _ilman_kieltoja(lause):
    """Lause ilman kieltojen kohteita: "Ala muuta a/b.py:ta ja korjaa c/d.py" -> "... ja korjaa c/d.py". Kielto ulottuu
    kieltosanasta sivulauseen loppuun: pilkku tai ja/vaan/mutta/seka, jota EI seuraa polku tai koodinimi (silloin
    luettelo jatkuu: "ala muuta `a.py`, `b.py` tai c/d.py"). Kiellon edella oleva polku ("X:aan ei muutoksia") jaa
    varovaisuuden vuoksi sarjoitukseen, samoin kaikki polut, jos kielto ei ole lauseen alussa tai se on rajaus
    ("ala muuta muita kuin X"). Tarkastajan loydokset #580."""
    for osuma in KIELTO_RE.finditer(lause):
        if not LAUSEEN_ALKU_RE.search(lause[:osuma.start()].rstrip()):
            continue   # kuvaileva "ei muuta" kesken lauseen
        loppu = SIVULAUSE_RAJA_RE.search(lause, osuma.end())
        raja = loppu.start() if loppu else len(lause)
        if RAJAUS_RE.search(lause, osuma.end(), raja):
            continue   # "muuta vain X": X on muutos
        return lause[:osuma.start()] + " " + _ilman_kieltoja(lause[raja:])
    return lause


def tehtavan_polut(teksti):
    """Tehtavan mainitsemat tiedostopolut (joukko). URL:t, absoluuttiset polut, docs-ulos/-polut ja kieltolauseet
    ohitetaan."""
    teksti = re.sub(r"https?://\S+", " ", teksti or "")
    teksti = "\n".join(_ilman_kieltoja(l) for l in LAUSE_RAJA_RE.split(teksti))
    polut = set(POLKU_RE.findall(teksti)) | set(NIMI_RE.findall(teksti))
    tulos = set()
    for p in polut:
        while p.startswith("./"):
            p = p[2:]
        p = p.rstrip(".")   # lauseen loppupiste; "./"-alku poistetaan ensin, muuten polusta tulisi "/..."
        if not p or ".." in p.split("/") or p.startswith(OHITETUT_ALUT) or "." not in p.rsplit("/", 1)[-1]:
            continue
        tulos.add(p)
    return tulos


def _agentti_pohjan_polku(polku, juuri):
    """Polun hakemisto on olemassa agentti-pohjassa (uusikin tiedosto olemassa olevaan hakemistoon kelpaa).
    Docs-repon polut (esim. koulu/, aanikirjat/) eivat osu, joten docs-tehtava ei joudu agentti-pohjan PR-rajaan."""
    if "/" not in polku:
        return False
    try:
        return (Path(juuri) / polku).parent.is_dir()
    except (OSError, ValueError):
        return False


def kohderepot(teksti, repot=OLETUS_REPOT):
    """Rivin `Kohderepo: a, b` tunnetut repot (jarjestyksessa); None, jos rivia ei ole tai siina ei ole tunnettua repoa."""
    m = KOHDEREPO_RE.search(teksti or "")
    if not m:
        return None
    nimet = [n.strip(" `*_.") for n in re.split(r"[,\s]+", m.group(1))]
    loydetyt = [n for n in dict.fromkeys(nimet) if n in repot]
    return loydetyt or None


def tehtavan_repot(teksti, repot=OLETUS_REPOT, juuri=None):
    """Kohderepot: jos tehtavassa on rivi `Kohderepo:`, vain sen repot (muut maininnat ovat taustaa, 4.12.2026).
    Muuten nimetyt repot tekstin jarjestyksessa; jos ei yhtaan mutta agentti-pohjan koodipolkuja on, [OLETUS_REPO];
    muuten []."""
    teksti = teksti or ""
    kohde = kohderepot(teksti, repot)
    if kohde:
        return kohde
    loydetyt = []
    for r in repot:
        m = re.search(r"(?<![\w-])" + re.escape(r) + r"(?![\w-])", teksti)
        if m:
            loydetyt.append((m.start(), r))
    if loydetyt:
        return [r for _, r in sorted(loydetyt)]
    juuri = REPO_JUURI if juuri is None else juuri
    return [OLETUS_REPO] if any(_agentti_pohjan_polku(p, juuri) for p in tehtavan_polut(teksti)) else []


def viitatut_prt(teksti):
    return {int(n) for n in VIITE_RE.findall(teksti or "")}


# Jatkoviite (itseparannus 6.12.2026, Tony "kylla"): pelkka maininta ei tee tehtavasta jatkoa. Yolla 5.-6.12. uudet
# PR-tehtavat mainitsivat taustana avoimia PR:ia ("odottavat PR:ien #531 ja #533 yhdistamista"), jolloin raja ohittui
# ja auki oli 8-9 PR:aa. Jatko = PR:n numero tehtavan otsikossa (ensimmainen #-otsikko) tai jatkoverbin perassa
# (jatka, korjaa, paivita, viimeistele; enintaan kaksi sanaa valissa), esim. "Jatka PR #505" tai "# Korjaa PR #534".
_PR_NUMERO = r"(?:#|\bPR(?::[a-z\u00e4\u00f6]+)?\s+#?|\S*/pull/)(\d{1,6})\b"
JATKOVERBI_RE = re.compile(r"\b(?:jatk|korja|p\u00e4ivit|paivit|viimeistel)\w*\s+(?:[^\s#]+\s+){0,2}?" + _PR_NUMERO,
                           re.IGNORECASE)
OTSIKKO_RE = re.compile(r"(?m)^#\s+(.+)$")


def jatkoviitteet(teksti):
    """PR-numerot, joita tehtava oikeasti jatkaa: otsikon viitteet ja jatkoverbin peraiset viitteet."""
    teksti = teksti or ""
    numerot = {int(n) for n in JATKOVERBI_RE.findall(teksti)}
    m = OTSIKKO_RE.search(teksti)
    if m:
        numerot |= viitatut_prt(m.group(1))
    return numerot


def sama_tiedosto(tehtavan, pr_n):
    """Tehtavan polku osuu PR:n tiedostoon, jos se on sama tai PR-polun loppuosa (kokonaisina osina)."""
    return pr_n == tehtavan or pr_n.endswith("/" + tehtavan)


def tarkista(teksti, hae_avoimet, raja=RAJA_AVOIMIA, repot=OLETUS_REPOT, juuri=None):
    """(syy, huom): syy = miksi tehtava odottaa (None = saa alkaa); huom = lukuvirheen tyyppi tai "".
    hae_avoimet(repo) -> lista {"nro": int, "tiedostot": [polku, ...]} (voi nostaa poikkeuksen)."""
    if not on_pr_tehtava(teksti):
        return None, ""
    kohteet = tehtavan_repot(teksti, repot, juuri)
    if not kohteet:
        return None, ""
    polut = tehtavan_polut(teksti)
    viitteet = jatkoviitteet(teksti)
    huom = []
    for repo in kohteet:
        try:
            avoimet = hae_avoimet(repo)
        except Exception as virhe:   # ei esta ajoa; vain tyyppi (viesti voi sisaltaa osoitteita tai otsakkeita)
            huom.append(f"{repo}: {type(virhe).__name__}")
            continue
        jatkettavat = {a["nro"] for a in avoimet} & viitteet
        repon_polut = {t[len(repo) + 1:] if t.startswith(repo + "/") else t for t in polut}   # "agentti-pohja/x.py" -> "x.py"
        for a in avoimet:
            if a["nro"] in jatkettavat:
                continue   # jatkettava PR: sen tiedostot saa muuttaa (sama PR paivittyy)
            osumat = sorted(t for t in repon_polut if any(sama_tiedosto(t, f) for f in a.get("tiedostot", ())))
            if osumat:
                return f"{repo}#{a['nro']} muuttaa jo tiedostoa {osumat[0]}: jatka sita PR:aa (viittaa #{a['nro']}) tai odota yhdistamista", ""
        if jatkettavat:
            continue   # jatko ei lisaa uutta PR:aa, joten raja ei koske sita
        if len(avoimet) >= raja:
            return f"{repo}: {len(avoimet)} avointa PR:aa (raja {raja}): odota yhdistamista tai jatka avointa PR:aa", ""
    return None, "; ".join(huom)


def hae_avoimet(repo, omistaja=OMISTAJA, hae=None, raja=None, hak=None):
    """Avoimet PR:t tiedostoineen: yksi GET listaan + yksi per PR (ETag-valimuisti: muuttumaton vastaus ei kuluta rajaa).
    Nostaa poikkeuksen, jos luku ei onnistu (RajaTaynna, HTTPError, ...)."""
    from agentti import github_luku   # myohainen tuonti, kuten silmukka.avoimet_prt
    import os
    hak = hak or os.path.expanduser(github_luku.VALIMUISTI_OLETUS)
    raja = raja or github_luku.Raja()
    hae = hae or (lambda url: github_luku.hae_json(url, raja, hak, user_agent="claudejono-sarjoitus")[0])
    pohja = f"https://api.github.com/repos/{omistaja}/{repo}/pulls"
    lista = hae(f"{pohja}?state=open&per_page=100")
    if not isinstance(lista, list):
        raise ValueError("ei lista")
    tulos = []
    for pr in lista:
        nro = pr.get("number")
        if not isinstance(nro, int) or isinstance(nro, bool):
            continue
        tiedostot = hae(f"{pohja}/{nro}/files?per_page=100")
        nimet = []
        for t in tiedostot if isinstance(tiedostot, list) else ():
            for avain in ("filename", "previous_filename"):   # uudelleennimetty: molemmat nimet ovat varattuja
                if isinstance(t.get(avain), str):
                    nimet.append(t[avain])
        tulos.append({"nro": nro, "tiedostot": nimet})
    return tulos
