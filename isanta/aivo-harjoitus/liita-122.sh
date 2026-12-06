#!/bin/bash
# Kontin 122 ohjausliitanta ohjaussiltaan (suunnitelma aivo-oppimistiimi-rakennus.md 1 "Verkko", R3).
# Liitos lisaa kontille 122 uuden liitannan netN sillalle OHJAUSSILTA osoitteella OHJAUS_IP ilman
# yhdyskaytavaa, joten kontin oletusreitti ja nykyiset liitannat (net0 jne.) pysyvat ennallaan.
# Lisaksi kontin sisalle lisataan reitit ajo- ja kohdeverkkoon OHJAUS_GW:n kautta (estotestit.sh
# olettaa ne). Reitit eivat sailu kontin uudelleenkaynnistyksen yli: aja silloin --reitit.
# Irrotus (--irrota) poistaa vain liitannan, joka on sillassa OHJAUSSILTA. Muuhun ei kosketa.
#
# Kaytto (rootina isannalla, vain bashilla):
#   bash liita-122.sh [--asetukset TIEDOSTO] --kuiva|--aja             liitos
#   bash liita-122.sh [--asetukset TIEDOSTO] --reitit --kuiva|--aja    reitit uudelleen (liitanta on jo)
#   bash liita-122.sh [--asetukset TIEDOSTO] --irrota --kuiva|--aja    irrotus
# Asetukset (oletus $AIVO_KONTIT_DIR/asetukset, malli asetukset.esimerkki):
#   liitos ja reitit: OHJAUSSILTA OHJAUS_IP OHJAUS_GW AJO_IP KOHDE_IP
#   irrotus: OHJAUSSILTA
#   Ymparistomuuttuja voittaa tiedoston arvon. Pakollisilla ei ole oletuksia (paluukoodi 2).
# Valinnaiset: CT_122 (122), ULOSSILTA (vmbr0), NFT_TAULU (aivo_ajoverkko), AIVO_KONTIT_DIR (/root/aivo-kontit).
# Edellyttaa: luo-ajoverkko.sh ajettu (silta, nft-taulu ja interfaces-tiedosto).
# Ota ennen --aja-ajoa tilannekuva: pct snapshot 122 ennen-aivo-r3
# Virheessa liitoksen jalkeen skripti poistaa itse lisaamansa liitannan.
# Ei nft-saantoja, ei palomuuria, ei Tailscalea. Ei salaisuuksia.
if [ -z "${BASH_VERSION:-}" ]; then
  echo "Aja bashilla: bash $0 --kuiva|--aja" >&2
  exit 2
fi
set -euo pipefail
. "$(dirname "$0")/yhteiset.sh"

TILA=""; TOIMINTO=liitos
while [ $# -gt 0 ]; do
  case "$1" in
    --kuiva|--aja) TILA=$1; shift ;;
    --irrota) TOIMINTO=irrotus; shift ;;
    --reitit) TOIMINTO=reitit; shift ;;
    --asetukset) ASETUKSET=${2:-}; [ -n "$ASETUKSET" ] || parametrivirhe "--asetukset vaatii tiedoston"; shift 2 ;;
    *) echo "tuntematon: $1"; exit 2 ;;
  esac
done
lue_asetukset

[ -n "${OHJAUSSILTA:-}" ] || parametrivirhe "OHJAUSSILTA puuttuu (asetustiedosto tai ymparistomuuttuja, ei oletusta)"
ULOSSILTA=${ULOSSILTA:-vmbr0}
MERKKI="luo-ajoverkko.sh"
IF_TIEDOSTO=/etc/network/interfaces.d/aivo-ajoverkko
[[ $OHJAUSSILTA =~ ^vmbr[0-9]{1,4}$ ]] || parametrivirhe "OHJAUSSILTA '$OHJAUSSILTA' ei kelpaa (muoto vmbrN)"
for v in vmbr0 vmbr1 vmbr2 vmbr3 vmbr4 "$ULOSSILTA"; do
  [ "$OHJAUSSILTA" != "$v" ] || parametrivirhe "OHJAUSSILTA $OHJAUSSILTA on varattu (vmbr0-4 ja ULOSSILTA)"
done
[[ $CT_122 =~ ^[1-9][0-9]{2,8}$ ]] || parametrivirhe "CT_122 '$CT_122' ei kelpaa"

# aliverkko a.b.c.d/nn -> verkko/nn (nn 16-30, kuten luo-ajoverkko.sh)
aliverkko() {
  local ip=${1%/*} p=${1#*/} a b c d n m
  IFS=. read -r a b c d <<<"$ip"
  n=$(( (a << 24) | (b << 16) | (c << 8) | d ))
  m=$(( (0xFFFFFFFF << (32 - p)) & 0xFFFFFFFF ))
  n=$(( n & m ))
  echo "$(( (n >> 24) & 255 )).$(( (n >> 16) & 255 )).$(( (n >> 8) & 255 )).$(( n & 255 ))/$p"
}
# paallekkain a/p b/q: 0, jos aliverkot leikkaavat (verrataan lyhyemmalla peitteella)
paallekkain() {
  local p=${1#*/} q=${2#*/} m
  m=$(( p < q ? p : q ))
  [ "$(aliverkko "${1%/*}/$m")" = "$(aliverkko "${2%/*}/$m")" ]
}
vaadi_cidr() {
  local nimi=$1 arvo=${!1:-}
  [ -n "$arvo" ] || parametrivirhe "$nimi puuttuu (asetustiedosto tai ymparistomuuttuja, ei oletusta)"
  [[ $arvo =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/([0-9]{1,2})$ ]] || parametrivirhe "$nimi '$arvo' ei ole muotoa a.b.c.d/nn"
  local p=${arvo#*/}
  [ "$p" -ge 16 ] && [ "$p" -le 30 ] || parametrivirhe "$nimi: peite /$p (sallittu 16-30)"
  printf -v "${nimi}_OSOITE" '%s' "${arvo%/*}"
  vaadi_osoite "${nimi}_OSOITE"
}

if [ "$TOIMINTO" != irrotus ]; then
  vaadi_cidr OHJAUS_IP
  vaadi_osoite OHJAUS_GW
  vaadi_cidr AJO_IP
  vaadi_cidr KOHDE_IP
  OHJAUS_VERKKO=$(aliverkko "$OHJAUS_IP")
  AJO_VERKKO=$(aliverkko "$AJO_IP")
  KOHDE_VERKKO=$(aliverkko "$KOHDE_IP")
  [ "$(aliverkko "$OHJAUS_GW/${OHJAUS_IP#*/}")" = "$OHJAUS_VERKKO" ] \
    || parametrivirhe "OHJAUS_GW $OHJAUS_GW ei ole samassa aliverkossa kuin OHJAUS_IP $OHJAUS_IP"
  [ "$OHJAUS_GW" != "$OHJAUS_IP_OSOITE" ] || parametrivirhe "OHJAUS_IP ja OHJAUS_GW ovat sama osoite"
  if paallekkain "$AJO_VERKKO" "$OHJAUS_VERKKO" || paallekkain "$KOHDE_VERKKO" "$OHJAUS_VERKKO"; then
    parametrivirhe "ajo- tai kohdeverkko on paallekkain ohjausverkon $OHJAUS_VERKKO kanssa"
  fi
  if paallekkain "$AJO_VERKKO" "$KOHDE_VERKKO"; then parametrivirhe "ajo- ja kohdeverkko ovat paallekkain"; fi
fi

trap '' HUP   # ennen aloita-kutsua, jotta myos lokin tee perii taman (aja silti mieluiten tmuxissa)
aloita liita-122
NET=""        # lisatty tai irrotettava liitanta (netN)
MUUTOS=""     # 1 kun liitanta on lisatty eika ajo ole valmis
peru_liitos() {
  echo "== AUTOMAATTINEN PERUUTUS: poistetaan vain taman ajon liitanta $NET"
  local c
  c=$(pct config "$CT_122" || true)
  if grep -qE "^$NET: .*bridge=$OHJAUSSILTA(,|$)" <<<"$c"; then
    pct set "$CT_122" --delete "$NET" || echo "HUOM: pct set $CT_122 --delete $NET epaonnistui - tarkista kasin"
    c=$(pct config "$CT_122" --current || true)
    if grep -qE "^$NET:" <<<"$c" || grep -q '^\[pending\]' "/etc/pve/lxc/$CT_122.conf"; then
      echo "HUOM: CT$CT_122:n asetuksiin jai $NET tai odottava muutos - tarkista kasin (pct config $CT_122 --current)"
    fi
  else
    echo "HUOM: $NET ei ole sillassa $OHJAUSSILTA - ei kosketa"
  fi
}
trap 'r=$?; if [ $r != 0 ] && [ -n "$MUUTOS" ] && [ -z "$KUIVA" ]; then peru_liitos; fi; lopeta_loki; exit $r' EXIT

# Kontin 122 liitantarivit, jotka ovat ohjaussillassa (vain nykyinen asetus, ei tilannekuvat).
ohjausrivit() {
  pct config "$CT_122" "$@" | grep -E "^net[0-9]+: .*bridge=$OHJAUSSILTA(,|$)" || true
}
muut_liitannat() {
  pct config "$CT_122" | grep -E '^net[0-9]+:' | grep -vE "bridge=$OHJAUSSILTA(,|$)" || true
}
oletusreitti() {
  pct exec "$CT_122" -- ip -4 route show default
}
# Odottavat muutokset ([pending]) tulisivat voimaan samalla pct set -kutsulla: ei jatketa.
ei_odottavia() {
  local nyt odottava
  nyt=$(pct config "$CT_122" --current); odottava=$(pct config "$CT_122")
  [ "$nyt" = "$odottava" ] || virhe "CT$CT_122:lla on odottavia muutoksia (pct config vs --current) - selvita ensin, ei jatketa"
  if grep -q '^\[pending\]' "/etc/pve/lxc/$CT_122.conf"; then virhe "CT$CT_122:n asetuksissa on [pending]-osio - ei jatketa"; fi
  echo "OK CT$CT_122: ei odottavia muutoksia"
}
# Kontin 122 reitit (kaikki taulut), joiden kohde osuu verkkoon $1. Tuloste: reittirivit.
osuvat_reitit() {
  local r k
  r=$(pct exec "$CT_122" -- ip -4 route show table all)
  while read -r k _; do
    [[ $k =~ ^[0-9.]+/[0-9]+$ ]] || continue
    [ "${k#*/}" -ge 8 ] || continue
    if paallekkain "$k" "$1"; then grep -E "^$k( |$)" <<<"$r" || true; fi
  done <<<"$r" | sort -u
}
kaynnissa() {
  pct status "$CT_122" | grep -q 'status: running'
}
# reitti_kunnossa OSOITE: reitti kulkee ohjausliitannan kautta ja OHJAUS_GW:n kautta.
reitti_kunnossa() {
  local r
  r=$(pct exec "$CT_122" -- ip -4 route get "$1")
  grep -qF " via $OHJAUS_GW dev $LIITANTA " <<<" $r " || virhe "CT$CT_122: reitti $1 ei kulje $LIITANTA:n ja $OHJAUS_GW:n kautta: $r"
  echo "OK CT$CT_122: $1 -> via $OHJAUS_GW dev $LIITANTA"
}
# Ennen muutosta: kontin 122 reitit eivat saa osua ajo- tai kohdeverkkoon (ei korvata vierasta reittia).
tarkista_reitit() {
  local v o
    for v in "$AJO_VERKKO" "$KOHDE_VERKKO"; do
      o=$(osuvat_reitit "$v")
      [ -z "$o" ] && continue
      # Sallitaan vain taman skriptin oma reitti (sama verkko, sama yhdyskaytava ja liitanta).
      if [ "$(wc -l <<<"$o")" = 1 ] && grep -qE "^$v via ${OHJAUS_GW//./\\.} dev $LIITANTA( |$)" <<<"$o"; then
        echo "OK CT$CT_122: reitti $v on jo oikein"
        continue
      fi
      virhe "CT$CT_122:lla on jo reitti, joka osuu verkkoon $v: $o - ei korvata"
    done
  echo "OK CT$CT_122: ei vieraita reitteja verkkoihin $AJO_VERKKO $KOHDE_VERKKO"
}
lisaa_reitit() {
  aja pct exec "$CT_122" -- ip -4 route replace "$AJO_VERKKO" via "$OHJAUS_GW" dev "$LIITANTA"
  aja pct exec "$CT_122" -- ip -4 route replace "$KOHDE_VERKKO" via "$OHJAUS_GW" dev "$LIITANTA"
}

echo "== 1 tarkistukset (vain luku) toiminto=$TOIMINTO CT$CT_122 silta $OHJAUSSILTA"
tarkista_olemassa "$CT_122"
tarkista_lukko "$CT_122"
if [ "$TOIMINTO" != irrotus ] && voi_tarkistaa "ajoverkko"; then
  grep -q "^# $MERKKI" "$IF_TIEDOSTO" 2>/dev/null && grep -qx "auto $OHJAUSSILTA" "$IF_TIEDOSTO" \
    || virhe "$OHJAUSSILTA ei ole luo-ajoverkko.sh:n silta ($IF_TIEDOSTO) - aja ensin luo-ajoverkko.sh"
  tarkista_silta "$OHJAUSSILTA" "$OHJAUS_GW" "$CT_122"
  ip -4 -o addr show dev "$OHJAUSSILTA" | grep -q " $OHJAUS_GW/${OHJAUS_IP#*/} " \
    || virhe "sillan $OHJAUSSILTA osoite ei ole $OHJAUS_GW/${OHJAUS_IP#*/} (asetukset eri kuin luo-ajoverkko.sh:n ajossa)"
  tarkista_nft
  kaynnissa || virhe "CT$CT_122 ei ole kaynnissa: reitteja ei voi lisata eika tarkistaa"
  [ "$(pct exec "$CT_122" -- sysctl -n net.ipv4.ip_forward)" = 0 ] || virhe "CT$CT_122: ip_forward ei ole 0"
  echo "OK CT$CT_122 kaynnissa, ip_forward=0"
fi

if [ "$TOIMINTO" = irrotus ]; then
  if voi_tarkistaa "CT$CT_122 ohjausliitanta"; then
    ei_odottavia
    # Silta on luo-ajoverkko.sh:n silta, jos sen tiedosto on viela olemassa.
    if [ -e "$IF_TIEDOSTO" ]; then
      grep -q "^# $MERKKI" "$IF_TIEDOSTO" && grep -qx "auto $OHJAUSSILTA" "$IF_TIEDOSTO" \
        || virhe "$OHJAUSSILTA ei ole luo-ajoverkko.sh:n silta ($IF_TIEDOSTO) - ei kosketa"
    else
      huom "$IF_TIEDOSTO puuttuu: sillan alkuperaa ei voi tarkistaa, irrotetaan sillan nimen perusteella"
    fi
    rivit=$(ohjausrivit)
    if [ -z "$rivit" ]; then
      echo "OK CT$CT_122:lla ei ole liitantaa sillassa $OHJAUSSILTA - ei mitaan irrotettavaa"
      echo "== valmis $(date -Is). Loki $LOKI"
      exit 0
    fi
    [ "$(wc -l <<<"$rivit")" = 1 ] || virhe "CT$CT_122:lla on useita liitantoja sillassa $OHJAUSSILTA - selvita kasin: $rivit"
    NET=${rivit%%:*}
    [ "$NET" != net0 ] || virhe "net0 on sillassa $OHJAUSSILTA - net0:aan ei kosketa"
    echo "irrotetaan: $rivit"
    MUUT_ENNEN=$(muut_liitannat)
    REITTI_ENNEN=""
    if kaynnissa; then REITTI_ENNEN=$(oletusreitti); fi
  else
    NET="net<N>"
  fi
  echo "== 2 irrotus"
  aja pct set "$CT_122" --delete "$NET"
  if [ -n "$KUIVA" ]; then
    echo "KUIVA + tarkistukset: ei liitantaa sillassa $OHJAUSSILTA (myos --current), muut liitannat ja oletusreitti ennallaan"
    echo "== valmis (kuiva) $(date -Is). Loki $LOKI"
    exit 0
  fi
  echo "== 3 tarkistukset"
  [ -z "$(ohjausrivit)" ] || virhe "liitanta sillassa $OHJAUSSILTA on yha asetuksissa"
  [ -z "$(ohjausrivit --current)" ] || virhe "irrotus odottaa (pending): kontti pitaa kaynnistaa uudelleen - Tonyn paatos"
  [ "$(muut_liitannat)" = "$MUUT_ENNEN" ] || virhe "muut liitannat muuttuivat"
  if [ -n "$REITTI_ENNEN" ]; then
    [ "$(oletusreitti)" = "$REITTI_ENNEN" ] || virhe "oletusreitti muuttui"
  fi
  echo "OK $NET irrotettu; muut liitannat ja oletusreitti ennallaan"
  if awk -v s="$OHJAUSSILTA" '/^\[/ {osa=$0; next} osa != "" && $0 ~ "^net[0-9]+:.*bridge=" s "(,|$)" {print osa}' \
      "/etc/pve/lxc/$CT_122.conf" | sort -u | grep .; then
    huom "yllaolevat CT$CT_122:n tilannekuvat viittaavat yha siltaan $OHJAUSSILTA: peru-ajoverkko.sh pysahtyy niihin (Tonyn paatos, ei poisteta)"
  fi
  echo "== valmis $(date -Is). Loki $LOKI"
  exit 0
fi

# Liitos tai reitit: valitaan liitanta ja nimi.
if voi_tarkistaa "CT$CT_122 liitannat"; then
  ei_odottavia
  c=$(pct config "$CT_122")
  rivit=$(ohjausrivit)
  if [ "$TOIMINTO" = reitit ]; then
    [ -n "$rivit" ] || virhe "CT$CT_122:lla ei ole liitantaa sillassa $OHJAUSSILTA - aja ensin liitos"
    [ "$(wc -l <<<"$rivit")" = 1 ] || virhe "CT$CT_122:lla on useita liitantoja sillassa $OHJAUSSILTA"
    grep -qE "[ ,]ip=${OHJAUS_IP//./\\.}(,|$)" <<<"$rivit" \
      || virhe "liitannan osoite ei ole $OHJAUS_IP: $rivit"
    NET=${rivit%%:*}
    LIITANTA=$(sed -nE 's/.*[:,] ?name=([^,]+).*/\1/p' <<<"$rivit")
    [ -n "$LIITANTA" ] || virhe "liitannan nimea ei loytynyt: $rivit"
  else
    [ -z "$rivit" ] || virhe "CT$CT_122:lla on jo liitanta sillassa $OHJAUSSILTA: $rivit (irrota ensin --irrota tai kayta --reitit)"
    # Sama osoite ei saa olla kaytossa: kontin asetuksissa, muissa konteissa, kontin sisalla eika isannalla.
    # Vain nykyinen asetus (ennen ensimmaista [osio]-rivia); tilannekuvat eivat esta.
    for f in /etc/pve/nodes/*/lxc/*.conf /etc/pve/nodes/*/qemu-server/*.conf; do
      [ -e "$f" ] || continue
      if awk -v ip="ip=$OHJAUS_IP_OSOITE/" '/^\[/ {exit} index($0, ip) {l=1} END {exit !l}' "$f"; then
        virhe "osoite $OHJAUS_IP_OSOITE on jo asetuksissa: $f"
      fi
    done
    o=$(pct exec "$CT_122" -- ip -4 -o addr show)
    if grep -qF " $OHJAUS_IP_OSOITE/" <<<"$o"; then
      virhe "osoite $OHJAUS_IP_OSOITE on jo kaytossa kontissa $CT_122"
    fi
    o=$(ip -4 -o addr show)
    if grep -qF " $OHJAUS_IP_OSOITE/" <<<"$o"; then
      virhe "osoite $OHJAUS_IP_OSOITE on isannan osoite"
    fi
    echo "OK osoite $OHJAUS_IP_OSOITE vapaa"
    for i in $(seq 0 31); do
      grep -q "^net$i:" <<<"$c" || { NET=net$i; break; }
    done
    [ -n "$NET" ] || virhe "CT$CT_122:lla ei ole vapaata netN-paikkaa"
    nimet=$( { grep -oE '^net[0-9]+: .*' <<<"$c" | sed -nE 's/.*[:,] ?name=([^,]+).*/\1/p'
               pct exec "$CT_122" -- ls /sys/class/net; } | sort -u)
    for i in $(seq 1 31); do
      grep -qx "eth$i" <<<"$nimet" || { LIITANTA=eth$i; break; }
    done
    [ -n "${LIITANTA:-}" ] || virhe "vapaata liitannan nimea ei loytynyt"
    [ "$NET" != net0 ] || virhe "net0 on vapaa: kontin 122 nykyista liitantaa ei loytynyt - selvita kasin"
    echo "OK vapaa paikka $NET, nimi $LIITANTA"
  fi
  MUUT_ENNEN=$(muut_liitannat)
  REITTI_ENNEN=$(oletusreitti)
  [ -n "$REITTI_ENNEN" ] || huom "CT$CT_122:lla ei ole oletusreittia (verrataan silti)"
  echo "oletusreitti ennen: ${REITTI_ENNEN:-ei}"
  tarkista_reitit
else
  NET="net<N>"; LIITANTA="eth<N>"
fi

echo "== 2 muutos"
if [ "$TOIMINTO" = liitos ]; then
  MUUTOS=1
  aja pct set "$CT_122" --"$NET" "name=$LIITANTA,bridge=$OHJAUSSILTA,ip=$OHJAUS_IP,firewall=0"
  if [ -z "$KUIVA" ]; then
    for i in $(seq 1 15); do
      pct exec "$CT_122" -- ip -4 -o addr show dev "$LIITANTA" 2>/dev/null | grep -q " $OHJAUS_IP " && break
      [ "$i" != 15 ] || virhe "CT$CT_122: $LIITANTA ei saanut osoitetta $OHJAUS_IP 30 s:ssa"
      sleep 2
    done
    echo "OK CT$CT_122: $LIITANTA $OHJAUS_IP"
  fi
fi
lisaa_reitit

if [ -n "$KUIVA" ]; then
  echo "KUIVA + tarkistukset: oletusreitti ja muut liitannat ennallaan, $AJO_VERKKO ja $KOHDE_VERKKO via $OHJAUS_GW dev $LIITANTA, forwarding=0"
  echo "== valmis (kuiva) $(date -Is). Loki $LOKI"
  exit 0
fi

echo "== 3 tarkistukset muutoksen jalkeen"
[ "$(oletusreitti)" = "$REITTI_ENNEN" ] || virhe "CT$CT_122:n oletusreitti muuttui"
echo "OK oletusreitti ennallaan: ${REITTI_ENNEN:-ei}"
[ "$(muut_liitannat)" = "$MUUT_ENNEN" ] || virhe "CT$CT_122:n muut liitannat muuttuivat"
echo "OK muut liitannat ennallaan"
reitti_kunnossa "$AJO_IP_OSOITE"
reitti_kunnossa "$KOHDE_IP_OSOITE"
[ "$(pct exec "$CT_122" -- cat "/proc/sys/net/ipv4/conf/$LIITANTA/forwarding")" = 0 ] \
  || virhe "CT$CT_122: $LIITANTA forwarding ei ole 0"
[ "$(pct exec "$CT_122" -- sysctl -n net.ipv4.ip_forward)" = 0 ] || virhe "CT$CT_122: ip_forward ei ole 0"
echo "OK CT$CT_122: ip_forward=0 ja $LIITANTA forwarding=0"
MUUTOS=""   # valmis: ei automaattista peruutusta enaa

echo "== valmis $(date -Is). CT$CT_122 $NET ($LIITANTA) sillassa $OHJAUSSILTA. Loki $LOKI"
huom "reitit ajo- ja kohdeverkkoon eivat sailu CT$CT_122:n uudelleenkaynnistyksen yli: aja silloin liita-122.sh --reitit --aja"
echo "Peruutus: bash liita-122.sh --irrota --kuiva, sitten --aja."
