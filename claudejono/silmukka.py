"""Itsekehittyva silmukka (Tonyn linjaus 2.11.2026 klo 16.10): jono ei tyhjene, optimointi toistuu, laatua tarkkaillaan.

Tama moduuli sisaltaa kolme asiaa, jotka ajuri kutsuu:
1. tarkista_tehtava / suodata: itsesuunnittelun tehtavien porttitarkistin. Julkaisu, raha, oikeudet, katot, ajastukset ja
   uusi suunta eivat mene jonoon vaan Tonyn sunnuntaiehdotuksiin.
2. luo_toistuvat: viikoittainen optimointikierros (toisto 7 pv) pohjasta toistuvat/optimointi.md.
3. pysaytetty: laatuotoksen pysaytysehto (laatu.py kirjaa tilan) estaa itsesuunnittelun ja toistuvat tehtavat.
4. Laatu ennen maaraa (A1068): kierroskohtainen raja (KIERROS_MAX_UUDET) ja PR-jarru (avoimet_prt, pr_jarru_kehote).

Tama moduuli EI muuta katto-, oikeus- tai polkurajoja. Se vain kiristaa sita, mika paasee jonoon.
"""
import json
import re
import urllib.request
from datetime import date, datetime
from pathlib import Path

JONO = "claude-jono"
AVOIMIA_ALARAJA = 5          # alle taman: itsesuunnittelu taydentaa jonoa (kompassi, Itsekehittyva infra)
TOISTUVAT_HAKEMISTO = Path(__file__).resolve().parent / "toistuvat"
TOISTUVAT = {"optimointi": 7}   # nimi -> toistovali vuorokausina
LAATU_TILA = "laatu-tila.json"
# Laatu ennen maaraa (Tonyn paatos A1068, 23.11.2026): yhdelta suunnittelukierrokselta enintaan 2 uutta tehtavatiedostoa.
# Raja lisataan AUTO_PER_AJO- ja AUTO_MAX_PAIVA-rajojen paalle (pienin voittaa); naita arvoja ei muuteta.
KIERROS_MAX_UUDET = 2
# PR-jarru (A1068): kun agentti-pohjassa on yli PR_JARRU_RAJA avointa PR:aa, suunnittelija ei ehdota uusia koodi-PR:ia.
PR_JARRU_RAJA = 20
PR_JARRU_REPO = "tonyweckstrom1987/agentti-pohja"
TOISTUVA_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-\d{2}-auto-([a-z0-9-]+)\.md$")

PISTEET_RE = re.compile(
    r"^[ \t]*Pisteet:[ \t]*hy.ty[ \t]*([1-5])\b.*?varmuus[ \t]*([1-5])\b.*?vaiva[ \t]*(\d+(?:[.,]\d+)?)[ \t]*h",
    re.IGNORECASE | re.MULTILINE)
MAX_VAIVA_H = 2
SUUNTA_RE = re.compile(r"^[ \t]*Suunta:[ \t]*(jatkoa|uusi)\b", re.IGNORECASE | re.MULTILINE)

# Karkea toimintosanalista: parempi ohjata Tonylle liikaa kuin paastaa lapi, mutta ei niin tiukka, etta jono tyhjenee.
# Takautuva koe 59 aiemmalla itse keksityilla tehtavalla (2.11.2026) nayttaa, mita pelkkien aihesanojen kaytto laukaisi
# (76 % tehtavista, mm. "julkaisulista", "systemd timer" diagnoosissa). Siksi luokat tunnistavat TOIMINNAN (muuta, lisaa, osta,
# julkaise), eivat pelkkaa aihetta. Ei-ASCII-merkit kirjoitetaan \u-koodeilla.
_A = "[a\u00e4]"
_O = "[o\u00f6]"
MUUTA = r"(?:lis" + _A + r"|muuta|muokkaa|vaihda|aseta|nosta|laske|kasvata|poista|laajenna|my" + _O + r"nn" + _A + r"|anna|asenna|luo|ota k" + _A + r"ytt" + _O + _O + r"n|s" + _A + _A + r"d" + _A + r")\w*"
# K7/49.14 (viikko/paatokset-2026-11-08.md rivi 20): "tilaa" on myos sanan "tila" partitiivi ("kun kauppatiimissa on tilaa").
# Verbiksi (rahan kaytto) se tulkitaan, kun sita ei edella olemisen tai maaran sana eika seuraa "on"/"ei"/"jaa"/"riittaa".
TILAA = ("".join(r"(?<!\b%s )" % w for w in (
    "on", "ole", "oli", "olla", "ollut", "olisi", "j" + _A + _A, "vie", "viev" + _A + "t", "tee", "tekee", "anna", "antaa",
    "v" + _A + "h" + _A + "n", "lis" + _A + _A, "paljon", "vapaata", "tarpeeksi", "riitt" + _A + "v" + _A + "sti",
    "enemm" + _A + "n", "v" + _A + "hemm" + _A + "n", "vapautuu", "vapauttaa", "s" + _A + _A + "st" + _A + _A))
         + r"\btilaa\b(?!\s+(?:on|oli|ei|j" + _A + _A + r"|riitt\w*|loppu\w*|vapautu\w*)\b)")
LUOKAT = {
    "julkaisu": re.compile(r"\bjulkaise\b|\bjulkaisen\b|\bjulkaisemme\b|\bjulkaistaan\b|npm publish|gh release|\bpostaa\b|merkitse julkaistuksi",
                           re.IGNORECASE),
    "raha": re.compile(r"\b(?:osta(?! ja pid)|ostaa|ostetaan|maksa|maksaa|maksetaan|" + TILAA + r"|tilataan|hanki|hankitaan|sijoita|sijoitetaan)\b",
                       re.IGNORECASE),
    "oikeudet": re.compile(r"\bsudoers|\bvisudo|\bchmod|\bchown|\bsetfacl|\bdeploy.?key"
                           r"|" + MUUTA + r"\s+(?:\w+\s+){0,3}(?:oikeu\w*|permission\w*)", re.IGNORECASE),
    "kulukatto": re.compile(r"\bauto_max|\bauto_per|" + MUUTA + r"\s+(?:\w+\s+){0,3}(?:kulukat\w*|\w*katto\w*|\w*katot|\w*katon|budjet\w*"
                            r"|p" + _A + r"iv" + _A + r"raja\w*|automerge\w*)", re.IGNORECASE),
    "ajastus": re.compile(r"\boncalendar|" + MUUTA + r"\s+(?:\w+\s+){0,3}(?:ajastin\w*|ajastu\w*|timer\w*|cron\w*)", re.IGNORECASE),
    "uusi-suunta": re.compile(r"uusi suunta|uusi tuote|uusi projekti|uusi agentti|uusi palvelu|uusi repo|aloita uusi|pivot",
                              re.IGNORECASE),
}
# Kompassin kiellot (ei jonoon missaan muodossa): Tonyn koulutyot, oikea raha ja ulkoinen julkaiseminen. Nama tarkistetaan JOKAISESTA
# lauseesta, myos kieltolauseista ja "Rajat"-riveilta: kielto-sana ("ei tarvitse kysya") ei saa ohittaa porttia. Hinta: "Ei LinkedIn-
# postausta" ohjautuu myos Tonylle, mika on hyvaksytty (parempi liikaa kuin liian vahan). Kuvioissa ei ole pelkkia aihesanoja, jotka
# kuuluvat tavalliseen tyohon (koulu-muistutus, julkaisulista, "avaa PR agentti-pohjan repoon").
KIELLETYT = {
    "koulu": re.compile(r"\byto\b|\bmatemati\w*|\bmatikka\w*|\bmatikan\b|\b(?:koulu|koti)teht" + _A + r"v\w*|\bkurssiteht" + _A + r"v\w*"
                        r"|\bharjoitusty" + _O + r"\w*|\bopinn" + _A + r"ytety\w*|\bessee\w*|\btentti\w*|\bkertauspaket\w*",
                        re.IGNORECASE),
    "oikea-raha": re.compile(r"\blive\b|\blive-?(?:kauppa|trad)\w*|\boikea\w*\s+raha\w*|\boikea\w*\s+rahal\w*|\boikean rahan|\bbinance\w*"
                             r"|\b(?:api|kauppa|exchange|p" + _O + r"rssi)\w*[- ]?avai\w*|\bapi[- ]?(?:key|secret)\b", re.IGNORECASE),
    "julkaisu": re.compile(r"\bnpm[- ]?(?:julkaisu\w*|publish)|\bpypi[- ]?julkaisu\w*|\bjulkaisu\s+versio\w*|\bjulkaisu\s+v?\d"
                                  r"|\blinkedin\w*|\bpostaus\w*|\bpostauks\w*|\bsome-?julkaisu\w*|\bblogijulkaisu\w*|\bblogipostau\w*"
                                  r"|\bulko(?:inen|isen|isia|iseen)\s+(?:pr|repo|pull)\w*|\bulkopuolise\w*\s+(?:pr|repo)\w*"
                                  r"|\btonyn nimiss" + _A + r"|\btonyn puolesta|\bmerkitse julkaistuksi", re.IGNORECASE),
}
# Lause, jossa kielletaan asia ("ei kulukattojen muutoksia", "ilman julkaisua"), ei ole ehdotus asiasta.
KIELTO_RE = re.compile(r"\b(ei|eik[a\u00e4]|[a\u00e4]l[a\u00e4]|ilman|kielletty|vain luku)\b", re.IGNORECASE)


def lauseet(teksti):
    """Pilkkoo tekstin riveiksi ja lauseiksi. Tyhjat pudotetaan."""
    out = []
    for rivi in (teksti or "").splitlines():
        for l in re.split(r"(?<=[.!?;])\s+", rivi):
            if l.strip():
                out.append(l.strip())
    return out


def tarkista_tehtava(sisalto):
    """(luokka, syy). luokka: 'ok', 'sunnuntai' (Tonyn paatettava) tai 'hylatty' (muotovirhe).

    Hylatty: pisteytys tai suunta puuttuu. Sunnuntai: Suunta on uusi tai lause ehdottaa julkaisua, rahaa, oikeuksia,
    kulukattoja, ajastuksia tai uutta suuntaa. Kieltolauseet ("ei saa muuttaa kattoja") eivat laukaise tarkistinta."""
    # Muototarkistus (Pisteet ym.) on ajurin tehtavaportissa (PORTTI, #170); tama tarkistin katsoo vain sisallon.
    # Puuttuva Suunta-rivi tulkitaan jatkoksi.
    sisalto = sisalto or ""
    pm = PISTEET_RE.search(sisalto)
    if pm and float(pm.group(3).replace(",", ".")) > MAX_VAIVA_H:
        return "hylatty", "vaiva yli %d h: pilko osiin" % MAX_VAIVA_H     # Tonyn paatos 4.11.2026: suunnittelija pilkkoo yli 2 h
    m = SUUNTA_RE.search(sisalto)
    if m and m.group(1).lower() == "uusi":
        return "sunnuntai", "uusi-suunta"
    for l in lauseet(sisalto):
        for nimi, re_ in KIELLETYT.items():
            if re_.search(l):
                return "sunnuntai", nimi
    for l in lauseet(sisalto):
        if l.lower().startswith(("rajat", "suunta:")) or KIELTO_RE.search(l):
            continue
        for nimi, re_ in LUOKAT.items():
            if re_.search(l):
                return "sunnuntai", nimi
    return "ok", ""


def otsikko(sisalto):
    for r in (sisalto or "").splitlines():
        if r.strip():
            return r.strip().lstrip("# ").strip()[:100]
    return ""


def suodata(tehtavat):
    """(hyvaksytyt, sunnuntaiehdotukset, hylatyt) tehtavalistasta. Jarjestys sailyy."""
    hyva, sunn, huono = [], [], []
    for t in tehtavat:
        luokka, syy = tarkista_tehtava(t.get("sisalto", ""))
        if luokka == "ok":
            hyva.append(t)
        elif luokka == "sunnuntai":
            sunn.append((t, syy))
        else:
            huono.append((t, syy))
    return hyva, sunn, huono


def sunnuntairivit(sunn):
    """Tonylle.md:hen kirjoitettavat rivit (sallittu polku). Tiedosto sunnuntaiehdotukset.md vaatisi sallittu_polku-muutoksen."""
    return "\n".join(f"- Sunnuntaiehdotus ({syy}): {t['nimi']} - {otsikko(t['sisalto'])}" for t, syy in sunn)[:900]


def avoimia(repo):
    """Tehtavat, joilla ei ole tulosta."""
    teht = Path(repo) / JONO / "tehtavat"
    tul = Path(repo) / JONO / "tulokset"
    if not teht.is_dir():
        return 0
    return sum(1 for p in teht.glob("*.md") if not (tul / p.name).exists())


def erapaiva(repo, nimi):
    """Toistuvan tehtavan seuraava luontipaiva: edellisen -auto-<nimi>.md:n paiva + toistovali. None = ei viela tehty (heti)."""
    teht = Path(repo) / JONO / "tehtavat"
    paivat = []
    for p in teht.glob(f"*-auto-{nimi}.md") if teht.is_dir() else []:
        m = TOISTUVA_RE.match(p.name)
        if m and m.group(2) == nimi:
            paivat.append(date.fromisoformat(m.group(1)))
    if not paivat:
        return None
    return max(paivat).toordinal() + TOISTUVAT[nimi]


def erapaiva_tullut(repo, nimi, nyt):
    e = erapaiva(repo, nimi)
    return e is None or nyt.date().toordinal() >= e


def toistuvan_sisalto(nimi):
    p = TOISTUVAT_HAKEMISTO / f"{nimi}.md"
    return p.read_text(encoding="utf-8") if p.is_file() else None


def toistuvat_erapaivalla(repo, nyt):
    """Toistuvat tehtavat, jotka pitaa luoda nyt: erapaiva tullut eika edellinen ole viela ajamatta."""
    tul = Path(repo) / JONO / "tulokset"
    teht = Path(repo) / JONO / "tehtavat"
    out = []
    for nimi in TOISTUVAT:
        odottaa = any(not (tul / p.name).exists() for p in teht.glob(f"*-auto-{nimi}.md")) if teht.is_dir() else False
        if not odottaa and erapaiva_tullut(repo, nimi, nyt) and toistuvan_sisalto(nimi) is not None:
            out.append(nimi)
    return out


def tila_polku(tyohak):
    return Path(tyohak) / LAATU_TILA


def lue_laatu_tila(tyohak):
    try:
        d = json.loads(tila_polku(tyohak).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def pysaytetty(tyohak):
    """Pysaytysehdon syy (merkkijono) tai None. Pysaytys poistuu vain kun Tony ajaa: python3 -m claudejono vapauta."""
    p = lue_laatu_tila(tyohak).get("pysaytetty")
    if isinstance(p, dict) and p.get("syy"):
        return str(p["syy"])[:200]
    return None


def avoimet_prt(repo=PR_JARRU_REPO, avaa=urllib.request.urlopen):
    """(maara, virhe): avointen PR:ien maara GitHubista (yksi GET, vain luku -tunnus github_luku.pyynto-funktion kautta).
    Yli 100 avointa palauttaa 100 (alaraja riittaa jarrulle). Virhe: (None, poikkeuksen tyypin nimi), ei viestia."""
    from agentti import github_luku   # myohainen tuonti: silmukka ei tarvitse agentti-pakettia muuhun
    url = f"https://api.github.com/repos/{repo}/pulls?state=open&per_page=100"
    try:
        with avaa(github_luku.pyynto(url, "claudejono-pr-jarru"), timeout=15) as r:
            lista = json.loads(r.read().decode("utf-8"))
    except Exception as e:   # verkko-, HTTP- ja JSON-virheet: suunnittelu jatkuu ilman jarrua
        return None, type(e).__name__
    if not isinstance(lista, list):
        return None, "ei lista"
    return len(lista), ""


def pr_jarru_kehote(maara):
    """Kehotteen lisays, kun avoimia PR:ia on yli PR_JARRU_RAJA. Muuten tyhja (myos kun maaraa ei saatu)."""
    if not isinstance(maara, int) or isinstance(maara, bool) or maara <= PR_JARRU_RAJA:
        return ""
    return (f"\n\nPR-JARRU (Tonyn paatos A1068): agentti-pohjassa on nyt {maara} avointa PR:aa (raja {PR_JARRU_RAJA}). "
            "Ala ehdota uusia koodi-PR:ia. Ehdota vain tehtavia, jotka yhdistavat paallekkaisia PR:ia, korjaavat tarkastajan "
            "loydoksia, ratkaisevat ristiriitoja tai kirjoittavat sulkemisehdotuksia vanhoista PR:ista. Tehtava ei sulje PR:ia: "
            "sulkeminen on Tonyn paatos.\n")
