#!/bin/bash
# Ottaa tilannekuvan "puhdas" ajo- ja kohdekontista (suunnitelma 1 "Nollaus").
# Kaytto: bash puhdas.sh [--asetukset TIEDOSTO] --ajo CT --kohde CT --kuiva|--aja
# Asetukset (oletus $AIVO_KONTIT_DIR/asetukset): AJOSILTA KOHDESILTA. Ymparistomuuttuja voittaa.
# Ajetaan kerran luonnin jalkeen. Ei poista eika korvaa olemassa olevaa tilannekuvaa.
set -euo pipefail
. "$(dirname "$0")/yhteiset.sh"

AJO=""; KOHDE=""; TILA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --ajo) AJO=${2:-}; shift 2 ;;
    --kohde) KOHDE=${2:-}; shift 2 ;;
    --kuiva|--aja) TILA=$1; shift ;;
    --asetukset) ASETUKSET=${2:-}; [ -n "$ASETUKSET" ] || parametrivirhe "--asetukset vaatii tiedoston"; shift 2 ;;
    *) echo "tuntematon: $1"; exit 2 ;;
  esac
done
lue_asetukset
tarkista_ct_numero "$AJO"; tarkista_ct_numero "$KOHDE"
[ "$AJO" != "$KOHDE" ] || { echo "ajo ja kohde samat"; exit 2; }
: "${AJOSILTA:?AJOSILTA puuttuu}" "${KOHDESILTA:?KOHDESILTA puuttuu}"
NIMI=puhdas

aloita puhdas
trap 'r=$?; lopeta_loki; exit $r' EXIT

echo "== 1 tarkistukset molemmista ennen muutoksia (vain luku)"
for id in "$AJO" "$KOHDE"; do
  tarkista_olemassa "$id"
  tarkista_lukko "$id"
  if voi_tarkistaa "CT$id tilannekuva $NIMI"; then
    if snapshot_on "$id" "$NIMI"; then
      virhe "CT$id: tilannekuva $NIMI on jo olemassa - ei korvata. Jos edellinen ajo jai kesken (vain toisella kontilla puhdas), Tony paattaa: pct delsnapshot $id $NIMI ja ajo uudelleen"
    fi
    echo "OK CT$id: ei tilannekuvaa $NIMI"
  fi
done
tarkista_config "$AJO" "$AJOSILTA"
tarkista_config "$KOHDE" "$KOHDESILTA"

echo "== 2 pysaytys (tilannekuva pysaytetysta kontista on eheampi)"
pysayta "$AJO"
pysayta "$KOHDE"

echo "== 3 tilannekuvat"
for id in "$AJO" "$KOHDE"; do
  aja pct snapshot "$id" "$NIMI" --description "Aivo: puhdas tila luonnin jalkeen $(date +%F)"
  if [ -z "$KUIVA" ]; then
    snapshot_on "$id" "$NIMI" || virhe "CT$id: tilannekuvaa $NIMI ei loydy"
    echo "OK CT$id tilannekuva $NIMI"
  fi
done
[ -n "$KUIVA" ] || { pct listsnapshot "$AJO"; pct listsnapshot "$KOHDE"; }
echo "== valmis, kontit pysaytetty. Seuraava: nollaa.sh ennen jokaista harjoitusta. Loki $LOKI"
