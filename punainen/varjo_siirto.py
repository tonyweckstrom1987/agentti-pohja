"""Punainen -> Varjo: yksisuuntainen tyokalusiirron portti (stdlib).

Kompassin saanto (A1286/A1290, suunnitelma tietoturva-agentti luku 12): todistetusti hyvat tyokalut
kulkevat VAIN Punaiselta Varjolle tiedostolistana ja tiivisteina. Muisti-, tulos- tai ajolokidataa ei
siirry kumpaankaan suuntaan. Tama moduuli toteuttaa saannon koodina:

  luettelo <lahde> [--ulos TIEDOSTO]
      Kay lahdehakemiston lapi ja tulostaa JSON-luettelon (suhteellinen polku, koko, sha256).
      Kieltaytyy (paluukoodi 2) ja listaa syyt, jos lahteessa on symlinkki, polku osoittaa lahteen
      ulkopuolelle, tiedosto ylittaa kokorajan (MAX_TIEDOSTO / MAX_YHTEENSA), nimi tai paate viittaa
      dataan (DATA_PAATTEET, DATA_SANAT), tiedosto on piilotiedosto, kovalinkki tai ei tavallinen tiedosto.
  tarkista <kohde> <luettelo.json>
      Vertaa kohdehakemistoa luetteloon. Ylimaarainen, puuttuva tai muuttunut tiedosto (tai symlinkki
      kohteessa) antaa paluukoodin 1. Virheellinen luettelo antaa paluukoodin 2.

Suunta on kiintea, eika sita voi vaihtaa valitsimella. Moduuli EI kirjoita lahteeseen (--ulos lahteen
sisaan hylataan), ei kopioi mitaan eika tee verkkokutsuja. Kopioinnin tekee Tony luettelon perusteella.
Virheista tulostetaan vain tyypin nimi.

Paluukoodit: 0 = kunnossa, 1 = kohde poikkeaa luettelosta, 2 = kieltaytyminen tai virhe.

Kaytto:
  python3 -m punainen.varjo_siirto luettelo /srv/punainen/tyokalut/porttiskanneri --ulos /tmp/porttiskanneri.json
  # Tony kopioi luettelon tiedostot Varjolle, sitten:
  python3 -m punainen.varjo_siirto tarkista /srv/varjo/tyokalut/porttiskanneri /tmp/porttiskanneri.json
"""
import argparse
import hashlib
import json
import os
import stat
import sys

SUUNTA = "punainen->varjo"          # kiintea: ei valitsinta eika ymparistomuuttujaa
VERSIO = 1
MAX_TIEDOSTO = 1024 * 1024          # 1 Mt / tiedosto
MAX_YHTEENSA = 20 * 1024 * 1024     # 20 Mt yhteensa
MAX_TIEDOSTOJA = 2000
MAX_LUETTELO = 2 * 1024 * 1024      # luettelotiedoston koko tarkistettaessa
LOHKO = 64 * 1024

# Dataan viittaavat paatteet (pienilla kirjaimilla). Myos kaannetty valimuisti hylataan: se ei ole katselmoitavaa koodia.
DATA_PAATTEET = (".jsonl", ".ndjson", ".log", ".db", ".sqlite", ".sqlite3", ".db-journal", ".db-wal",
                 ".pcap", ".pcapng", ".har", ".env", ".pem", ".key", ".pyc", ".pyo")
# Dataan tai salaisuuksiin viittaavat sanat missa tahansa polun osassa (osamerkkijono, pienilla kirjaimilla).
DATA_SANAT = ("muisti", "tulokset", "ajoloki", "istunto", "__pycache__", "token", "salaisuus", "secret")


class Kieltaytyminen(Exception):
    """Odotettu kieltaytyminen; viestit eivat sisalla tiedostojen sisaltoa."""

    def __init__(self, syyt):
        super().__init__("%d syyta" % len(syyt))
        self.syyt = list(syyt)


def _sisalla(polku, kansio):
    return polku == kansio or polku.startswith(kansio.rstrip(os.sep) + os.sep)


def _data_syy(suhteellinen):
    """Palauttaa syyn, jos polku (suhteellinen, '/'-erotin) on piilotiedosto tai viittaa dataan, muuten None."""
    osat = suhteellinen.split("/")
    for osa in osat:
        if osa.startswith("."):
            return "piilotiedosto tai -hakemisto"
        pieni = osa.lower()
        for sana in DATA_SANAT:
            if sana in pieni:
                return "nimi viittaa dataan (%s)" % sana
    pieni = osat[-1].lower()
    for paate in DATA_PAATTEET:
        if pieni.endswith(paate):
            return "paate viittaa dataan (%s)" % paate
    return None


def _juuri(hakemisto):
    """Hakemiston todellinen polku. Itse annettu polku ei saa olla symlinkki."""
    if os.path.islink(hakemisto.rstrip(os.sep) or hakemisto):
        raise Kieltaytyminen(["%s: hakemisto on symlinkki" % hakemisto])
    if not os.path.isdir(hakemisto):
        raise Kieltaytyminen(["%s: ei ole hakemisto" % hakemisto])
    return os.path.realpath(hakemisto)


def _tiiviste(polku, raja):
    """sha256 ja koko. Avataan ilman symlinkin seuraamista; ylisuuri tiedosto keskeytetaan rajalla."""
    fd = os.open(polku, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise Kieltaytyminen(["ei tavallinen tiedosto"])
        h = hashlib.sha256()
        koko = 0
        while True:
            lohko = f.read(LOHKO)
            if not lohko:
                break
            koko += len(lohko)
            if koko > raja:
                return None, koko
            h.update(lohko)
    return h.hexdigest(), koko


def _kay_lapi(juuri):
    """Generaattori: (suhteellinen polku, absoluuttinen polku, lstat, onko_hakemisto) ilman symlinkkien seuraamista."""
    for kansio, hakemistot, tiedostot in os.walk(juuri, followlinks=False):
        hakemistot.sort()
        for nimi in hakemistot + sorted(tiedostot):
            abs_polku = os.path.join(kansio, nimi)
            suht = os.path.relpath(abs_polku, juuri).replace(os.sep, "/")
            yield suht, abs_polku, os.lstat(abs_polku), nimi in hakemistot


def luettelo(lahde):
    """Palauttaa luettelon (dict). Heittaa Kieltaytyminen-poikkeuksen, jossa on kaikki loydetyt syyt."""
    juuri = _juuri(lahde)
    syyt, tiedostot, yhteensa = [], [], 0
    for suht, abs_polku, st, on_hakemisto in _kay_lapi(juuri):
        if stat.S_ISLNK(st.st_mode):
            kohde = os.path.realpath(abs_polku)
            if not _sisalla(kohde, juuri):
                syyt.append("%s: symlinkki osoittaa lahteen ulkopuolelle" % suht)
            else:
                syyt.append("%s: symlinkki" % suht)
            continue
        if not _sisalla(os.path.realpath(abs_polku), juuri):
            syyt.append("%s: polku osoittaa lahteen ulkopuolelle" % suht)
            continue
        data = _data_syy(suht)
        if data:
            syyt.append("%s: %s" % (suht, data))
            continue
        if on_hakemisto:
            continue
        if not stat.S_ISREG(st.st_mode):
            syyt.append("%s: ei tavallinen tiedosto" % suht)
            continue
        if st.st_nlink > 1:
            syyt.append("%s: kovalinkki (sisalto voi olla lahteen ulkopuolelta)" % suht)
            continue
        if st.st_size > MAX_TIEDOSTO:
            syyt.append("%s: yli kokorajan (%d > %d tavua)" % (suht, st.st_size, MAX_TIEDOSTO))
            continue
        try:
            sha, koko = _tiiviste(abs_polku, MAX_TIEDOSTO)
        except Kieltaytyminen:
            syyt.append("%s: ei tavallinen tiedosto" % suht)
            continue
        except OSError as e:
            syyt.append("%s: lukuvirhe (%s)" % (suht, type(e).__name__))
            continue
        if sha is None:
            syyt.append("%s: yli kokorajan (> %d tavua)" % (suht, MAX_TIEDOSTO))
            continue
        yhteensa += koko
        tiedostot.append({"polku": suht, "koko": koko, "sha256": sha})
    if yhteensa > MAX_YHTEENSA:
        syyt.append("yhteensa yli kokorajan (%d > %d tavua)" % (yhteensa, MAX_YHTEENSA))
    if len(tiedostot) > MAX_TIEDOSTOJA:
        syyt.append("liikaa tiedostoja (%d > %d)" % (len(tiedostot), MAX_TIEDOSTOJA))
    if not tiedostot and not syyt:
        syyt.append("lahteessa ei ole tiedostoja")
    if syyt:
        raise Kieltaytyminen(syyt)
    return {"versio": VERSIO, "suunta": SUUNTA, "tiedostoja": len(tiedostot), "yhteensa": yhteensa,
            "tiedostot": tiedostot}


def _tarkista_polku(polku):
    if not isinstance(polku, str) or not polku or "\x00" in polku or "\\" in polku:
        return "virheellinen polku"
    if polku.startswith("/") or any(osa in ("", ".", "..") for osa in polku.split("/")):
        return "polku osoittaa luettelon juuren ulkopuolelle"
    return _data_syy(polku)


def lue_luettelo(polku):
    """Lukee ja validoi luettelon. Virheellinen luettelo -> Kieltaytyminen."""
    if os.path.islink(polku):
        raise Kieltaytyminen(["luettelo on symlinkki"])
    with open(polku, "rb") as f:
        raaka = f.read(MAX_LUETTELO + 1)
    if len(raaka) > MAX_LUETTELO:
        raise Kieltaytyminen(["luettelo on liian suuri"])
    try:
        data = json.loads(raaka.decode("utf-8"))
    except ValueError as e:
        raise Kieltaytyminen(["luettelo ei ole JSONia (%s)" % type(e).__name__]) from None
    if not isinstance(data, dict) or data.get("versio") != VERSIO or data.get("suunta") != SUUNTA:
        raise Kieltaytyminen(["luettelon versio tai suunta ei kelpaa"])
    rivit = data.get("tiedostot")
    if not isinstance(rivit, list) or len(rivit) > MAX_TIEDOSTOJA:
        raise Kieltaytyminen(["luettelon tiedostolista ei kelpaa"])
    syyt, tulos = [], {}
    for rivi in rivit:
        if not isinstance(rivi, dict):
            syyt.append("luettelorivi ei ole olio")
            continue
        p = rivi.get("polku")
        syy = _tarkista_polku(p)
        if syy:
            syyt.append("%s: %s" % (p if isinstance(p, str) and len(p) < 300 else "?", syy))
            continue
        koko, sha = rivi.get("koko"), rivi.get("sha256")
        if (not isinstance(koko, int) or isinstance(koko, bool) or not 0 <= koko <= MAX_TIEDOSTO
                or not isinstance(sha, str) or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha)):
            syyt.append("%s: koko tai sha256 ei kelpaa" % p)
            continue
        if p in tulos:
            syyt.append("%s: polku toistuu" % p)
            continue
        tulos[p] = (koko, sha)
    if syyt:
        raise Kieltaytyminen(syyt)
    return tulos


def tarkista(kohde, luettelo_polku):
    """Palauttaa listan poikkeamista (tyhja = kohde vastaa luetteloa)."""
    odotettu = lue_luettelo(luettelo_polku)
    juuri = _juuri(kohde)
    poikkeamat, nahty = [], set()
    for suht, abs_polku, st, on_hakemisto in _kay_lapi(juuri):
        if stat.S_ISLNK(st.st_mode):
            poikkeamat.append("SYMLINKKI %s" % suht)
            continue
        if on_hakemisto:
            continue
        if suht not in odotettu:
            poikkeamat.append("YLIMAARAINEN %s" % suht)
            continue
        nahty.add(suht)
        koko, sha = odotettu[suht]
        if not stat.S_ISREG(st.st_mode) or st.st_size != koko:
            poikkeamat.append("MUUTTUNUT %s" % suht)
            continue
        try:
            oikea, _ = _tiiviste(abs_polku, MAX_TIEDOSTO)
        except (Kieltaytyminen, OSError):
            oikea = None
        if oikea != sha:
            poikkeamat.append("MUUTTUNUT %s" % suht)
    for p in sorted(set(odotettu) - nahty):
        poikkeamat.append("PUUTTUU %s" % p)
    return poikkeamat


def _kirjoita_ulos(polku, lahde_juuri, teksti):
    kansio = os.path.realpath(os.path.dirname(os.path.abspath(polku)))
    if _sisalla(os.path.join(kansio, os.path.basename(polku)), lahde_juuri) or _sisalla(kansio, lahde_juuri):
        raise Kieltaytyminen(["--ulos osoittaa lahteeseen (lahteeseen ei kirjoiteta)"])
    fd = os.open(polku, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(teksti)


def _jasennin():
    p = argparse.ArgumentParser(prog="python3 -m punainen.varjo_siirto",
                                description="Punainen -> Varjo: tyokalun tiedostoluettelo ja sen tarkistus (yksisuuntainen).")
    ali = p.add_subparsers(dest="komento", required=True)
    l = ali.add_parser("luettelo", help="kirjoita lahteen JSON-luettelo (polku, koko, sha256)")
    l.add_argument("lahde")
    l.add_argument("--ulos", help="kirjoita luettelo tiedostoon (ei lahteen sisaan); oletus stdout")
    t = ali.add_parser("tarkista", help="vertaa kohdetta luetteloon")
    t.add_argument("kohde")
    t.add_argument("luettelo")
    return p


def main(argv=None):
    args = _jasennin().parse_args(argv)
    try:
        if args.komento == "luettelo":
            tulos = luettelo(args.lahde)
            teksti = json.dumps(tulos, ensure_ascii=True, indent=2, sort_keys=True) + "\n"
            if args.ulos:
                _kirjoita_ulos(args.ulos, os.path.realpath(args.lahde), teksti)
                print("OK luettelo: %d tiedostoa, %d tavua -> %s" % (tulos["tiedostoja"], tulos["yhteensa"], args.ulos))
            else:
                sys.stdout.write(teksti)
            return 0
        poikkeamat = tarkista(args.kohde, args.luettelo)
        for rivi in poikkeamat:
            print(rivi)
        if poikkeamat:
            print("POIKKEAA: %d poikkeamaa" % len(poikkeamat))
            return 1
        print("OK kohde vastaa luetteloa")
        return 0
    except Kieltaytyminen as k:
        for syy in k.syyt:
            print("HYLATTY: %s" % syy, file=sys.stderr)
        print("HYLATTY: %d syyta" % len(k.syyt), file=sys.stderr)
        return 2
    except Exception as e:  # fail closed, vain tyypin nimi
        print("VIRHE: %s" % type(e).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
