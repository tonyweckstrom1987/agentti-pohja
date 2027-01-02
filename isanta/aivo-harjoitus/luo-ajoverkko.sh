#!/bin/bash
# Aivon ajoverkko isannalle (suunnitelma aivo-oppimistiimi-rakennus.md 1 "Verkko", vaihe 3).
# Luo kolme sisaista siltaa ilman fyysista porttia ja oman nft-taulun:
#   OHJAUSSILTA  kontin 122 uusi liitanta + isanta
#   AJOSILTA     ajokontti + isanta
#   KOHDESILTA   kohdekontti + isanta
# Taulu sallii vain: 122 -> ajokontin valittajaportti (TCP) ja paluu, ajokontti -> kohdekontti
# ja paluu seka erikseen avattavan asennusikkunan (joukko NFT_ASENNUS, alkiot vanhenevat itsestaan)
# ajokontista internetiin TCP 80/443 ja nimipalvelu NIMIPALVELIN:53. Kaikki muu silloista ja siltoihin hylataan,
# eika silloista paase isantaan. Muihin tauluihin ja olemassa oleviin tiedostoihin ei kosketa.
#
# Kaytto (rootina isannalla, vain bashilla):
#   bash luo-ajoverkko.sh [--asetukset TIEDOSTO] --kuiva|--aja
# Asetukset (oletus $AIVO_KONTIT_DIR/asetukset, malli asetukset.esimerkki): OHJAUSSILTA AJOSILTA
#   KOHDESILTA OHJAUS_IP OHJAUS_GW AJO_IP AJO_GW KOHDE_IP KOHDE_GW VALITTAJA_PORTTI VARATUT NIMIPALVELIN.
#   Ymparistomuuttuja voittaa tiedoston arvon. Pakollisilla ei ole oletuksia (paluukoodi 2).
# *_IP = kontin osoite/peite, *_GW = isannan osoite samassa sillassa (kontin yhdyskaytava).
# VARATUT = isannan tunnetut verkot (a.b.c.d/nn valilyonnein), joihin uudet aliverkot eivat saa osua.
# NIMIPALVELIN = ainoa nimipalvelin, jonka asennusikkuna sallii (UDP 53); sama arvo luo-ajokontti.sh:lle.
# OHJAUS_IP on kontin 122 osoite ohjaussillassa. Valinnaiset: NFT_TAULU (aivo_ajoverkko),
# NFT_ASENNUS (asennus), ULOSSILTA (vmbr0), CT_122 (122), AIVO_KONTIT_DIR (/root/aivo-kontit).
# Luodut tiedostot: /etc/network/interfaces.d/aivo-ajoverkko ja /etc/<taulu>.nft (merkki "luo-ajoverkko.sh").
# Peruutus: peru-ajoverkko.sh. Virheessa muutoksen jalkeen skripti peruu omat muutoksensa itse.
# Ei salaisuuksia. Ei koske kontteihin (kontti 122:sta vain luetaan ip_forward-arvot).
if [ -z "${BASH_VERSION:-}" ]; then
  echo "Aja bashilla: bash $0 --kuiva|--aja" >&2
  exit 2
fi
set -euo pipefail
. "$(dirname "$0")/yhteiset.sh"

TILA=""
LATAA=""   # 1 = lataa vain olemassa oleva nft-taulu uudelleen (sillat ja kontit ennallaan). Vaatii --kuiva tai --aja.
while [ $# -gt 0 ]; do
  case "$1" in
    --kuiva|--aja) TILA=$1; shift ;;
    --lataa-taulu) LATAA=1; shift ;;
    --asetukset) ASETUKSET=${2:-}; [ -n "$ASETUKSET" ] || parametrivirhe "--asetukset vaatii tiedoston"; shift 2 ;;
    *) echo "tuntematon: $1"; exit 2 ;;
  esac
done
lue_asetukset

: "${OHJAUSSILTA:?OHJAUSSILTA puuttuu}" "${AJOSILTA:?AJOSILTA puuttuu}" "${KOHDESILTA:?KOHDESILTA puuttuu}"
: "${OHJAUS_IP:?OHJAUS_IP puuttuu}" "${OHJAUS_GW:?OHJAUS_GW puuttuu}"
: "${AJO_IP:?AJO_IP puuttuu}" "${AJO_GW:?AJO_GW puuttuu}"
: "${KOHDE_IP:?KOHDE_IP puuttuu}" "${KOHDE_GW:?KOHDE_GW puuttuu}"
: "${VALITTAJA_PORTTI:?VALITTAJA_PORTTI puuttuu}"
: "${VARATUT:?VARATUT puuttuu (isannan tunnetut verkot, asetustiedosto)}"
vaadi_osoite NIMIPALVELIN
for r in $VARATUT; do
  [[ $r =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]] || parametrivirhe "VARATUT: '$r' ei ole muotoa a.b.c.d/nn"
done
ULOSSILTA=${ULOSSILTA:-vmbr0}
MERKKI="luo-ajoverkko.sh"
IF_TIEDOSTO=/etc/network/interfaces.d/aivo-ajoverkko
NFT_TIEDOSTO="/etc/${NFT_TAULU//_/-}.nft"
SILLAT="$OHJAUSSILTA $AJOSILTA $KOHDESILTA"
# Tunnetut verkot tulevat asetuksesta VARATUT (tonylle.md, kontit-nat-siirto-2026-11.md,
# hiekkalaatikko/README.md). Lisaksi ajohetkella tarkistetaan isannan osoitteet, reitit ja interfaces.
VARATUT_SILLAT="vmbr0 vmbr1 vmbr2 vmbr3 vmbr4 $ULOSSILTA"

trap '' HUP   # ennen aloita-kutsua, jotta myos lokin tee perii taman (aja silti mieluiten tmuxissa)
aloita luo-ajoverkko
MUUTOS=""        # 1 kun ensimmainen muutos on tehty
NOSTETUT=""      # sillat, joille ifup ajettiin
peru_omat() {
  echo "== AUTOMAATTINEN PERUUTUS: poistetaan vain taman ajon muutokset"
  local s
  for s in $NOSTETUT; do
    ifdown "$s" || echo "HUOM: ifdown $s epaonnistui"
  done
  local jaljella=""
  for s in $SILLAT; do
    if [ -e "/sys/class/net/$s" ]; then jaljella="$jaljella $s"; fi
  done
  if [ -n "$jaljella" ]; then
    # Taulu jatetaan, jotta ylhaalla olevat sillat pysyvat rajattuina.
    for s in $jaljella; do sysctl -q -w "net.ipv4.conf.$s.forwarding=0" || true; done
    echo "HUOM: sillat$jaljella ovat yha olemassa (forwarding=0). Taulu ja tiedostot jatettiin. Aja peru-ajoverkko.sh --kuiva."
    return 0
  fi
  if grep -q "$MERKKI" <<<"$(nft list table inet "$NFT_TAULU" 2>/dev/null || true)"; then
    nft delete table inet "$NFT_TAULU" || echo "HUOM: taulun poisto epaonnistui"
  fi
  if [ -n "${IF_LUOTU:-}" ]; then rm -f "$IF_TIEDOSTO"; fi
  if [ -n "${NFT_LUOTU:-}" ]; then rm -f "$NFT_TIEDOSTO"; fi
  echo "Peruutettu. Varmuuskopio: ${VARMUUS:-ei}"
}
trap 'r=$?; if [ -n "${TMPD:-}" ]; then rm -rf "$TMPD"; fi; if [ $r != 0 ] && [ -n "$MUUTOS" ] && [ -z "$KUIVA" ]; then peru_omat; fi; lopeta_loki; exit $r' EXIT

# ---------- osoitelaskenta ----------
ip2int() {
  local IFS=. a b c d
  read -r a b c d <<<"$1"
  echo $(( (a << 24) | (b << 16) | (c << 8) | d ))
}
int2ip() {
  local n=$1
  echo "$(( (n >> 24) & 255 )).$(( (n >> 16) & 255 )).$(( (n >> 8) & 255 )).$(( n & 255 ))"
}
on_ip() {
  local o='(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
  [[ $1 =~ ^$o\.$o\.$o\.$o$ ]]
}
# verkko <osoite> <peite> -> verkko-osoite kokonaislukuna
verkko() {
  local n p m
  n=$(ip2int "$1"); p=$2
  m=$(( p == 0 ? 0 : (0xFFFFFFFF << (32 - p)) & 0xFFFFFFFF ))
  echo $(( n & m ))
}
# paallekkain <a/p> <b/q>: 0 jos alueet leikkaavat
paallekkain() {
  local a=${1%/*} p=${1#*/} b=${2%/*} q=${2#*/} m
  m=$(( p < q ? p : q ))
  [ "$(verkko "$a" "$m")" = "$(verkko "$b" "$m")" ]
}

# tarkista_pari NIMI IP/PEITE GW -> asettaa ${NIMI}_VERKKO (verkko/peite)
tarkista_pari() {
  local nimi=$1 ipp=$2 gw=$3 ip p n v b
  [[ $ipp == */* ]] || virhe "$nimi: '$ipp' ilman peitetta (muoto 10.x.y.z/24)"
  ip=${ipp%/*}; p=${ipp#*/}
  on_ip "$ip" || virhe "$nimi: '$ip' ei ole IPv4-osoite"
  on_ip "$gw" || virhe "$nimi: yhdyskaytava '$gw' ei ole IPv4-osoite"
  [[ $p =~ ^[0-9]+$ ]] && [ "$p" -ge 16 ] && [ "$p" -le 30 ] || virhe "$nimi: peite /$p (sallittu 16-30)"
  v=$(verkko "$ip" "$p")
  [ "$v" = "$(verkko "$gw" "$p")" ] || virhe "$nimi: $gw ei ole samassa aliverkossa kuin $ipp"
  [ "$ip" != "$gw" ] || virhe "$nimi: kontti ja isanta samalla osoitteella"
  b=$(( v | ((1 << (32 - p)) - 1) ))
  for n in "$ip" "$gw"; do
    [ "$(ip2int "$n")" != "$v" ] && [ "$(ip2int "$n")" != "$b" ] || virhe "$nimi: $n on verkko- tai yleislahetysosoite"
  done
  if ! paallekkain "$(int2ip "$v")/$p" 10.0.0.0/8; then
    # Esimerkkitiedoston RFC 5737 -osoitteet kelpaavat vain kuiva-ajoon.
    if [ -n "$KUIVA" ] && [ "$p" -ge 24 ] && dokumentaatio_ip "$ip" && dokumentaatio_ip "$gw"; then
      huom "$nimi: esimerkkiosoite (RFC 5737), kelpaa vain kuiva-ajoon"
    else
      virhe "$nimi: aliverkon pitaa olla 10.0.0.0/8:n sisalla"
    fi
  fi
  printf -v "${nimi}_VERKKO" '%s/%s' "$(int2ip "$v")" "$p"
  echo "OK $nimi: kontti $ipp, isanta $gw, aliverkko $(int2ip "$v")/$p"
}

echo "== 1 parametrit (aina)"
for s in $SILLAT; do
  [[ $s =~ ^vmbr[0-9]{1,4}$ ]] || virhe "sillan nimi '$s' ei kelpaa (muoto vmbrN)"
  for v in $VARATUT_SILLAT; do
    [ "$s" != "$v" ] || virhe "silta $s on varattu (vmbr0-4 ja ULOSSILTA)"
  done
done
[ "$OHJAUSSILTA" != "$AJOSILTA" ] && [ "$AJOSILTA" != "$KOHDESILTA" ] && [ "$OHJAUSSILTA" != "$KOHDESILTA" ] \
  || virhe "sillat eivat ole kolme eri nimea"
[[ $ULOSSILTA =~ ^vmbr[0-9]{1,4}$ ]] || virhe "ULOSSILTA '$ULOSSILTA' ei kelpaa"
[[ $VALITTAJA_PORTTI =~ ^[1-9][0-9]{0,4}$ ]] && [ "$VALITTAJA_PORTTI" -le 65535 ] \
  || virhe "VALITTAJA_PORTTI '$VALITTAJA_PORTTI' ei kelpaa"
[[ $NFT_TAULU =~ ^[a-z][a-z0-9_]{0,30}$ ]] || virhe "NFT_TAULU '$NFT_TAULU' ei kelpaa"
[[ $NFT_ASENNUS =~ ^[a-z][a-z0-9_]{0,30}$ ]] || virhe "NFT_ASENNUS '$NFT_ASENNUS' ei kelpaa"
case "$NFT_TAULU" in konttiverkko|aivo_hakuverkko) virhe "NFT_TAULU $NFT_TAULU on olemassa oleva taulu";; esac
tarkista_ct_numero "$CT_122"
tarkista_pari OHJAUS "$OHJAUS_IP" "$OHJAUS_GW"
tarkista_pari AJO "$AJO_IP" "$AJO_GW"
tarkista_pari KOHDE "$KOHDE_IP" "$KOHDE_GW"
if paallekkain "$OHJAUS_VERKKO" "$AJO_VERKKO"; then virhe "OHJAUS ja AJO aliverkot paallekkain"; fi
if paallekkain "$OHJAUS_VERKKO" "$KOHDE_VERKKO"; then virhe "OHJAUS ja KOHDE aliverkot paallekkain"; fi
if paallekkain "$AJO_VERKKO" "$KOHDE_VERKKO"; then virhe "AJO ja KOHDE aliverkot paallekkain"; fi
for u in $OHJAUS_VERKKO $AJO_VERKKO $KOHDE_VERKKO; do
  for r in $VARATUT; do
    if paallekkain "$u" "$r"; then virhe "aliverkko $u on paallekkain tunnetun verkon $r kanssa (vmbr1-4 tai tailnet)"; fi
  done
done
echo "OK aliverkot erilliset eivatka paallekkain tunnettujen verkkojen kanssa"
IP122=${OHJAUS_IP%/*}; AJO=${AJO_IP%/*}; KOHDE=${KOHDE_IP%/*}

echo "== 2 tilan tarkistukset (vain luku)"
if voi_tarkistaa "isannan tila"; then
  for k in ip nft ifup ifdown sysctl; do
    command -v "$k" >/dev/null 2>&1 || virhe "komento $k puuttuu"
  done
  mountpoint -q /etc/pve && [ -d /etc/pve/nodes ] || virhe "/etc/pve ei ole liitettyna (pve-cluster?) - konttien asetuksia ei voi tarkistaa"
  grep -qE '^[[:space:]]*source(-directory)?[[:space:]]+/etc/network/interfaces\.d' /etc/network/interfaces \
    || virhe "/etc/network/interfaces ei lue interfaces.d-kansiota"
  echo "OK interfaces lukee interfaces.d:n"
  if [ -n "$LATAA" ]; then
    # Lataa-tila: sillat, taulu ja tiedostot PITAA olla olemassa (ladataan uudelleen, ei luoda).
    for s in $SILLAT; do
      [ -e "/sys/class/net/$s" ] || virhe "silta $s puuttuu - aja ensin luo-ajoverkko.sh --aja (lataa-tila ei luo siltoja)"
    done
    nft list table inet "$NFT_TAULU" >/dev/null 2>&1 || virhe "taulu inet $NFT_TAULU puuttuu - ei mitaan ladattavaa (aja luo-ajoverkko.sh --aja)"
    grep -q "$MERKKI" <<<"$(nft list table inet "$NFT_TAULU")" || virhe "taulu inet $NFT_TAULU ei ole luo-ajoverkko.sh:n tekema - ei kosketa"
    [ -e "$NFT_TIEDOSTO" ] || virhe "$NFT_TIEDOSTO puuttuu"
    [ -e "$IF_TIEDOSTO" ] || virhe "$IF_TIEDOSTO puuttuu"
    grep -qE " dev $ULOSSILTA( |$)" <<<"$(ip -4 route show default)" || virhe "oletusreitti ei kulje sillan $ULOSSILTA kautta"
    echo "OK lataa-tila: sillat $SILLAT, taulu inet $NFT_TAULU ja tiedostot olemassa; oletusreitti $ULOSSILTA"
  else
  # Sillat vapaita: ei linkkia eika mainintaa asetuksissa.
  for s in $SILLAT; do
    [ ! -e "/sys/class/net/$s" ] || virhe "silta/liitanta $s on jo olemassa"
    if grep -rqsE "(^|[^0-9A-Za-z])$s([^0-9]|$)" /etc/network/interfaces /etc/network/interfaces.d/; then
      virhe "$s mainitaan jo verkkoasetuksissa"
    fi
    # silta_viitattu (yhteiset.sh) kayttaa nullglobia: ilman sita tarkistus ei laukea isannalla,
    # jolla ei ole virtuaalikoneita (grep palauttaa 2 osumasta huolimatta).
    rc=0; silta_viitattu "$s" || rc=$?
    case "$rc" in
      0) virhe "jokin kontti tai virtuaalikone viittaa jo siltaan $s (tiedostot yllä)" ;;
      1) ;;
      *) virhe "konttien asetuksia ei voitu lukea (siltaviittaus $s)" ;;
    esac
  done
  echo "OK sillat $SILLAT vapaita"
  # Aliverkot vapaita: isannan osoitteet, reitit (kaikki taulut) ja interfaces-tiedostojen address-rivit.
  kaytossa=$( { ip -4 -o addr show | awk '{print $4}'
               ip -4 route show table all | awk '$1 ~ /^[0-9.]+(\/[0-9]+)?$/ {print $1}'
               grep -rhsE '^[[:space:]]*address[[:space:]]+[0-9.]+/[0-9]+' /etc/network/interfaces /etc/network/interfaces.d/ \
                 | awk '{print $2}' || true; } | sort -u)
  for u in $OHJAUS_VERKKO $AJO_VERKKO $KOHDE_VERKKO; do
    while read -r k; do
      [ -n "$k" ] || continue
      [[ $k == */* ]] || k="$k/32"
      [ "${k#*/}" -ge 8 ] || continue   # oletusreitti ja hyvin laajat reitit eivat ole aliverkkoja
      if paallekkain "$u" "$k"; then virhe "aliverkko $u on paallekkain kaytossa olevan $k kanssa"; fi
    done <<<"$kaytossa"
  done
  echo "OK aliverkot vapaita (osoitteet, reitit, interfaces)"
  # ULOSSILTA on oletusreitin liitanta.
  grep -qE " dev $ULOSSILTA( |$)" <<<"$(ip -4 route show default)" || virhe "oletusreitti ei kulje sillan $ULOSSILTA kautta"
  echo "OK oletusreitti $ULOSSILTA"
  # Taulua eika tiedostoja ole ennestaan.
  if nft list table inet "$NFT_TAULU" >/dev/null 2>&1; then virhe "taulu inet $NFT_TAULU on jo olemassa"; fi
  [ ! -e "$IF_TIEDOSTO" ] || virhe "$IF_TIEDOSTO on jo olemassa"
  [ ! -e "$NFT_TIEDOSTO" ] || virhe "$NFT_TIEDOSTO on jo olemassa"
  echo "OK taulua inet $NFT_TAULU ja tiedostoja ei ole"
  fi
  # Isannan reititys: globaali ip_forward pysyy 0, ULOSSILTA paluuliikenteelle.
  echo "isanta ip_forward=$(sysctl -n net.ipv4.ip_forward) $ULOSSILTA.forwarding=$(sysctl -n "net.ipv4.conf.$ULOSSILTA.forwarding")"
  [ "$(sysctl -n "net.ipv4.conf.$ULOSSILTA.forwarding")" = 1 ] \
    || huom "$ULOSSILTA.forwarding=0: asennusikkunan paluuliikenne ei kulje (skripti ei muuta sita)"
  if systemctl is-enabled nftables.service >/dev/null 2>&1; then
    huom "nftables.service on kaytossa: sen uudelleenkaynnistys poistaisi taulun. Ala kaynnista sita uudelleen."
  fi
  if [ -d /sys/module/br_netfilter ]; then huom "br_netfilter on ladattu (yksi kontti per silta, ei vaikuta rajaukseen)"; fi
  # Kontti 122: olemassa, kaynnissa, ei lukkoa, tilannekuvien listaus toimii, reititys pois.
  tarkista_olemassa "$CT_122"
  tarkista_lukko "$CT_122"
  pct listsnapshot "$CT_122" >/dev/null || virhe "CT$CT_122 tilannekuvien listaus epaonnistui"
  echo "OK CT$CT_122 tilannekuvat luettavissa"
  pct status "$CT_122" | grep -q 'status: running' || virhe "CT$CT_122 ei ole kaynnissa: ip_forward-arvoa ei voi tarkistaa"
  f=$(pct exec "$CT_122" -- sysctl -n net.ipv4.ip_forward)
  [ "$f" = 0 ] || virhe "CT$CT_122: net.ipv4.ip_forward=$f (pitaa olla 0, koska kontissa on Tailscale)"
  f=$(pct exec "$CT_122" -- sh -c 'cat /proc/sys/net/ipv4/conf/*/forwarding' | sort -u | tr '\n' ' ')
  [ "$f" = "0 " ] || virhe "CT$CT_122: jonkin liitannan forwarding ei ole 0 ($f)"
  f=$(pct exec "$CT_122" -- sh -c 'cat /proc/sys/net/ipv6/conf/*/forwarding 2>/dev/null || echo 0' | sort -u | tr '\n' ' ')
  [ "$f" = "0 " ] || virhe "CT$CT_122: IPv6-forwarding ei ole 0 ($f)"
  echo "OK CT$CT_122 ip_forward=0 ja kaikki liitannat forwarding=0 (IPv4 ja IPv6)"
fi

echo "== 3 tiedostot (luonnos valiaikaiseen tiedostoon)"
TMPD=$(mktemp -d /tmp/aivo-ajoverkko.XXXXXX)
KIELLETYT4="0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.168.0.0/16, 198.18.0.0/15, 224.0.0.0/4, 240.0.0.0/4"
S="\"$OHJAUSSILTA\", \"$AJOSILTA\", \"$KOHDESILTA\""
cat >"$TMPD/taulu.nft" <<EOF
# $MERKKI $(date -Is): Aivon ajoverkko. Ladataan siltojen post-up-rivilla. Poisto: peru-ajoverkko.sh
# Sallittu vain: CT$CT_122 ($IP122) -> valittaja $AJO:$VALITTAJA_PORTTI/tcp, ajokontti $AJO -> kohde $KOHDE,
# asennusikkuna (joukko $NFT_ASENNUS) ajokontista internetiin TCP 80/443 ja $NIMIPALVELIN:53. Muu pois.
table inet $NFT_TAULU
delete table inet $NFT_TAULU
table inet $NFT_TAULU {
	set $NFT_ASENNUS {
		type ipv4_addr
		flags timeout
		timeout 1h
		comment "$MERKKI: asennusikkuna, alkiot vanhenevat itsestaan"
	}

	set kohde {
		type ipv4_addr
		flags timeout
		timeout 2h
		comment "$MERKKI: kohde-salli (valtuutetut pentest-kohteet), alkiot vanhenevat itsestaan"
	}

	chain forward {
		type filter hook forward priority filter; policy accept;
		iifname { $S } ct state invalid counter drop
		oifname { $S } ct state invalid counter drop
		iifname "$OHJAUSSILTA" oifname "$AJOSILTA" ip saddr $IP122 ip daddr $AJO tcp dport $VALITTAJA_PORTTI ct state new,established counter accept comment "122 -> valittaja"
		iifname "$AJOSILTA" oifname "$OHJAUSSILTA" ip saddr $AJO ip daddr $IP122 ct direction reply ct state established,related accept comment "valittaja -> 122 paluu"
		iifname "$AJOSILTA" oifname "$KOHDESILTA" ip saddr $AJO ip daddr $KOHDE ct state new,established,related counter accept comment "ajo -> kohde"
		iifname "$KOHDESILTA" oifname "$AJOSILTA" ip saddr $KOHDE ip daddr $AJO ct direction reply ct state established,related accept comment "kohde -> ajo paluu"
		iifname "$AJOSILTA" oifname "$ULOSSILTA" ip saddr $AJO ip saddr @$NFT_ASENNUS ip daddr != { $KIELLETYT4 } tcp dport { 80, 443 } ct state new,established counter accept comment "asennusikkuna 80/443"
		iifname "$AJOSILTA" oifname "$ULOSSILTA" ip saddr $AJO ip saddr @$NFT_ASENNUS ip daddr $NIMIPALVELIN udp dport 53 counter accept comment "asennusikkuna nimipalvelu"
		iifname "$ULOSSILTA" oifname "$AJOSILTA" ip daddr $AJO ip daddr @$NFT_ASENNUS ct direction reply ct state established,related accept comment "asennusikkuna paluu"
		iifname "$AJOSILTA" oifname "$ULOSSILTA" ip saddr $AJO ip daddr @kohde ip daddr != { $KIELLETYT4 } tcp dport { 80, 443 } ct state new,established counter accept comment "kohde-salli 80/443 (vain sallitut kohde-IP:t)"
		iifname "$ULOSSILTA" oifname "$AJOSILTA" ip saddr @kohde ip daddr $AJO ct direction reply ct state established,related accept comment "kohde-salli paluu"
		iifname { $S } counter drop comment "$MERKKI: muu silloista pois"
		oifname { $S } counter drop comment "$MERKKI: muu siltoihin pois"
	}

	chain input {
		type filter hook input priority filter; policy accept;
		iifname { $S } counter drop comment "sillat eivat paase isantaan"
	}

	chain postrouting {
		type nat hook postrouting priority srcnat; policy accept;
		ip saddr $AJO ip saddr @$NFT_ASENNUS oifname "$ULOSSILTA" masquerade comment "vain asennusikkuna"
		ip saddr $AJO ip daddr @kohde ip daddr != { $KIELLETYT4 } oifname "$ULOSSILTA" masquerade comment "kohde-salli"
	}
}
EOF
silta_lohko() {
  local s=$1 osoite=$2
  printf 'auto %s\niface %s inet static\n\taddress %s\n\tbridge-ports none\n\tbridge-stp off\n\tbridge-fd 0\n' "$s" "$s" "$osoite"
  # IPv6 pois silloilta: ei linkkiosoitetta eika vihamielisen kontin RA-mainoksia isannalle.
  printf '\tpre-up sysctl -q -w net.ipv6.conf.%s.disable_ipv6=1 || true\n' "$s"
  printf '\tpost-up sysctl -q -w net.ipv6.conf.%s.disable_ipv6=1 net.ipv6.conf.%s.accept_ra=0\n' "$s" "$s"
  # Jos taulu ei lataudu, silta lasketaan alas: ilman taulua silloista paasisi isantaan.
  printf '\tpost-up nft -f %s && sysctl -q -w net.ipv4.conf.%s.forwarding=1 || { sysctl -q -w net.ipv4.conf.%s.forwarding=0; ip link set dev %s down; false; }\n' "$NFT_TIEDOSTO" "$s" "$s" "$s"
  # Taulua ei poisteta yhden sillan alasajossa: muut sillat jaisivat ilman rajoja. Poisto: peru-ajoverkko.sh.
  printf '\tpre-down sysctl -q -w net.ipv4.conf.%s.forwarding=0\n\n' "$s"
}
{
  echo "# $MERKKI $(date -Is): Aivon ajoverkko, ei fyysista porttia. Poisto: peru-ajoverkko.sh"
  echo "# taulu=$NFT_TAULU tiedosto=$NFT_TIEDOSTO"
  silta_lohko "$OHJAUSSILTA" "$OHJAUS_GW/${OHJAUS_VERKKO#*/}"
  silta_lohko "$AJOSILTA" "$AJO_GW/${AJO_VERKKO#*/}"
  silta_lohko "$KOHDESILTA" "$KOHDE_GW/${KOHDE_VERKKO#*/}"
} >"$TMPD/interfaces"
echo "--- $NFT_TIEDOSTO"; cat "$TMPD/taulu.nft"
echo "--- $IF_TIEDOSTO"; cat "$TMPD/interfaces"
if command -v nft >/dev/null 2>&1 && [ "$(id -u)" = 0 ]; then
  nft -c -f "$TMPD/taulu.nft" || virhe "nft -c hylkasi taulun"
  echo "OK nft -c hyvaksyi taulun"
else
  echo "OHITETTU: nft -c (ei nft:ta tai ei rootia tassa koneessa)"
fi

if [ -n "$KUIVA" ]; then
  if [ -n "$LATAA" ]; then
    echo "== KUIVA (lataa-taulu): taulua ei ladattu. Ajossa (--lataa-taulu --aja):"
    echo "KUIVA + varmuuskopio $AIVO_KONTIT_DIR/ajoverkko/ennen-<aika>/ (nykyinen taulu, nft-tiedosto, ip, reitit, muut taulut)"
    echo "KUIVA + install -m 0644 taulu.nft $NFT_TIEDOSTO   (vain nft-tiedosto; interfaces ja sillat ennallaan)"
    echo "KUIVA + nft -f $NFT_TIEDOSTO   (atominen: table; delete table; table - ei katkoa, kontit ennallaan)"
    echo "KUIVA + EI ifup (siltoja ei nosteta eika kontteja kosketa)"
    echo "KUIVA + tarkistukset: sillat yha olemassa + forwarding=1, taulu ladattu, joukot $NFT_ASENNUS ja kohde, muut taulut/reitit/ip_forward ennallaan"
    if command -v nft >/dev/null 2>&1 && [ "$(id -u)" = 0 ] && nft list table inet "$NFT_TAULU" >/dev/null 2>&1; then
      if nft list table inet "$NFT_TAULU" | grep -q 'kohde'; then
        echo "HUOM: elava taulu sisaltaa jo 'kohde'-viittauksia; lataus korvaa taulun yllaolevalla."
      else
        echo "Elava taulu EI sisalla kohde-joukkoa; lataus lisaa sen seka kohde-salli forward/masquerade-rivit."
      fi
    fi
    rm -rf "$TMPD"
    echo "== valmis (kuiva, lataa-taulu) $(date -Is). Loki $LOKI"
    exit 0
  fi
  echo "== KUIVA: muutoksia ei tehty. Ajossa seuraavat vaiheet:"
  echo "KUIVA + varmuuskopio $AIVO_KONTIT_DIR/ajoverkko/ennen-<aika>/ (interfaces, ip, reitit, nft, iptables-legacy, sysctl)"
  echo "KUIVA + install -m 0644 taulu.nft $NFT_TIEDOSTO; install -m 0644 interfaces $IF_TIEDOSTO"
  echo "KUIVA + nft -f $NFT_TIEDOSTO"
  echo "KUIVA + ifup $SILLAT"
  echo "KUIVA + tarkistukset: sillat ja osoitteet, ei portteja, forwarding=1, taulu, muut taulut ja reitit ennallaan, CT$CT_122 ip_forward=0"
  rm -rf "$TMPD"
  echo "== valmis (kuiva) $(date -Is). Loki $LOKI"
  exit 0
fi

echo "== 4 varmuuskopio ennen muutosta"
VARMUUS="$AIVO_KONTIT_DIR/ajoverkko/ennen-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$VARMUUS"; chmod 700 "$AIVO_KONTIT_DIR/ajoverkko"
cp -a /etc/network/interfaces "$VARMUUS/interfaces"
ls -la /etc/network/interfaces.d/ >"$VARMUUS/interfaces.d.lista"
ip -br addr >"$VARMUUS/ip-addr.txt"
ip -4 route show table all >"$VARMUUS/reitit.txt"
nft -s list ruleset >"$VARMUUS/nft-ruleset.txt"
if command -v iptables-legacy-save >/dev/null 2>&1; then iptables-legacy-save >"$VARMUUS/iptables-legacy.txt"; fi
sysctl -a 2>/dev/null | grep -E '^net\.ipv4\.(ip_forward|conf\.[^.]+\.forwarding) ' >"$VARMUUS/forwarding.txt" || true
muut_taulut() {
  nft list tables | awk -v t="$NFT_TAULU" '!($2 == "inet" && $3 == t) {print $2, $3}' | sort | while read -r p t; do
    echo "## $p $t"; nft -s list table "$p" "$t"
  done
}
muut_taulut >"$VARMUUS/muut-taulut.txt"
ip -4 route show default >"$VARMUUS/oletusreitti.txt"
for f in interfaces ip-addr.txt nft-ruleset.txt muut-taulut.txt oletusreitti.txt; do
  [ -s "$VARMUUS/$f" ] || virhe "varmuuskopio $f on tyhja - ei jatketa"
done
IPF_ENNEN=$(sysctl -n net.ipv4.ip_forward)
echo "OK varmuuskopio $VARMUUS"

echo "== 5 muutos"
if [ -n "$LATAA" ]; then
  # Lataa-tila: korvaa vain nft-tiedosto ja lataa taulu atomisesti. Sillat, kontit ja interfaces ennallaan.
  # Ei aseteta MUUTOS/NFT_LUOTU/IF_LUOTU: peru_omat EI saa koskea olemassa oleviin siltoihin/tiedostoihin.
  cp -a "$NFT_TIEDOSTO" "$VARMUUS/nft-tiedosto-ennen.nft"
  install -m 0644 -o root -g root "$TMPD/taulu.nft" "$NFT_TIEDOSTO"
  rm -rf "$TMPD"
  if ! nft -f "$NFT_TIEDOSTO"; then
    echo "HUOM: nft -f hylkasi taulun (elava taulu sailyi atomisuuden ansiosta). Palautetaan edellinen nft-tiedosto."
    cp -a "$VARMUUS/nft-tiedosto-ennen.nft" "$NFT_TIEDOSTO"
    nft -f "$NFT_TIEDOSTO" || echo "HUOM: palautetun taulun lataus epaonnistui - tarkista kasin (varmuuskopio $VARMUUS)"
    virhe "taulun lataus epaonnistui; edellinen nft-tiedosto palautettu"
  fi
  echo "OK taulu ladattu uudelleen tiedostosta $NFT_TIEDOSTO (sillat ja kontit ennallaan)"
else
  MUUTOS=1
  install -m 0644 -o root -g root "$TMPD/taulu.nft" "$NFT_TIEDOSTO"; NFT_LUOTU=1
  install -m 0644 -o root -g root "$TMPD/interfaces" "$IF_TIEDOSTO"; IF_LUOTU=1
  rm -rf "$TMPD"
  aja nft -f "$NFT_TIEDOSTO"
  for s in $SILLAT; do
    NOSTETUT="$NOSTETUT $s"
    aja ifup "$s"
  done
fi

echo "== 6 tarkistukset muutoksen jalkeen"
tarkista_uusi_silta() {
  local s=$1 osoite=$2 portit
  [ -e "/sys/class/net/$s" ] || virhe "silta $s puuttuu ifupin jalkeen"
  ip -4 -o addr show dev "$s" | grep -q " $osoite " || virhe "sillalla $s ei ole osoitetta $osoite"
  portit=$(ls "/sys/class/net/$s/brif" 2>/dev/null || true)
  [ -z "$portit" ] || virhe "sillassa $s on portteja: $portit"
  [ "$(sysctl -n "net.ipv4.conf.$s.forwarding")" = 1 ] || virhe "$s.forwarding ei ole 1 (taulun lataus post-up-rivilla epaonnistui?)"
  [ "$(sysctl -n "net.ipv6.conf.$s.disable_ipv6")" = 1 ] || virhe "$s: IPv6 ei ole pois paalta"
  echo "OK $s: $osoite, ei portteja, forwarding=1, IPv6 pois"
}
if [ -n "$LATAA" ]; then
  # Lataa-tila: sillat ovat ennallaan ja niissa on konttiportteja (ei tarkisteta portittomuutta).
  for s in $SILLAT; do
    [ -e "/sys/class/net/$s" ] || virhe "silta $s katosi latauksen aikana"
    [ "$(sysctl -n "net.ipv4.conf.$s.forwarding")" = 1 ] || virhe "$s.forwarding ei ole 1 latauksen jalkeen"
  done
  echo "OK sillat $SILLAT yha olemassa, forwarding=1 (kontit ja portit ennallaan)"
else
  tarkista_uusi_silta "$OHJAUSSILTA" "$OHJAUS_GW/${OHJAUS_VERKKO#*/}"
  tarkista_uusi_silta "$AJOSILTA" "$AJO_GW/${AJO_VERKKO#*/}"
  tarkista_uusi_silta "$KOHDESILTA" "$KOHDE_GW/${KOHDE_VERKKO#*/}"
fi
grep -q "$MERKKI" <<<"$(nft list table inet "$NFT_TAULU")" || virhe "taulu inet $NFT_TAULU puuttuu tai ilman merkkia"
nft list set inet "$NFT_TAULU" "$NFT_ASENNUS" >/dev/null || virhe "joukko $NFT_ASENNUS puuttuu"
nft list set inet "$NFT_TAULU" kohde >/dev/null || virhe "joukko kohde puuttuu"
echo "OK taulu inet $NFT_TAULU ja joukko $NFT_ASENNUS"
[ "$(sysctl -n net.ipv4.ip_forward)" = "$IPF_ENNEN" ] || virhe "isannan ip_forward muuttui"
muut_taulut | diff -u "$VARMUUS/muut-taulut.txt" - || virhe "muut nft-taulut muuttuivat"
ip -4 route show default | diff -u "$VARMUUS/oletusreitti.txt" - || virhe "oletusreitti muuttui"
echo "OK muut taulut, oletusreitti ja ip_forward=$IPF_ENNEN ennallaan"
f=$(pct exec "$CT_122" -- sysctl -n net.ipv4.ip_forward)
[ "$f" = 0 ] || virhe "CT$CT_122 ip_forward=$f"
echo "OK CT$CT_122 ip_forward=0"
MUUTOS=""   # valmis: ei automaattista peruutusta enaa

echo "== valmis $(date -Is). Sillat $SILLAT, taulu inet $NFT_TAULU. Varmuuskopio $VARMUUS. Loki $LOKI"
if [ -n "$LATAA" ]; then
  echo "Taulu ladattu uudelleen. Seuraavaksi: aja estotestit.sh uudelleen (eristys ehja), kohde-salli.sh --tila."
else
  echo "Seuraavaksi: liita-122.sh (kontin $CT_122 liitanta ohjaussiltaan), luo-ajokontti.sh, luo-kohdekontti.sh, estotestit."
fi
