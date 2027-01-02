#!/bin/bash
# kohde-salli.sh: myonna ajokontille (varjo-harjoitus) rajattu ulosverkko VALTUUTETTUUN kohde-IP:hen.
# Avaa egressin vain yhteen julkiseen IP:hen, portteihin 80/443, aikaikkunan ajaksi (vanhenee itsestaan).
# Muu ulosliikenne pysyy default-deny (luo-ajoverkko.sh). Mekanismi: nft-setti "kohde" (flags timeout).
#
# Kaytto (isannalla, root):
#   kohde-salli.sh --salli <IP> [--kesto <aika>]   # avaa; oletus kesto 2h; <aika> esim. 30m, 1h, 4h, 1d
#   kohde-salli.sh --peru <IP>                      # sulje heti yksi
#   kohde-salli.sh --peru-kaikki                    # sulje kaikki
#   kohde-salli.sh --tila                           # nayta voimassa olevat sallit
#   [--asetukset TIEDOSTO]                          # kuten luo-ajoverkko.sh
#
# VAIN valtuutetut kohteet (omat sivut / ystavan kirjallisella luvalla). Yksi julkinen IP kerrallaan.
# Privaatit/varatut osoitteet hylataan, ettei sisaverkkoon avata reittia (lisaksi nft-saanto estaa ne).
set -euo pipefail
. "$(dirname "$0")/yhteiset.sh"

TILA="" IP="" KESTO="2h"
while [ $# -gt 0 ]; do
  case "$1" in
    --salli) TILA=salli; IP=${2:-}; shift 2 ;;
    --peru) TILA=peru; IP=${2:-}; shift 2 ;;
    --peru-kaikki) TILA=peru-kaikki; shift ;;
    --tila) TILA=tila; shift ;;
    --kesto) KESTO=${2:-}; shift 2 ;;
    --asetukset) ASETUKSET=${2:-}; [ -n "$ASETUKSET" ] || { echo "VIRHE: --asetukset vaatii tiedoston"; exit 2; }; shift 2 ;;
    *) echo "tuntematon: $1"; exit 2 ;;
  esac
done
[ -n "$TILA" ] || { echo "VIRHE: anna --salli <IP> | --peru <IP> | --peru-kaikki | --tila"; exit 2; }

# nft-taulu olemassa (luo-ajoverkko.sh ajettu)?
nft list table inet "$NFT_TAULU" >/dev/null 2>&1 \
  || { echo "VIRHE: nft-taulua inet $NFT_TAULU ei ole - aja ensin luo-ajoverkko.sh"; exit 2; }

# Julkinen IPv4? (hylkaa privaatit/varatut, sama kattavuus kuin KIELLETYT4)
julkinen_ip() {
  local ip=$1 o a b
  # Ei etunollia (010.0.0.1 ei kelpaa): jokainen oktetti 0 tai 1-9 alkuinen.
  [[ $ip =~ ^(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})$ ]] || return 1
  a=${BASH_REMATCH[1]}; b=${BASH_REMATCH[2]}
  for o in "${BASH_REMATCH[@]:1}"; do [ "$o" -le 255 ] || return 1; done
  case "$a" in
    0|10|127) return 1 ;;
    100) { [ "$b" -ge 64 ] && [ "$b" -le 127 ]; } && return 1 ;;
    169) [ "$b" -eq 254 ] && return 1 ;;
    172) { [ "$b" -ge 16 ] && [ "$b" -le 31 ]; } && return 1 ;;
    192) { [ "$b" -eq 168 ] || [ "$b" -eq 0 ]; } && return 1 ;;
    198) { [ "$b" -eq 18 ] || [ "$b" -eq 19 ]; } && return 1 ;;
  esac
  [ "$a" -ge 224 ] && return 1   # 224.0.0.0/4 + 240.0.0.0/4
  return 0
}

case "$TILA" in
  salli)
    [ -n "$IP" ] || { echo "VIRHE: --salli vaatii IP:n"; exit 2; }
    [[ "$KESTO" =~ ^[0-9]+[smhd]$ ]] || { echo "VIRHE: --kesto muotoa esim. 30m, 1h, 4h, 1d"; exit 2; }
    julkinen_ip "$IP" || { echo "VIRHE: $IP ei kelpaa (vain julkinen IPv4; privaatit/varatut estetty, ettei sisaverkkoon avata reittia)"; exit 2; }
    nft add element inet "$NFT_TAULU" kohde "{ $IP timeout $KESTO }"
    echo "SALLITTU: ajokontti -> $IP (tcp 80/443), aikaikkuna $KESTO, vanhenee itsestaan."
    echo "Voimassa:"; nft list set inet "$NFT_TAULU" kohde
    ;;
  peru)
    [ -n "$IP" ] || { echo "VIRHE: --peru vaatii IP:n"; exit 2; }
    # Erota hyvaksyttava tila (IP:ta ei setissa) oikeasta virheesta (poisto epaonnistui -> kohde voi jaada auki).
    if ! nft list set inet "$NFT_TAULU" kohde 2>/dev/null | grep -qw "$IP"; then
      echo "HUOM: $IP ei ollut sallittuna (tai jo vanhentunut)"
    elif teksti=$(nft delete element inet "$NFT_TAULU" kohde "{ $IP }" 2>&1); then
      echo "PERUTTU: $IP"
    else
      echo "VIRHE: $IP:n poisto epaonnistui - kohde voi olla yha auki: $teksti"; exit 1
    fi
    ;;
  peru-kaikki)
    nft flush set inet "$NFT_TAULU" kohde
    echo "PERUTTU KAIKKI kohde-sallit"
    ;;
  tila)
    nft list set inet "$NFT_TAULU" kohde
    ;;
esac
