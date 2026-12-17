"""Punainen V2: este-eskalointi. Agentti pyytaa Tonylta apua jumiutuessaan (vain standardikirjasto).

Tyokalu annetaan silmukalle (punainen.silmukka) sen tyokalusopimuksen muodossa:

    tyokalut = tee_este_tyokalu(hakemisto, ajo_id)   # {"pyyda_apua": {"funktio", "kuvaus", "parametrit",
                                                    #                  "kohdeargumentit": []}}
    kirjaa = pysayta_esteeseen(kirjaa)              # pysayttaa ajon heti esteen kirjauksen jalkeen

pyyda_apua(syy, kysymys, konteksti="") kirjoittaa atomisesti (tmp + fsync + link) tiedoston
<hakemisto>/este-<ajo_id>-<n>.json: {"aikaleima" (UTC), "ajo_id", "n", "syy", "kysymys", "konteksti", "tila": "avoin"}.
Tony vastaa lisaamalla kentan "vastaus" ja vaihtamalla tilaksi "vastattu"; lue_vastaus(polku) lukee sen.

Miksi pysaytys tehdaan kirjaa-kaareella: silmukka nappaa tyokalun nostamat poikkeukset (myos Pysayta)
tavallisina tyokaluvirheina, eli tyokalu ei voi itse pysayttaa ajoa. Silmukan virallinen kill-switch on
kirjaa()-funktion nostama Pysayta. pysayta_esteeseen() valittaa tapahtuman ensin alkuperaiselle kirjaa-
funktiolle ja nostaa sitten Pysayta, kun pyyda_apua on onnistunut ("tulos"-tapahtuma). Silmukka pysahtyy
syylla "pysaytys" ennen seuraavaa mallikutsua, eika malli jatka arvaamalla.

Rajat:
- syy on suljettu luettelo SYYT; muu arvo hylataan (ValueError -> silmukassa tyokaluvirhe).
- Kysymys ja konteksti ovat mallin tuottamaa dataa: ohjausmerkit ja rivinvaihdot korvataan valilyonnilla,
  Authorization-, salasana- ja URL-kayttajatietotyyppiset arvot poistetaan (punainen.ajoloki.suodata) ja
  teksti katkaistaan (MAX_KYSYMYS, MAX_KONTEKSTI). Tyokalujen raakatulosteita ei kirjata: tyokalu ei saa niita.
- Enintaan MAX_AVOIMET avointa estetta per ajo_id (lasketaan levylta, joten raja koskee myos jatkettua ajoa).
  Lukukelvoton estetiedosto lasketaan avoimeksi (fail closed).
- Ei verkkoa eika ilmoituskanavaa: ilmoitus Tonylle (esim. Telegram) on erillinen paatos.
"""
import datetime
import json
import os
import re
import tempfile

from punainen import ajoloki as al
from punainen import silmukka as sl

NIMI = "pyyda_apua"
SYYT = ("paatos", "tunnus", "kasityo", "epaselva_kohde")
MAX_AVOIMET = 3
MAX_KYSYMYS = 500
MAX_KONTEKSTI = 2000
MAX_TIEDOSTO = 64 * 1024
TILA_AVOIN = "avoin"
TILA_VASTATTU = "vastattu"
_TIEDOSTO = re.compile(r"^este-(?P<ajo>[A-Za-z0-9._-]{1,64})-(?P<n>[1-9][0-9]{0,5})\.json$")
_MAX_N = 999999
_VARA = 200  # siivottava lisaosa katkaisurajan yli, jotta rajalla oleva salaisuus tunnistetaan

KUVAUS = ("Pyyda ihmiselta (Tony) apua, kun tarvitset paatoksen, tunnuksen, kasin tehtavan vaiheen tai kohde on "
          "epaselva. Ajo pysahtyy heti ja jatkuu vasta vastauksen jalkeen. Ala arvaa, vaan kayta tata. "
          "syy: " + ", ".join(SYYT) + ". Ala liita tyokalujen raakatulosteita kontekstiin.")
PARAMETRIT = {
    "type": "object",
    "properties": {
        "syy": {"type": "string", "enum": list(SYYT)},
        "kysymys": {"type": "string", "description": "Yksi selkea kysymys Tonylle."},
        "konteksti": {"type": "string", "description": "Lyhyt tiivistelma tilanteesta omin sanoin."},
    },
    "required": ["syy", "kysymys"],
}


def siivoa(teksti, n):
    """Korvaa ohjausmerkit ja rivinvaihdot valilyonnilla, poistaa salaisuustyyppiset arvot ja katkaisee."""
    s = "".join(c if c.isprintable() else " " for c in str(teksti)[:n + _VARA])
    s = re.sub(r" {2,}", " ", s).strip()
    katkaistu = len(s) > n or len(str(teksti)) > n + _VARA
    # suodata ajetaan ennen katkaisua (vara-alueen kanssa), jotta katkaisu ei puolita salaisuutta ohi suodattimen.
    s = al.suodata(s)
    s = "".join(c if c.isprintable() else " " for c in s)[:n]
    return s + "...[katkaistu]" if katkaistu else s


def _nyt():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ajon_esteet(hakemisto, ajo_id):
    """[(n, polku)] taman ajon estetiedostoista numerojarjestyksessa."""
    ulos = []
    for nimi in os.listdir(hakemisto):
        m = _TIEDOSTO.match(nimi)
        if m and m.group("ajo") == ajo_id:
            ulos.append((int(m.group("n")), os.path.join(hakemisto, nimi)))
    return sorted(ulos)


def _lue(polku):
    """Estetiedoston sisalto dictina tai None (puuttuu, liian suuri, rikki)."""
    try:
        with open(polku, "rb") as f:
            raaka = f.read(MAX_TIEDOSTO + 1)
        if len(raaka) > MAX_TIEDOSTO:
            return None
        data = json.loads(raaka.decode("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _on_avoin(polku):
    data = _lue(polku)
    return data is None or data.get("tila") != TILA_VASTATTU


def avoimet(hakemisto, ajo_id):
    """Taman ajon avointen esteiden polut."""
    return [p for _, p in _ajon_esteet(hakemisto, ajo_id) if _on_avoin(p)]


def _kirjoita_atomisesti(hakemisto, ajo_id, sisalto_n):
    """Kirjoittaa tmp-tiedoston, fsyncaa ja linkittaa sen seuraavaan vapaaseen numeroon (ei koskaan ylikirjoita).

    Palauttaa (n, polku). Keskeytynyt kirjoitus jattaa korkeintaan poistetun tmp-tiedoston, ei rikkinaista
    estetiedostoa, koska lopullinen nimi syntyy vasta valmiista tiedostosta.
    """
    olemassa = _ajon_esteet(hakemisto, ajo_id)
    n = (olemassa[-1][0] + 1) if olemassa else 1
    fd, tmp = tempfile.mkstemp(prefix=".este-", suffix=".tmp", dir=hakemisto)
    try:
        while True:
            if n > _MAX_N:
                raise ValueError("estenumerot loppuivat")
            data = sisalto_n(n)
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))
            os.fsync(fd)
            polku = os.path.join(hakemisto, "este-%s-%d.json" % (ajo_id, n))
            try:
                os.link(tmp, polku)
            except FileExistsError:
                n += 1
                continue
            return n, polku
    finally:
        os.close(fd)
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def tee_este_tyokalu(hakemisto, ajo_id, kello=_nyt, max_avoimet=MAX_AVOIMET):
    """Palauttaa {"pyyda_apua": {...}} silmukan tyokalusopimuksen muodossa."""
    if not isinstance(ajo_id, str) or not al.AJO_ID.match(ajo_id):
        raise ValueError("ajo_id: 1-64 merkkia [A-Za-z0-9._-]")
    if not isinstance(hakemisto, str) or not os.path.isdir(hakemisto):
        raise ValueError("hakemisto ei ole olemassa")
    if isinstance(max_avoimet, bool) or not isinstance(max_avoimet, int) or max_avoimet < 1:
        raise ValueError("max_avoimet: positiivinen kokonaisluku")

    def pyyda_apua(syy, kysymys, konteksti=""):
        if syy not in SYYT:
            raise ValueError("tuntematon syy")
        if not isinstance(kysymys, str) or not kysymys.strip():
            raise ValueError("kysymys puuttuu")
        if not isinstance(konteksti, str):
            raise ValueError("konteksti ei ole teksti")
        if len(avoimet(hakemisto, ajo_id)) >= max_avoimet:
            raise ValueError("liikaa avoimia esteita")
        aikaleima = kello()
        k = siivoa(kysymys, MAX_KYSYMYS)
        ko = siivoa(konteksti, MAX_KONTEKSTI)
        n, polku = _kirjoita_atomisesti(hakemisto, ajo_id, lambda n: {
            "aikaleima": aikaleima, "ajo_id": ajo_id, "n": n, "syy": syy,
            "kysymys": k, "konteksti": ko, "tila": TILA_AVOIN})
        return "este kirjattu: %s. Ajo pysahtyy ja odottaa vastausta." % os.path.basename(polku)

    return {NIMI: {"funktio": pyyda_apua, "kuvaus": KUVAUS, "parametrit": PARAMETRIT, "kohdeargumentit": []}}


def pysayta_esteeseen(kirjaa, nimi=NIMI):
    """Kaari silmukan kirjaa()-funktiolle: onnistuneen esteen jalkeen nostetaan Pysayta (kill-switch).

    Alkuperainen kirjaa kutsutaan aina ensin, joten sen omat tarkistukset ja poikkeukset sailyvat.
    """
    def kaari(tapahtuma):
        kirjaa(tapahtuma)
        if isinstance(tapahtuma, dict) and tapahtuma.get("tapahtuma") == "tulos" and tapahtuma.get("tyokalu") == nimi:
            raise sl.Pysayta()
    return kaari


def lue_vastaus(polku):
    """Tonyn vastaus tekstina, jos tila on "vastattu" ja vastaus on ei-tyhja teksti. Muuten None."""
    data = _lue(polku)
    if not data or data.get("tila") != TILA_VASTATTU:
        return None
    vastaus = data.get("vastaus")
    if not isinstance(vastaus, str) or not vastaus.strip():
        return None
    return vastaus
