#!/bin/bash
# Perutaan ajo- ja kohdekontin kaytto: pysaytys, onboot 0, asennusikkunan
# poisto ja kontin 122 tunnisteen mitatointi. Kontit ja tilannekuvat jaavat talteen.
# EI pct destroy: poisto vain Tonyn erillisella paatoksella.
# Kaytto: bash peru-kontit.sh --ajo CT --kohde CT --kuiva|--aja
#   (kumpi tahansa voidaan jattaa pois, jos sita ei ole luotu)
set -euo pipefail
. "$(dirname "$0")/yhteiset.sh"

AJO=""; KOHDE=""; TILA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --ajo) AJO=${2:-}; shift 2 ;;
    --kohde) KOHDE=${2:-}; shift 2 ;;
    --kuiva|--aja) TILA=$1; shift ;;
    *) echo "tuntematon: $1"; exit 2 ;;
  esac
done
[ -n "$AJO$KOHDE" ] || { echo "anna --ajo ja/tai --kohde"; exit 2; }
[ -z "$AJO" ] || tarkista_ct_numero "$AJO"
[ -z "$KOHDE" ] || tarkista_ct_numero "$KOHDE"
for x in $AJO $KOHDE; do
  [ "$x" != "$CT_122" ] || { echo "CT$CT_122 ei kuulu tahan skriptiin"; exit 2; }
done

aloita peru-kontit
trap 'r=$?; lopeta_loki; exit $r' EXIT

echo "== 1 tarkistukset (vain luku)"
for id in $AJO $KOHDE; do
  tarkista_olemassa "$id"
  tarkista_lukko "$id"
  if voi_tarkistaa "CT$id tilannekuvat"; then pct listsnapshot "$id"; fi
done

echo "== 2 tunnisteen mitatointi kontissa $CT_122"
if [ -n "$AJO" ]; then
  if voi_tarkistaa "CT$CT_122 olemassa"; then
    if [ -e "/etc/pve/lxc/$CT_122.conf" ]; then mitatoi_122; else huom "CT$CT_122 ei ole tassa solmussa"; fi
  else
    mitatoi_122
  fi
fi

echo "== 3 pysaytys ja onboot 0"
for id in $AJO $KOHDE; do
  pysayta "$id"
  aja pct set "$id" --onboot 0
done

echo "== 4 asennusikkunan poisto (jos auki)"
for id in $AJO $KOHDE; do
  ip=""
  if [ -n "$PCT_ON" ]; then
    ip=$(pct config "$id" | sed -n 's/^net0:.*ip=\([0-9.]*\)\/.*/\1/p')
  fi
  [ -n "$ip" ] || { echo "CT$id: osoitetta ei saatu (kuiva tai ei net0) - ohitetaan"; continue; }
  if [ -n "$KUIVA" ]; then
    echo "KUIVA + nft delete element inet $NFT_TAULU $NFT_ASENNUS { $ip }"
  else
    nft delete element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $ip }" 2>/dev/null \
      && echo "OK CT$id: ikkuna poistettu" || echo "OK CT$id: ikkunaa ei ollut"
  fi
done

echo "== valmis. Kontit pysaytetty ja tallessa (ei poistettu). Loki $LOKI"
