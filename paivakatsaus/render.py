"""Paivakatsauksen viestin muodostus: pelkkaa tekstia (ei Markdownia), vain stdlib.

renderoi(tulos, lahteet, kulu, paiva) -> str
  tulos:   llm.kysy():n validoitu sanakirja tai None (silloin varaviesti "Katsaus ilman tiivistysta")
  lahteet: collectors.keraa_kaikki():n tulokset (koodin lukumaarat)
  kulu:    llm.lue_kulu():n sanakirja tai None (Tila-rivi)
  paiva:   datetime.date
Tavoitepituus 900-1400 merkkia; kova katto config.VIESTI_MAX_MERKKEJA. Liian pitka lyhennetaan deterministisesti:
ensin ehdotukset pois (viimeinen ensin), sitten mallin uutta-rivit (viimeinen ensin); 'Ei tietoa: ...' -rivi (max config.EI_TIETOA_MAX) sailyy. Tyhjat osiot jatetaan pois.
"""
import re
from pathlib import Path

import config
import llm

PAIVAT = ("ma", "ti", "ke", "to", "pe", "la", "su")          # kasin
TAVOITE_MIN = 900
TAVOITE_MAX = 1400
UUTTA_RIVEJA_MAX = 3
LAHDE_NIMET = {"ideat": "Ideat", "trendit": "Trendit"}
LAHDE_YKSIKOT = {"ideat": "tiedostoa", "trendit": "kohdetta"}
_MD = re.compile(r"[*`\[\]]")


def otsikko(paiva):
    return f"Paivakatsaus {PAIVAT[paiva.weekday()]} {paiva.day:02d}.{paiva.month:02d}.{paiva.year:04d}"


def kentta(teksti, enintaan):
    """Mallin kentta pelkaksi yhdeksi riviksi: ei HTML:aa, ei URLeja, ei Markdown-merkkeja."""
    s = llm._siisti(str(teksti))                              # HTML ja linkit pois, tyhjat tiivistetty
    s = _MD.sub("", s)                                        # Markdown-merkkien poisto voi synnyttaa linkin (evil[.]test -> evil.test)
    s = llm.neutraloi_linkit(s)                               # -> linkit pois uudelleen poiston JALKEEN
    s = re.sub(r"^#+\s*", "", s)
    s = re.sub(r"(?<!\S)/+(?=\w)", "", s)                     # "/komento" ei saa olla napautettava Telegramissa
    return re.sub(r"\s+", " ", s).strip()[:enintaan]


def lahderivit(lahteet):
    rivit = []
    for t in lahteet or []:
        nimi = t.get("nimi", "")
        etuliite = LAHDE_NIMET.get(nimi, str(nimi).capitalize() or "Lahde")
        yksikko = LAHDE_YKSIKOT.get(nimi, "kohdetta")
        tila = t.get("tila")
        if tila == "ok":
            rivit.append(f"- {etuliite}: {int(t.get('kohdemaara', 0))} {yksikko} (7 pv)")
        elif tila == "tyhja":
            rivit.append(f"- {etuliite}: ei uutta (7 pv)")
        elif tila == "virhe":
            rivit.append(f"- {etuliite}: lukuvirhe")
        else:
            rivit.append(f"- {etuliite}: ei saatavilla")
    return rivit


def tila_rivi(kulu):
    if not kulu:
        return "Tila: kulu ei tiedossa"
    return (f"Tila: kulu paiva {kulu['paiva_usd']:.4f}/{config.KULUKATTO_PAIVA_USD:.2f} USD, "
            f"kk {kulu['kuukausi_usd']:.4f}/{config.KULUKATTO_KUUKAUSI_USD:.2f} USD, "
            f"LLM-kutsuja {kulu['paiva_kutsut']}/{config.MAX_LLM_KUTSUJA_PAIVA}")


def lue_tila(kulu_polku=llm.KULU_POLKU, nyt=None):
    """Kulukirjanpito Tila-riville; None, jos sita ei voi lukea (silloin 'kulu ei tiedossa')."""
    try:
        return llm.lue_kulu(Path(kulu_polku), nyt)
    except llm.LlmVirhe:
        return None


POSTIVAROITUS = "Postilaatikko: ei lukuoikeutta"

VIRHEOHJEET = {
    "llm_vastaus_katkaistu": "mallin vastaus saavutti max_tokens-rajan",
    "llm_aikakatkaisu": "malli ei vastannut ajoissa",
    "llm_vastaus_tyhja": "malli palautti tyhjan vastauksen",
    "llm_vastaus_ei_json": "mallin vastaus ei ollut JSON",
    "llm_skeema": "mallin vastaus ei vastannut skeemaa",
    "llm_yhteys": "yhteys LiteLLM:aan epaonnistui",
    "kirjanpito_rikki": "kulukirjanpito ei luettavissa",
    "collector_virhe": "lahteiden keruu epaonnistui",
    "profiili_virhe": "profiilia ei voitu ladata",
}
_VIRHEKOODI = re.compile(r"[a-z0-9_]{1,60}")


def virherivit(koodit, kaytto=None):
    """Ytimekas virheilmoitus Telegramiin: 'Virhe: <koodit>' + 'Loki: <kiintea tiivistelma>'. Vain kiinteat kentat
    (koodit, tokenit, finish, kesto, http, kulu); ei mallin sisaltoa, ei poikkeusviesteja. Tyhja koodilista -> ''.
    Muut agentit voivat kayttaa samaa muotoa."""
    koodit = [k for k in (koodit or []) if isinstance(k, str) and _VIRHEKOODI.fullmatch(k)]
    if not koodit:
        return ""
    k = kaytto or {}
    osat = []
    if k.get("prompt_tokens") is not None or k.get("completion_tokens") is not None:
        osat.append(f"tokenit={k.get('prompt_tokens', '-')}/{k.get('completion_tokens', '-')}/{config.MAX_TOKENS}")
    if k.get("finish") and re.fullmatch(r"[a-z_]{1,24}", str(k["finish"])):
        osat.append(f"finish={k['finish']}")
    if k.get("http") is not None:
        osat.append(f"http={int(k['http'])}")
    if k.get("kesto_s") is not None:
        osat.append(f"kesto_s={float(k['kesto_s']):.1f}")
    if k.get("usd") is not None:
        osat.append(f"kutsun_kulu_usd={float(k['usd']):.4f}")
    rivit = ["Virhe: " + ", ".join(koodit)]
    ohje = VIRHEOHJEET.get(koodit[0])
    if ohje:
        rivit.append("Syy: " + ohje)
    if osat:
        rivit.append("Loki: " + " ".join(osat))
    return "\n".join(rivit)


def _rakenna(paiva, top3, uutta_mallilta, ehdotukset, lahderivit_, kulu, varaviesti, ei_tietoa="", postivaroitus=False, virhe=""):
    """ehdotukset: lista (numero, teksti)."""
    osat = [otsikko(paiva)]
    if varaviesti:
        osat.append("Katsaus ilman tiivistysta")
    if virhe:
        osat.append(virhe)
    if top3:
        rivit = []
        for i, t in enumerate(top3, start=1):
            rivit.append(f"{i}. {t['asia']}")
            rivit.append(f"   {t['miksi']}")
        osat.append("TOP 3\n" + "\n".join(rivit))
    uutta = list(lahderivit_) + [f"- {u}" for u in uutta_mallilta]
    if uutta:
        osat.append("UUTTA\n" + "\n".join(uutta))
    if ei_tietoa:
        osat.append(f"Ei tietoa: {ei_tietoa}")
    if ehdotukset:
        osat.append("EHDOTUS (/hyvaksy n)\n" + "\n".join(f"{n}. {e}" for n, e in ehdotukset))
    osat.append(tila_rivi(kulu) + ("\n" + POSTIVAROITUS if postivaroitus else ""))
    return "\n\n".join(osat)


def renderoi(tulos, lahteet, kulu, paiva, ehdotukset_numeroin=None, postivaroitus=False, virhe=""):
    """ehdotukset_numeroin: valinnainen lista {"n", "teksti"} (proposals-moduulin todelliset numerot, joihin /hyvaksy n viittaa).
    Jos annettu, se korvaa mallin ehdotukset viestissa; muuten numerointi on 1..k mallin jarjestyksessa.
    virhe: virherivit()-tulos; lisataan otsikon alle (ei lyhennyksen kohteena)."""
    varaviesti = not tulos
    top3, uutta, ehdotukset, ei_tietoa = [], [], [], ""
    if tulos:
        top3 = [{"asia": kentta(t.get("asia", ""), llm.ASIA_MAX), "miksi": kentta(t.get("miksi", ""), llm.MIKSI_MAX)}
                for t in (tulos.get("top3") or [])][:llm.TOP3_LKM]
        top3 = [t for t in top3 if t["asia"]]
        uutta = [u for u in (kentta(x, llm.UUTTA_MAX) for x in (tulos.get("uutta") or [])) if u][:UUTTA_RIVEJA_MAX]
        ehdotukset = [e for e in (kentta(x, llm.EHDOTUS_MAX) for x in (tulos.get("ehdotukset") or [])) if e][:llm.EHDOTUKSIA_MAX]
        ehdotukset = list(enumerate(ehdotukset, start=1))
        ei_tietoa = kentta(tulos.get("ei_tietoa") or "", config.EI_TIETOA_MAX)
    if ehdotukset_numeroin is not None and tulos:
        ehdotukset = [(int(e["n"]), t) for e in ehdotukset_numeroin if (t := kentta(e.get("teksti", ""), llm.EHDOTUS_MAX))][:llm.EHDOTUKSIA_MAX]
    rivit = lahderivit(lahteet)

    def teksti():
        return _rakenna(paiva, top3, uutta, ehdotukset, rivit, kulu, varaviesti, ei_tietoa, postivaroitus, virhe)

    viesti = teksti()
    while len(viesti) > TAVOITE_MAX and ehdotukset:           # 1) ehdotukset pois, viimeinen ensin
        ehdotukset.pop()
        viesti = teksti()
    while len(viesti) > TAVOITE_MAX and uutta:                # 2) sitten mallin uutta-rivit, viimeinen ensin
        uutta.pop()
        viesti = teksti()
    if len(viesti) > config.VIESTI_MAX_MERKKEJA:              # viimeinen turvaverkko: kova katto
        loppu = "\n" + POSTIVAROITUS if postivaroitus else ""
        viesti = viesti[:config.VIESTI_MAX_MERKKEJA - 3 - len(loppu)].rstrip() + "..." + loppu
    return viesti
