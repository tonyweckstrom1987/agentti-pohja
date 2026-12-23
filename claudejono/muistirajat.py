"""muistirajat.py: kaistan muistirajat ja muistirajaan kuolleen ajon tunnistus.

Tausta (23.12.2026): yksi kaistan lapsiprosessi kasvoi 5,5 gigatavuun, kontin muisti loppui ja koko kontti jumittui
noin tunniksi, koska kaistoilla ei ollut omaa rajaa. Raja oli vasta kontin oma muistikatto, ja sen alla ydin yrittaa
ensin vapauttaa muistia kaikilta kontin prosesseilta ennen kuin se lopettaa yhtaan.

Kaksi osaa:
1. laske() ja `python3 -m claudejono.muistirajat ehdota`: tulostaa systemd-asetukset (viipale + kaistan drop-in) kontin
   todellisesta muistista. Ei asenna mitaan. Asennus on Tonyn kasityo README:n osion "Kaistan muistirajat" mukaan.
2. oom_laskuri() ja huomio(): ajuri lukee oman cgroupinsa memory.events-tiedoston ennen ajoa ja sen jalkeen. Jos
   oom_kill-laskuri kasvoi, tulokseen kirjataan selva rivi, ja ajuri jatkaa normaalisti seuraavaan tehtavaan.

Vain vakiokirjasto. Lukee vain /proc- ja /sys/fs/cgroup-tiedostoja; ei kirjoita mihinkaan.
"""
import argparse
import sys
from pathlib import Path

KAISTOJA_MAX = 4
# Kontin muu kaytto (ssh, GitHub-valitys, portti, ajurit, levyvalimuisti): vahintaan tama jaa aina kaistojen ulkopuolelle.
VARA_MT_MIN = 1024
VARA_OSUUS = 0.25
# Yksi kaista saa enintaan taman osuuden kaistojen yhteisesta katosta: yksi karannut prosessi ei vie muiden kaistojen tilaa.
KAISTAN_OSUUS = 0.5
KAISTA_MT_MIN = 1024
# MemoryHigh on hidaste ennen kattoa: ydin alkaa vapauttaa muistia ja jarruttaa prosessia.
HIDASTE_OSUUS = 0.8
TEHTAVIA_MAX = 2048
SIGKILL_KOODIT = (-9, 137)   # subprocess: -9; kuoren tai runuserin kautta: 128 + 9


class MuistiVirhe(Exception):
    pass


def kontin_muisti_mt(meminfo="/proc/meminfo"):
    """MemTotal megatavuina. LXC-kontissa lxcfs nayttaa tassa kontin oman muistikaton, ei isannan muistia."""
    for rivi in Path(meminfo).read_text(encoding="ascii", errors="replace").splitlines():
        if rivi.startswith("MemTotal:"):
            return int(rivi.split()[1]) // 1024
    raise MuistiVirhe("MemTotal puuttuu")


def laske(muisti_mt, kaistoja):
    """Rajat megatavuina. Virhe, jos muisti ei riita edes yhdelle kaistalle: silloin ei ehdoteta mitaan."""
    if not isinstance(kaistoja, int) or not 1 <= kaistoja <= KAISTOJA_MAX:
        raise MuistiVirhe(f"kaistoja pitaa olla 1-{KAISTOJA_MAX}")
    if not isinstance(muisti_mt, int) or muisti_mt < 1:
        raise MuistiVirhe("muisti pitaa antaa megatavuina")
    vara = max(VARA_MT_MIN, int(muisti_mt * VARA_OSUUS))
    yhteinen = muisti_mt - vara
    if yhteinen < KAISTA_MT_MIN:
        raise MuistiVirhe(f"kontin muisti {muisti_mt} Mt ei riita: varan {vara} Mt jalkeen kaistoille jaisi {yhteinen} Mt")
    kaista = yhteinen if kaistoja == 1 else max(KAISTA_MT_MIN, int(yhteinen * KAISTAN_OSUUS))
    kaista = min(kaista, yhteinen)
    return {"muisti_mt": muisti_mt, "kaistoja": kaistoja, "vara_mt": vara, "yhteinen_max_mt": yhteinen,
            "kaista_max_mt": kaista, "kaista_high_mt": int(kaista * HIDASTE_OSUUS), "tasks_max": TEHTAVIA_MAX}


def ehdotus(rajat):
    """Kaksi tiedostoa tekstina: viipale kaikille kaistoille ja drop-in kaistan palvelulle."""
    viipale = (
        "# /etc/systemd/system/claudejono.slice\n"
        "[Unit]\nDescription=Claude-jonon kaistat: yhteinen muistikatto\n\n"
        "[Slice]\n"
        f"MemoryMax={rajat['yhteinen_max_mt']}M\n"
        "MemorySwapMax=0\n"
    )
    dropin = (
        "# /etc/systemd/system/claude-jono@.service.d/muistirajat.conf\n"
        "[Service]\n"
        "Slice=claudejono.slice\n"
        f"MemoryHigh={rajat['kaista_high_mt']}M\n"
        f"MemoryMax={rajat['kaista_max_mt']}M\n"
        "MemorySwapMax=0\n"
        f"TasksMax={rajat['tasks_max']}\n"
        "# continue: ydin lopettaa rajan ylittaneen prosessin, ajuri jaa eloon, kirjaa tuloksen ja jatkaa.\n"
        "OOMPolicy=continue\n"
    )
    return viipale, dropin


def oma_cgroup(proc="/proc/self/cgroup"):
    """cgroup v2 -polku ('0::/polku'). None, jos ei luettavissa tai v1."""
    try:
        for rivi in Path(proc).read_text(encoding="ascii", errors="replace").splitlines():
            if rivi.startswith("0::"):
                return rivi[3:].strip() or "/"
    except OSError:
        return None
    return None


def oom_laskuri(proc="/proc/self/cgroup", juuri="/sys/fs/cgroup"):
    """Oman cgroupin (ja sen lasten) oom_kill-laskuri. None, jos ei luettavissa: silloin huomiota ei tehda eika ajo keskeydy."""
    polku = oma_cgroup(proc)
    if polku is None or ".." in polku.split("/"):
        return None
    try:
        teksti = (Path(juuri) / polku.lstrip("/") / "memory.events").read_text(encoding="ascii", errors="replace")
    except OSError:
        return None
    for rivi in teksti.splitlines():
        osat = rivi.split()
        if len(osat) == 2 and osat[0] == "oom_kill" and osat[1].isdigit():
            return int(osat[1])
    return None


def huomio(ennen, jalkeen, koodi=None):
    """Yksi rivi tulokseen, jos ydin lopetti prosessin muistirajan takia taman ajon aikana. Muuten tyhja.

    Laskuri on varma merkki. Pelkka SIGKILL-paluukoodi ilman laskuria on epavarma (myos aikakatkaisu tai kasin tehty
    pysaytys antaa sen), joten se kirjataan eri sanoin."""
    if isinstance(ennen, int) and isinstance(jalkeen, int) and jalkeen > ennen:
        return (f"MUISTIRAJA: ydin lopetti {jalkeen - ennen} prosessin muistin loppumisen takia taman ajon aikana "
                f"(memory.events oom_kill {ennen} -> {jalkeen}). Tarkista testi, joka kasvattaa muistia rajatta.")
    if koodi in SIGKILL_KOODIT:
        return ("Lapsiprosessi lopetettiin signaalilla SIGKILL (paluukoodi %d). Muistiraja on mahdollinen syy, "
                "mutta oom_kill-laskuri ei ollut luettavissa tai ei kasvanut." % koodi)
    return ""


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m claudejono.muistirajat", description="Ehdottaa kaistan muistirajat. Ei asenna mitaan.")
    ap.add_argument("komento", choices=["ehdota", "laskuri"])
    ap.add_argument("--kaistoja", type=int, default=2)
    ap.add_argument("--muisti-mt", type=int, default=None, help="kontin muisti megatavuina (oletus: /proc/meminfo)")
    a = ap.parse_args(argv)
    if a.komento == "laskuri":
        print(f"cgroup {oma_cgroup()} oom_kill {oom_laskuri()}")
        return 0
    try:
        rajat = laske(a.muisti_mt if a.muisti_mt is not None else kontin_muisti_mt(), a.kaistoja)
    except (MuistiVirhe, OSError) as e:
        print(f"EI EHDOTUSTA: {e}", file=sys.stderr)
        return 1
    print(f"# Kontin muisti {rajat['muisti_mt']} Mt, kaistoja {rajat['kaistoja']}, vara muulle kaytolle {rajat['vara_mt']} Mt")
    print("\n".join(ehdotus(rajat)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
