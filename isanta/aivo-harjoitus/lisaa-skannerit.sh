#!/bin/bash
# Lisaa tietoturvaskannerit JO OLEMASSA olevaan ajokonttiin (CT128), kayttaen samaa
# asennusikkuna-koneistoa kuin luo-ajokontti.sh. Taustaa: luo-ajokontti.sh asensi konttiin
# nmap+ffuf ja sulki asennusikkunan (ei internetia). Tama skripti avaa ikkunan hetkeksi
# uudelleen samalla nft-joukolla (asennus), asentaa lisaskannerit Debianin pakettivarastosta,
# sulkee ikkunan ja TODENTAA eristyksen uudelleen. Ennen asennusta otetaan snapshot (peruutuspiste).
#
# Kaytto: bash lisaa-skannerit.sh [--asetukset TIEDOSTO] --ajo CT --kuiva|--aja
# Asetukset (oletus $AIVO_KONTIT_DIR/asetukset): AJOSILTA AJO_IP NIMIPALVELIN INTERNET_TESTI.
#   Valinnaiset: NFT_TAULU (aivo_ajoverkko), NFT_ASENNUS (asennus), SKANNERIT, IKKUNA (1h), SNAP.
# SKANNERIT: Debianin apt-paketteja (oletus "nikto sqlmap"). HUOM: ZAP (OWASP ZAP) EI ole
#   Debianin paketti, joten sita ei asenneta tasta -> erillinen laajempi ikkuna + Java (ks. LUEMINUT).
# Rajat: ei kayttaja- eika verkkomuutoksia, vain paketit. Edellyttaa: luo-ajoverkko.sh + luo-ajokontti.sh ajettu.
#   Ajaa VAIN olemassa olevaan konttiin (tarkista_olemassa), ei luo uutta.
set -euo pipefail
. "$(dirname "$0")/yhteiset.sh"

CT=""; TILA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --ajo) CT=${2:-}; shift 2 ;;
    --kuiva|--aja) TILA=$1; shift ;;
    --asetukset) ASETUKSET=${2:-}; [ -n "$ASETUKSET" ] || parametrivirhe "--asetukset vaatii tiedoston"; shift 2 ;;
    *) echo "tuntematon: $1"; exit 2 ;;
  esac
done
[ -n "$CT" ] || parametrivirhe "anna --ajo CT (esim. --ajo 128)"
lue_asetukset
tarkista_ct_numero "$CT"
: "${AJOSILTA:?AJOSILTA puuttuu}" "${AJO_IP:?AJO_IP puuttuu}"
[[ $AJO_IP =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]] || { echo "AJO_IP muotoa a.b.c.d/nn"; exit 2; }
IP=${AJO_IP%/*}
# NIMIPALVELIN ja INTERNET_TESTI samoin kuin luo-ajokontti.sh: ilman niita ei ajeta.
vaadi_osoite NIMIPALVELIN
vaadi_osoite INTERNET_TESTI
IKKUNA=${IKKUNA:-1h}
SKANNERIT=${SKANNERIT:-nikto sqlmap}
SNAP=${SNAP:-ennen-skannerit-$(date +%Y%m%d-%H%M%S)}

aloita lisaa-skannerit

# -- tarkistusfunktiot (samat rivit: lisaa-skannerit.sh ja lisaa-zap.sh)
# Kolme lopputulosta: loytyi, ei loytynyt, tarkistus ei onnistunut. Vain "ei loytynyt" kelpaa.
# Tulos luetaan kontin tulostamasta sanasta, koska pct exec voi epaonnistua samalla
# paluukoodilla 1, jolla komento kertoo "ei loytynyt".
vaadi_ei_ohjelmaa() {  # CT OHJELMA...
  local id=$1 tulos; shift
  tulos=$(pct exec "$id" -- sh -c '
    for o in "$@"; do
      if command -v "$o" >/dev/null 2>&1; then echo "LOYTYI $o"; exit 0; fi
    done
    echo EI-LOYTYNYT' sh "$@") || virhe "ohjelmatarkistus ei onnistunut CT$id:ssa ($*): tulosta ei tiedeta"
  case "$tulos" in
    EI-LOYTYNYT) return 0 ;;
    "LOYTYI "*) virhe "kontissa CT$id on kielletty ohjelma: ${tulos#LOYTYI }" ;;
    *) virhe "ohjelmatarkistus ei onnistunut CT$id:ssa ($*): odottamaton tuloste" ;;
  esac
}
# Ajoverkon nft-saannot pudottavat paketit, joten estetty yhteys nakyy aikakatkaisuna (124) tai
# puuttuvana reittina. Muu virhe (myos "refused" = joku vastasi) ei todista eristysta.
vaadi_ei_yhteytta() {  # CT OSOITE PORTTI
  local id=$1 tulos
  tulos=$(pct exec "$id" -- sh -c '
    rc=0
    v=$(LC_ALL=C timeout 7 bash -c "exec 3<>/dev/tcp/\$0/\$1" "$1" "$2" 2>&1) || rc=$?
    case "$rc:$v" in
      0:*) echo AUKI ;;
      124:*|1:*"Network is unreachable"*|1:*"No route to host"*|1:*"Connection timed out"*) echo ESTETTY ;;
      *) echo "EPASELVA rc=$rc $v" ;;
    esac' sh "$2" "$3") || virhe "verkkokoe ei onnistunut CT$id:ssa: eristysta ei todennettu"
  case "$tulos" in
    ESTETTY) return 0 ;;
    AUKI) virhe "internet auki ikkunan jalkeen" ;;
    *) virhe "verkkokoe ei onnistunut CT$id:ssa: eristysta ei todennettu ($tulos)" ;;
  esac
}

# Asennusikkuna avataan nft-joukkoon $NFT_ASENNUS ja suljetaan aina lopuksi (myos virheessa).
# Paluu 1 = ikkuna on auki tai sen tilaa ei tiedeta; IKKUNA_AUKI jaa paalle, joten trap yrittaa uudelleen.
IKKUNA_AUKI=""
sulje_ikkuna() {
  local lista re="(^|[^0-9.])${IP//./\\.}([^0-9.]|\$)"
  [ -n "$IKKUNA_AUKI" ] || return 0
  if [ -n "$KUIVA" ]; then
    echo "KUIVA + nft delete element inet $NFT_TAULU $NFT_ASENNUS { $IP }"
  elif nft delete element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $IP }"; then
    echo "OK asennusikkuna suljettu"
  elif ! lista=$(nft list set inet "$NFT_TAULU" "$NFT_ASENNUS") || [[ $lista != *"set $NFT_ASENNUS "* ]]; then
    echo "VIRHE: asennusikkunan poisto ei onnistunut eika joukkoa voi lukea: ikkuna voi olla auki ($IKKUNA avaamisesta)"
    echo "Sulje kasin: nft delete element inet $NFT_TAULU $NFT_ASENNUS { $IP }"
    return 1
  elif [[ $lista =~ $re ]]; then
    echo "VIRHE: asennusikkunan poisto ei onnistunut: ikkuna on auki osoitteelle $IP ($IKKUNA avaamisesta)"
    echo "Sulje kasin: nft delete element inet $NFT_TAULU $NFT_ASENNUS { $IP }"
    return 1
  else
    echo "OK asennusikkuna ei ole auki (osoite $IP ei ole joukossa, ikkuna vanhentunut)"
  fi
  IKKUNA_AUKI=""
}
SNAP_OTETTU=""
lopetus() {
  local r=$1
  if ! sulje_ikkuna && [ "$r" = 0 ]; then r=1; fi
  if [ "$r" != 0 ] && [ -n "$SNAP_OTETTU" ]; then
    echo "HUOM: ajo keskeytyi (rc=$r), eristysta ei valttamatta todennettu. Peruutus tarvittaessa: pct rollback $CT $SNAP"
  fi
  lopeta_loki
  exit "$r"
}
trap 'lopetus $?' EXIT
# Signaali muutetaan virhekoodiksi, jotta lopetus ei nae koodia 0.
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
# -- tarkistusfunktiot loppu

echo "== 1 tarkistukset (vain luku)"
tarkista_olemassa "$CT"
tarkista_lukko "$CT"
tarkista_config "$CT" "$AJOSILTA"
tarkista_nft
if voi_tarkistaa "joukko $NFT_ASENNUS"; then
  nft list set inet "$NFT_TAULU" "$NFT_ASENNUS" >/dev/null 2>&1 \
    || virhe "joukkoa $NFT_ASENNUS ei ole taulussa $NFT_TAULU"
  echo "OK joukko $NFT_ASENNUS"
  # Taulun pitaa sallia juuri tama nimipalvelin, muuten apt-get update kaatuu ikkunassa.
  grep -qE "ip daddr ${NIMIPALVELIN//./\\.} udp dport 53 " <<<"$(nft list table inet "$NFT_TAULU")" \
    || virhe "taulu $NFT_TAULU ei salli nimipalvelinta $NIMIPALVELIN:53 - NIMIPALVELIN eri kuin luo-ajoverkko.sh:n ajossa"
  echo "OK taulu sallii nimipalvelimen $NIMIPALVELIN:53"
fi

echo "== 2 snapshot (peruutuspiste)"
if voi_tarkistaa "snapshot $SNAP"; then
  snapshot_on "$CT" "$SNAP" && virhe "snapshot $SNAP on jo olemassa"
fi
aja pct snapshot "$CT" "$SNAP" --description "ennen skannerien asennusta (lisaa-skannerit.sh)"
[ -n "$KUIVA" ] || SNAP_OTETTU=1

echo "== 3 kontti kaynnissa"
if voi_tarkistaa "CT$CT tila"; then
  if ! pct status "$CT" | grep -q 'status: running'; then aja pct start "$CT"; fi
fi
odota_verkko "$CT"

echo "== 4 asennusikkuna ($IKKUNA) ja skannerit: $SKANNERIT"
IKKUNA_AUKI=1
aja nft add element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $IP timeout $IKKUNA }"
aja pct exec "$CT" -- env DEBIAN_FRONTEND=noninteractive apt-get update
# shellcheck disable=SC2086  # SKANNERIT on tarkoituksella sanalista
aja pct exec "$CT" -- env DEBIAN_FRONTEND=noninteractive \
  apt-get install -y --no-install-recommends $SKANNERIT
aja pct exec "$CT" -- sh -c 'if dpkg -s sudo >/dev/null 2>&1; then DEBIAN_FRONTEND=noninteractive apt-get purge -y sudo; fi'
aja pct exec "$CT" -- apt-get clean
sulje_ikkuna || virhe "asennusikkuna ei sulkeutunut"

echo "== 5 todennus"
if [ -z "$KUIVA" ]; then
  tarkista_config "$CT" "$AJOSILTA"
  vaadi_ei_ohjelmaa "$CT" tailscale tailscaled tor wg openvpn
  echo "OK ei tailscale/tor/wg/openvpn"
  vaadi_ei_yhteytta "$CT" "$INTERNET_TESTI" 443
  echo "OK ei internetia ikkunan sulkemisen jalkeen ($INTERNET_TESTI:443 estetty)"
  vaadi_ei_ohjelmaa "$CT" sudo
  echo "OK ei sudoa"
  echo "-- asennetut tyokalut --"
  pct exec "$CT" -- sh -c '
    nmap --version 2>/dev/null | head -n1
    ffuf -V 2>/dev/null | head -n1 || true
    nikto -Version 2>/dev/null | sed -n "1,2p" || true
    sqlmap --version 2>/dev/null | head -n1 || true' || true
  # Varmista etta jokainen pyydetty skanneri todella asentui; muuten kaadu (snapshot jaa peruutusta varten).
  for p in $SKANNERIT; do
    TIEDOT=$(pct exec "$CT" -- dpkg -s "$p") || virhe "$p ei asentunut tai tarkistus ei onnistunut"
    VERSIO=$(sed -n 's/^Version: //p' <<<"$TIEDOT")
    [ -n "$VERSIO" ] || virhe "$p: versiota ei saatu, asennusta ei todennettu"
    echo "OK $p asennettu: $VERSIO"
  done
else
  echo "KUIVA: tarkista_olemassa/lukko/config/nft, snapshot $SNAP, asennus ($SKANNERIT), eristystodennus ($INTERNET_TESTI:443 estetty), versiot nmap/ffuf/nikto/sqlmap"
fi
echo "== valmis: skannerit asennettu CT$CT, eristys palautettu. Peruutus: pct rollback $CT $SNAP"
