"""paivakatsaus: vakiot ja asetusten luku. Vain stdlib.

KOODI ON LAKI: kulukatot, mallit ja polkurajaukset alla ovat saantoja. Niita ei muuteta, kierretaan tai ohiteta
ilman Tonyn nimenomaista lupaa samassa keskustelussa (ks. /opt/agentscope/CLAUDE.md). tests/test_config.py
vartioi arvoja.

Salaisuuksia ei ole koodissa: Telegram-tunnukset, polut ja LLM-avain luetaan VAIN ymparistomuuttujista
(systemd EnvironmentFile tai shell). Arvoja ei tulosteta eika kirjata; virheessa nimetaan vain muuttujat.
"""
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# --- LAIT: rahasaannot ---
KULUKATTO_PAIVA_USD = 0.05          # paivakatto yhteensa
KULUKATTO_KUUKAUSI_USD = 2.00       # kuukausikatto yhteensa
MAX_LLM_KUTSUJA_PAIVA = 3           # LLM-kutsujen enimmaismaara paivassa
MAX_TOKENS = 5000                   # max_tokens per kutsu (3000 -> 5000 20.10.2026: finish=length, ks. Tonyn lupa)
LLM_MALLI = "haiku"                # ainoa sallittu malli (LiteLLM-alias -> claude-haiku-5.5; mallivertailu 18.10.2026)

# --- LAIT: viesti ---
VIESTI_MAX_MERKKEJA = 2000          # Telegram-viestin katto
EI_TIETOA_MAX = 200                 # mallin valinnainen ei_tietoa-kentta (EN TIEDA -tulos), merkkia siivouksen jalkeen

# --- LAIT: paiva ---
# Kaikki "paiva"-laskenta (lukko, kulukirjanpito, kutsuraja, ehdotukset, ikkunat) kayttaa TATA aikavyohykettta
# jarjestelman aikavyohykkeesta (TZ, /etc/localtime) riippumatta. Muutos vaatii Tonyn luvan.
PAIVA_TZ = "Europe/Helsinki"


def paiva(nyt=None):
    """Nykyinen kalenteripaiva (datetime.date) PAIVA_TZ-aikavyohykkeella. nyt: aikavyohykkeellinen datetime (oletus: nyt).
    Naivi datetime hylataan (ValueError), koska sen tulkinta riippuisi jarjestelman aikavyohykkeesta."""
    if nyt is None:
        nyt = datetime.now(timezone.utc)
    if nyt.tzinfo is None or nyt.utcoffset() is None:
        raise ValueError("nyt pitaa olla aikavyohykkeellinen datetime")
    return nyt.astimezone(ZoneInfo(PAIVA_TZ)).date()


# --- LAIT: tiedostopolut ---
# Agentti saa lukea vain naiden hakemistojen sisalta (PROFIILI_POLKU:n pitaa osua johonkin). Lista on tarkoituksella
# kovakoodattu: uuden polun lisaaminen on saannon muutos ja vaatii Tonyn luvan.
SALLITUT_POLUT = [
    "/opt/agentscope/trendit/out",
    "/opt/agentscope/ideat",
    "/opt/agentscope/paivakatsaus/ehdotukset",
    "/opt/agentscope/paivakatsaus/profiili",
]

# Postilaatikko (ehdotusten sisaanotto toisesta agentista): VAIN LUKU. Oma lista, koska SALLITUT_POLUT-listan polkuihin
# paivakatsaus myos kirjoittaa (ehdotukset/); postilaatikkoon ei koskaan kirjoiteta, ei poisteta eika muuteta mitaan.
# PAIVAKATSAUS_POSTI voi ylikirjoittaa polun, mutta vain SALLITUT_LUKUPOLUT-listan sisalle (muuten postia ei lueta).
POSTILAATIKKO = "/var/lib/agentti/ehdotus-posti"
POSTI_ENV = "PAIVAKATSAUS_POSTI"
SALLITUT_LUKUPOLUT = [POSTILAATIKKO]
POSTI_TIEDOSTOJA_MAX = 5            # enintaan nain monta kelvollista tiedostoa per ajo
POSTI_KOKO_MAX = 1024               # tavua per tiedosto
POSTI_IKA_MAX_PAIVIA = 3            # nimen paivamaara enintaan nain vanha
POSTI_SKANNAUS_MAX = 200            # enintaan nain monta nimeltaan kelvollista tiedostoa tutkitaan (suojaa tulvalta)

DIR = Path(__file__).resolve().parent
LOKI = DIR / "paivakatsaus.log"
ARKISTO = DIR / "arkisto"
EHDOTUKSET = DIR / "ehdotukset"

AJATTELU_POIS_ENV = "PAIVAKATSAUS_AJATTELU_POIS"      # valinnainen: 1/true/yes/on = mallin ajattelu pois; oletus (puuttuu) = ennallaan
_TOSI, _EPATOSI = ("1", "true", "yes", "on"), ("", "0", "false", "no", "off")

ENV_PAKOLLISET = ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "PROFIILI_POLKU", "LLM_BASE_URL", "LLM_API_KEY")


def polku_lukuun_sallittu(polku):
    """True, jos polku (symlinkit ratkaistuna) on SALLITUT_LUKUPOLUT-hakemiston sisalla. Vain lukemiseen."""
    try:
        p = Path(polku).resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    for sallittu in SALLITUT_LUKUPOLUT:
        s = Path(sallittu).resolve()
        if p == s or s in p.parents:
            return True
    return False


def posti_polku(env=None):
    """Postilaatikon polku: PAIVAKATSAUS_POSTI (jos asetettu ja sallittu) tai POSTILAATIKKO. Ei sallittu -> None (postia ei lueta)."""
    env = os.environ if env is None else env
    arvo = (env.get(POSTI_ENV) or "").strip() or POSTILAATIKKO
    return Path(arvo) if polku_lukuun_sallittu(arvo) else None


class AsetusVirhe(Exception):
    """Asetus puuttuu tai on virheellinen. Viesti nimeaa vain muuttujat, ei arvoja."""


def polku_sallittu(polku):
    """True, jos polku (symlinkit ratkaistuna) on jonkin SALLITUT_POLUT-hakemiston sisalla."""
    try:
        p = Path(polku).resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    for sallittu in SALLITUT_POLUT:
        s = Path(sallittu).resolve()
        if p == s or s in p.parents:
            return True
    return False


@dataclass(frozen=True)
class Asetukset:
    telegram_token: str = field(repr=False)
    telegram_chat_id: str = field(repr=False)
    profiili_polku: Path
    llm_base_url: str = field(repr=False)
    llm_api_key: str = field(repr=False)
    ajattelu_pois: bool = False                 # True: pyynnon runkoon "reasoning": {"enabled": false}; ei vaikuta rajoihin


def lue_asetukset(env=None):
    """Lukee asetukset ymparistomuuttujista. Puuttuva muuttuja -> AsetusVirhe (vain nimet, ei arvoja)."""
    env = os.environ if env is None else env
    puuttuvat = [n for n in ENV_PAKOLLISET if not (env.get(n) or "").strip()]
    if puuttuvat:
        raise AsetusVirhe("Puuttuvat ymparistomuuttujat: " + ", ".join(puuttuvat))
    arvot = {n: env[n].strip() for n in ENV_PAKOLLISET}
    if not arvot["LLM_BASE_URL"].startswith(("http://", "https://")):
        raise AsetusVirhe("LLM_BASE_URL:n pitaa alkaa http:// tai https://")
    if not polku_sallittu(arvot["PROFIILI_POLKU"]):
        raise AsetusVirhe("PROFIILI_POLKU ei ole SALLITUT_POLUT-listalla (config.py); listan muutos vaatii Tonyn luvan")
    valinta = (env.get(AJATTELU_POIS_ENV) or "").strip().lower()
    if valinta not in _TOSI + _EPATOSI:
        raise AsetusVirhe(AJATTELU_POIS_ENV + " on virheellinen (sallitut: 1/true/yes/on tai 0/false/no/off)")
    return Asetukset(
        telegram_token=arvot["TELEGRAM_TOKEN"],
        telegram_chat_id=arvot["TELEGRAM_CHAT_ID"],
        profiili_polku=Path(arvot["PROFIILI_POLKU"]).resolve(),
        llm_base_url=arvot["LLM_BASE_URL"].rstrip("/"),
        llm_api_key=arvot["LLM_API_KEY"],
        ajattelu_pois=valinta in _TOSI,
    )
