#!/bin/bash
# Nollaa ajo- ja kohdekontin tilannekuvaan "puhdas" (suunnitelma 1 "Nollaus").
# Kaytto: bash nollaa.sh [--asetukset TIEDOSTO] --ajo CT --kohde CT --kuiva|--aja
# Asetukset (oletus $AIVO_KONTIT_DIR/asetukset, malli asetukset.esimerkki): AJOSILTA KOHDESILTA
#   AJO_IP AJO_GW KOHDE_IP KOHDE_GW INTERNET_TESTI. Ymparistomuuttuja voittaa tiedoston arvon.
# Kulku: mitatoi kontin 122 tunniste -> pysayta -> pct rollback puhdas -> kaynnista
#   -> uusi kertakayttoinen nollaustunniste ajokonttiin ja konttiin 122.
# Kontti 122 aloittaa ajon vain, jos valittaja ilmoittaa saman kayttamattoman
# tunnisteen. Tunniste ei ole salasana: se todistaa vain, etta kontti on nollattu.
# Ei poista kontteja eika tilannekuvia.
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
tarkista_ct_numero "$AJO"; tarkista_ct_numero "$KOHDE"; tarkista_ct_numero "$CT_122"
[ "$AJO" != "$KOHDE" ] || { echo "ajo ja kohde samat"; exit 2; }
for x in "$AJO" "$KOHDE"; do
  [ "$x" != "$CT_122" ] || { echo "CT$CT_122 ei voi olla ajo- tai kohdekontti"; exit 2; }
done
: "${AJOSILTA:?AJOSILTA puuttuu}" "${KOHDESILTA:?KOHDESILTA puuttuu}"
: "${AJO_IP:?AJO_IP puuttuu}" "${AJO_GW:?AJO_GW puuttuu}" "${KOHDE_IP:?KOHDE_IP puuttuu}" "${KOHDE_GW:?KOHDE_GW puuttuu}"
vaadi_osoite INTERNET_TESTI
NIMI=puhdas

aloita nollaa
MITATOITU=""
trap 'r=$?; if [ $r != 0 ] && [ -n "$MITATOITU" ]; then echo "KESKEYTYI: vanha tunniste on jo mitatoity, joten ajoa ei voi aloittaa ennen onnistunutta nollausta"; fi; lopeta_loki; exit $r' EXIT

echo "== 1 tarkistukset ennen muutoksia (vain luku)"
for id in "$AJO" "$KOHDE"; do
  tarkista_olemassa "$id"
  tarkista_lukko "$id"
  if voi_tarkistaa "CT$id tilannekuva $NIMI"; then
    snapshot_on "$id" "$NIMI" || virhe "CT$id: tilannekuvaa $NIMI ei ole - aja ensin puhdas.sh"
    echo "OK CT$id tilannekuva $NIMI on olemassa"
  fi
done
tarkista_silta "$AJOSILTA" "$AJO_GW" "$AJO"
tarkista_silta "$KOHDESILTA" "$KOHDE_GW" "$KOHDE"
tarkista_nft
tarkista_ikkuna_kiinni "${AJO_IP%/*}"
tarkista_ikkuna_kiinni "${KOHDE_IP%/*}"
tarkista_olemassa "$CT_122"
if voi_tarkistaa "CT$CT_122 kaynnissa"; then
  pct status "$CT_122" | grep -q 'status: running' || virhe "CT$CT_122 ei ole kaynnissa: tunnistetta ei voi kirjoittaa"
  echo "OK CT$CT_122 kaynnissa"
fi

echo "== 2 vanha tunniste mitatoidaan ensin"
mitatoi_122
MITATOITU=1

echo "== 3 pysaytys ja palautus"
pysayta "$AJO"
pysayta "$KOHDE"
aja pct rollback "$AJO" "$NIMI"
aja pct rollback "$KOHDE" "$NIMI"
if [ -z "$KUIVA" ]; then
  tarkista_lukko "$AJO"; tarkista_lukko "$KOHDE"
  tarkista_config "$AJO" "$AJOSILTA"
  tarkista_config "$KOHDE" "$KOHDESILTA"
fi

echo "== 4 kaynnistys"
aja pct start "$KOHDE"
aja pct start "$AJO"
odota_verkko "$AJO"
if [ -z "$KUIVA" ]; then
  if tcp_kontista "$AJO" "$INTERNET_TESTI" 443; then
    pct stop "$AJO"; virhe "ajokontista paasee internetiin - kontti pysaytetty, tunnistetta ei kirjoitettu"
  fi
  echo "OK ajokontista ei internetia ($INTERNET_TESTI:443 estetty)"
else
  echo "KUIVA: ajokontista $INTERNET_TESTI:443 estetty"
fi

echo "== 5 uusi kertakayttoinen nollaustunniste"
TUNNISTE=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
[[ $TUNNISTE =~ ^[0-9a-f]{64}$ ]] || virhe "tunnisteen luonti epaonnistui"
# Tunniste kulkee stdinissa, ei komentorivilla eika lokissa (lokiin vain alku).
echo "tunniste alkaa ${TUNNISTE:0:8}"
kirjoita_tunniste() {
  local id=$1 polku=$2 omistaja=$3 tila=$4
  if [ -n "$KUIVA" ]; then
    echo "KUIVA + printf <tunniste> | pct exec $id -- sh -c 'kirjoita $polku ($omistaja, $tila)'"
    return 0
  fi
  printf '%s\n' "$TUNNISTE" | pct exec "$id" -- sh -c '
    set -e
    f=$1; o=$2; t=$3; d=$(dirname "$f")
    [ -d "$d" ] || { echo "VIRHE: kansio $d puuttuu"; exit 1; }
    umask 077
    cat > "$f.uusi"
    chown "$o" "$f.uusi"
    chmod "$t" "$f.uusi"
    mv -f "$f.uusi" "$f"' sh "$polku" "$omistaja" "$tila" \
    || virhe "tunnisteen kirjoitus CT$id:hen epaonnistui"
  echo "OK tunniste kirjoitettu CT$id: $polku"
}
# Ajokontti ensin: jos 122:n kirjoitus kaatuu, tunnisteet eivat tasmaa eika ajoa aloiteta.
kirjoita_tunniste "$AJO" "$TUNNISTE_AJO" root:valittaja 0640
kirjoita_tunniste "$CT_122" "$TUNNISTE_122" aivo-agentti:aivo-agentti 0600
unset TUNNISTE

echo "== valmis $(date -Is): CT$AJO ja CT$KOHDE palautettu tilaan $NIMI ja kaynnissa. Loki $LOKI"
