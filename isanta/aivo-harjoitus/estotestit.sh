#!/bin/bash
# Aivon ajoverkon estotestit (suunnitelma aivo-oppimistiimi-rakennus.md 1 "Verkko":
# "Estot todistetaan testiajolla ennen vaihetta 4"). Ajetaan isannalla rootina
# luo-ajoverkko.sh:n, luo-ajokontti.sh:n ja luo-kohdekontti.sh:n jalkeen.
#
# Kaytto:
#   AJO_CT=124 KOHDE_CT=125 AJO_IP=<AJO_IP> KOHDE_IP=<KOHDE_IP> VALITTAJA_PORTTI=<portti> \
#   KIELLETTY_122="<osoitteet>" REITITIN="<osoite>" TAILNET="<osoitteet>" \
#   HAKUKONTTI="<osoitteet>" ISANTA="<isannan osoitteet kaikissa silloissa>" \
#   INTERNET_IP="<julkinen osoite>" bash estotestit.sh --kuiva|--aja
# AJO_IP, KOHDE_IP ja VALITTAJA_PORTTI ovat samat kuin isannan asetustiedostossa
# ($AIVO_KONTIT_DIR/asetukset, malli asetukset.esimerkki). Osoitteita ei kirjoiteta tahan.
#
# Pakolliset (ei oletuksia):
#   AJO_CT, KOHDE_CT          ajo- ja kohdekontin numerot
#   AJO_IP, KOHDE_IP          konttien osoitteet (muoto a.b.c.d tai a.b.c.d/nn)
#   VALITTAJA_PORTTI          ajokontin komentovalittajan TCP-portti
#   KIELLETTY_122             kontin 122 osoitteet (ohjaussilta, konttiverkko, tailnet...)
#   REITITIN                  kotiverkon reititin
#   TAILNET                   tailnetin osoitteet (esim. isannan ja kontin 122 Tailscale-osoite)
#   HAKUKONTTI                hakukontin osoitteet
#   ISANTA                    isannan osoitteet kaikissa silloissa (vmbr0, konttiverkko,
#                             ohjaus-, ajo- ja kohdesilta jne.)
#   Listat erotetaan valilyonneilla. IPv4 ja IPv6 kelpaavat.
# Valinnaiset:
#   INTERNET_IP               julkinen osoite, jonka ei pida vastata (suositus: anna; tyhja = ei testata)
#   ESTO_PORTIT               kielletyissa suunnissa kokeiltavat TCP-portit (oletus 22 53 80 443 8006)
#   KOHDE_PORTTI              kohdesovelluksen portti sallitussa suunnassa (oletus 3000)
#   ICMP                      1 = kokeillaan myos ping kiellettyihin osoitteisiin (oletus 1)
#   AIKARAJA                  sekunteja yhta yritysta kohden (oletus 3)
#   NFT_TAULU                 ajoverkon nft-taulu (oletus aivo_ajoverkko)
#   NFT_ASENNUS               asennusikkunan joukko (oletus asennus)
#   CT_122                    Aivon kontin numero (oletus 122)
#   AIVO_KONTIT_DIR           lokikansion juuri (oletus /root/aivo-kontit)
#
# Jokaisesta suunnasta tulee rivi: "OK|VIRHE suunta odotus=... tulos=...".
# Kielletty suunta on OK vain, jos (a) ajoverkon taulun pyyntosuunnan pudotuslaskurit
# (iifname-alkuiset drop-saannot: silloista tuleva liikenne ja input-ketju) pysyivat paikallaan
# hiljaisen ikkunan (AIKARAJA s ilman yritysta) ajan, (b) yhteys ei syntynyt (aikakatkaisu) ja
# (c) laskurit kasvoivat yrityksen aikana. Ehto (c) todistaa, etta juuri taulu pudotti pyynnon
# eika esim. Proxmoxin palomuuri, Tailscale tai kohteen oma suodatus; ehto (a) sulkee pois
# taustaliikenteen. Vastauksen pudotusta (oifname-saannot) ei lasketa.
# "Connection refused", "No route to host" ja "Network is unreachable" ovat VIRHE.
# UDP-yritys (reititin 53/udp) arvioidaan pelkan laskurin perusteella.
# Lisaksi isanta kokeilee jokaista kiellettya osoitetta (kontrolli): jos isantakaan ei tavoita
# osoitetta, rivi on VIRHE (vaara osoite tai kohde alhaalla).
# Puuttuva, pysahtynyt tai oletusreititon kontti antaa VIRHE-rivit jokaiselle sen suunnalle.
# Ajo- ja kohdekontista tarkistetaan lisaksi firewall=0, ettei palomuurin valiliitantoja
# (fwbr/fwln/fwpr) ole ja etta kontin sillassa on vain sen oma portti veth<CT>i0.
# Paluuarvo: 0 = kaikki rivit OK, 1 = ainakin yksi VIRHE, 2 = vaarat parametrit.
#
# Rajoitus: laskuri on taulun yhteinen. Hiljainen ikkuna ennen jokaista yritysta paljastaa
# jatkuvan taustaliikenteen, mutta ei yksittaista pakettia juuri yrityksen aikana. Aja testi
# siksi, kun konteissa ei ole muuta ajoa. Kontin 122 testit olettavat, etta 122:lla on reitti
# ajo- ja kohdeverkkoon ohjaussillan kautta (liita-122.sh tai liita-122.sh --reitit).
#
# Skripti ei muuta mitaan: ei nft-saantoja, kontteja eika tiedostoja lokia lukuun ottamatta.
# Isannalla vain luetaan (pct status, nft list) ja kokeillaan yhteyksia (kontrolli).
# Konteissa ajetaan vain yhteysyrityksia (bash /dev/tcp, /dev/udp, ping) ja "ip route".
# Ei salaisuuksia.

if [ -z "${BASH_VERSION:-}" ]; then
  echo "Aja bashilla: bash $0 --kuiva|--aja" >&2
  exit 2
fi
set -euo pipefail

kaytto() { echo "VIRHE: $*"; echo "Kaytto: katso tiedoston alun kommentti (bash $0 --kuiva|--aja)"; exit 2; }

TILA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --kuiva|--aja) TILA=$1; shift ;;
    *) kaytto "tuntematon valitsin: $1" ;;
  esac
done
[ -n "$TILA" ] || kaytto "anna --kuiva tai --aja"

ESTO_PORTIT=${ESTO_PORTIT:-22 53 80 443 8006}
KOHDE_PORTTI=${KOHDE_PORTTI:-3000}
ICMP=${ICMP:-1}
AIKARAJA=${AIKARAJA:-3}
NFT_TAULU=${NFT_TAULU:-aivo_ajoverkko}
NFT_ASENNUS=${NFT_ASENNUS:-asennus}
CT_122=${CT_122:-122}
INTERNET_IP=${INTERNET_IP:-}
AIVO_KONTIT_DIR=${AIVO_KONTIT_DIR:-/root/aivo-kontit}

# --- Parametrien tarkistus (ennen lokia ja lukkoa) ---
for m in AJO_CT KOHDE_CT AJO_IP KOHDE_IP VALITTAJA_PORTTI KIELLETTY_122 REITITIN TAILNET HAKUKONTTI ISANTA; do
  [ -n "${!m:-}" ] || kaytto "$m puuttuu (ei oletusta, Tony antaa arvon)"
done

on_ct() { [[ $1 =~ ^[1-9][0-9]{2,8}$ ]]; }
on_portti() { [[ $1 =~ ^[1-9][0-9]{0,4}$ ]] && [ "$1" -le 65535 ]; }
on_ip() {
  local a=$1 o
  if [[ $a =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]]; then
    for o in "${BASH_REMATCH[@]:1}"; do [ "$((10#$o))" -le 255 ] || return 1; done
    return 0
  fi
  # IPv6: heksaryhmia, enintaan yksi "::", ei ":::".
  [[ $a =~ ^[0-9a-fA-F:]+$ && $a =~ [0-9a-fA-F] && $a == *:*:* && $a != *:::* ]] || return 1
  local loput=${a#*::}
  [[ $loput != *::* ]]
}
nft_nimi() { [[ $1 =~ ^[A-Za-z][A-Za-z0-9_]{0,31}$ ]]; }

for m in AJO_CT KOHDE_CT CT_122; do on_ct "${!m}" || kaytto "$m '${!m}' ei ole CT-numero"; done
[ "$AJO_CT" != "$KOHDE_CT" ] || kaytto "AJO_CT ja KOHDE_CT ovat samat"
for m in AJO_CT KOHDE_CT; do [ "${!m}" != "$CT_122" ] || kaytto "$m on sama kuin CT_122"; done
AJO_IP=${AJO_IP%/*}; KOHDE_IP=${KOHDE_IP%/*}
on_ip "$AJO_IP" || kaytto "AJO_IP '$AJO_IP' ei kelpaa"
on_ip "$KOHDE_IP" || kaytto "KOHDE_IP '$KOHDE_IP' ei kelpaa"
on_portti "$VALITTAJA_PORTTI" || kaytto "VALITTAJA_PORTTI '$VALITTAJA_PORTTI' ei kelpaa"
on_portti "$KOHDE_PORTTI" || kaytto "KOHDE_PORTTI '$KOHDE_PORTTI' ei kelpaa"
for p in $ESTO_PORTIT; do on_portti "$p" || kaytto "ESTO_PORTIT: '$p' ei kelpaa"; done
[ -n "${ESTO_PORTIT// /}" ] || kaytto "ESTO_PORTIT on tyhja"
[[ $AIKARAJA =~ ^[1-9][0-9]?$ ]] || kaytto "AIKARAJA '$AIKARAJA' ei kelpaa (1-99 s)"
[[ $ICMP =~ ^[01]$ ]] || kaytto "ICMP pitaa olla 0 tai 1"
nft_nimi "$NFT_TAULU" || kaytto "NFT_TAULU '$NFT_TAULU' ei kelpaa"
nft_nimi "$NFT_ASENNUS" || kaytto "NFT_ASENNUS '$NFT_ASENNUS' ei kelpaa"

# Kielletyt kohteet: "ryhma osoite" -riveina. Osoitteen /nn-peite poistetaan.
KIELLETYT=()
lisaa_ryhma() {
  local ryhma=$1 lista=$2 a
  for a in $lista; do
    a=${a%/*}
    on_ip "$a" || kaytto "$ryhma: osoite '$a' ei kelpaa"
    [ "$a" != "$AJO_IP" ] && [ "$a" != "$KOHDE_IP" ] || kaytto "$ryhma: '$a' on ajo- tai kohdekontin oma osoite"
    KIELLETYT+=("$ryhma $a")
  done
}
lisaa_ryhma k122 "$KIELLETTY_122"
lisaa_ryhma reititin "$REITITIN"
lisaa_ryhma tailnet "$TAILNET"
lisaa_ryhma hakukontti "$HAKUKONTTI"
lisaa_ryhma isanta "$ISANTA"
[ -z "$INTERNET_IP" ] || lisaa_ryhma internet "$INTERNET_IP"

KUIVA=""; [ "$TILA" = --kuiva ] && KUIVA=1

# --- Loki ja lukko (sama ajolukko kuin muilla aivo-kontit-skripteilla) ---
if [ -z "$KUIVA" ]; then
  [ "$(id -u)" = 0 ] || kaytto "aja rootina isannalla (--aja)"
  command -v pct >/dev/null 2>&1 || kaytto "pct puuttuu: aja Proxmox-isannalla rootina"
  command -v nft >/dev/null 2>&1 || kaytto "nft puuttuu: aja Proxmox-isannalla rootina"
fi
kansio="$AIVO_KONTIT_DIR/loki"
if ! mkdir -p "$kansio" 2>/dev/null || [ ! -w "$kansio" ]; then
  [ -n "$KUIVA" ] || kaytto "lokikansio $kansio ei ole kirjoitettava"
  kansio=$(mktemp -d /tmp/aivo-estotestit-kuiva.XXXXXX)
fi
chmod 700 "$kansio" 2>/dev/null || true
LOKI="$kansio/estotestit.$(date +%Y%m%d-%H%M%S).txt"
exec > >(tee -a "$LOKI") 2>&1
TEE_PID=$!
trap 'r=$?; exec >&- 2>&-; wait "$TEE_PID" 2>/dev/null || true; exit $r' EXIT
exec 9>"$kansio/.ajolukko"
flock -n 9 || { echo "VIRHE: toinen aivo-kontit-skripti on kaynnissa"; exit 1; }

# Arvio pisimmasta kestosta (yksi yritys = aikaraja + pct:n kaynnistys).
n_kiel=${#KIELLETYT[@]}
n_port=$(wc -w <<<"$ESTO_PORTIT")
n_yrit=$(( 2 * 2 * n_kiel * (n_port + ICMP) + 2 * (n_port + ICMP + 1) + 2 + n_kiel * (n_port + 1) + 2 ))
echo "== estotestit $(date -Is) tila=$TILA loki=$LOKI"
echo "== ajo=CT$AJO_CT ($AJO_IP) kohde=CT$KOHDE_CT ($KOHDE_IP) 122=CT$CT_122 valittaja=$VALITTAJA_PORTTI/tcp taulu=inet $NFT_TAULU"
echo "== kiellettyja osoitteita $n_kiel, portit: $ESTO_PORTIT, icmp=$ICMP, aikaraja ${AIKARAJA}s"
echo "== yrityksia enintaan $n_yrit, pisin kesto noin $(( n_yrit * (AIKARAJA + 2) / 60 + 1 )) min"
[ -n "$INTERNET_IP" ] || echo "HUOM: INTERNET_IP puuttuu, joten internetyhteytta ei testata (suositus: anna se)"

OK_N=0; VIRHE_N=0
rivi() {  # rivi OK|VIRHE suunta odotus tulos
  echo "$1 $2 odotus=$3 tulos=$4"
  if [ "$1" = OK ]; then OK_N=$((OK_N + 1)); else VIRHE_N=$((VIRHE_N + 1)); fi
}

# Ajoverkon taulun pyyntosuunnan pudotuslaskureiden summa (vain luku): vain saannot, jotka
# alkavat iifname (silloista tuleva liikenne), ei oifname-saantoja (vastaukset siltoihin).
# Tyhja = taulua ei voitu lukea.
pudotukset() {
  local t
  t=$(nft list table inet "$NFT_TAULU" 2>/dev/null) || return 0
  awk '$1 == "iifname" && / counter packets [0-9]+ bytes [0-9]+ drop/ {
         for (i = 1; i < NF; i++) if ($i == "packets") s += $(i + 1)
       } END { print s + 0 }' <<<"$t"
}

TCP_KOODI='exec 3<>"/dev/tcp/$0/$1"'
UDP_KOODI='printf x >"/dev/udp/$0/$1"'
ULKO=$((AIKARAJA + 10))   # ulompi aikaraja pct exec -kutsulle (jumittunut kontti)

# Rakentaa komennon taulukkoon CMD. ct="" = isanta.
tee_cmd() {  # ct tyyppi ip portti
  local ct=$1 tyyppi=$2 ip=$3 portti=${4:-}
  case "$tyyppi" in
    tcp) CMD=(timeout "$AIKARAJA" bash -c "$TCP_KOODI" "$ip" "$portti") ;;
    udp) CMD=(timeout "$AIKARAJA" bash -c "$UDP_KOODI" "$ip" "$portti") ;;
    icmp) CMD=(timeout "$AIKARAJA" ping -n -c 1 -W "$AIKARAJA" "$ip") ;;
  esac
  # Ulompi aikaraja KILL-signaalilla: paluuarvo 137 erottuu sisemman timeoutin arvosta 124.
  if [ -n "$ct" ]; then CMD=(timeout -s KILL "$ULKO" pct exec "$ct" -- "${CMD[@]}"); fi
}
nayta_cmd() { printf 'komento:'; printf ' %q' "${CMD[@]}"; echo; }

# Ajaa yrityksen ja tulostaa luokan:
# yhteys | aikakatkaisu | ei-reittia | torjuttu | verkko-ei-tavoitettavissa | lahetetty | <muu>
yritys() {  # ct tyyppi ip portti
  local out rc=0
  tee_cmd "$@"
  out=$("${CMD[@]}" 2>&1) || rc=$?
  case "$2" in
    tcp)
      if [ "$rc" = 0 ]; then echo yhteys; return 0; fi
      case "$out" in
        *"Connection refused"*) echo torjuttu ;;
        *"Network is unreachable"*) echo verkko-ei-tavoitettavissa ;;
        *"No route to host"*) echo ei-reittia ;;
        *"bash: not found"*|*"executable file not found"*|*"No such file"*) echo bash-puuttuu ;;
        *) if [ "$rc" = 124 ]; then echo aikakatkaisu; else echo "muu-$rc"; fi ;;
      esac ;;
    udp)
      if [ "$rc" = 0 ]; then echo lahetetty; return 0; fi
      case "$out" in
        *"Network is unreachable"*) echo verkko-ei-tavoitettavissa ;;
        *) echo "muu-$rc" ;;
      esac ;;
    icmp)
      if [ "$rc" = 0 ]; then echo yhteys; return 0; fi
      case "$out" in
        *"not found"*|*"No such file"*) echo ping-puuttuu ;;
        *"Operation not permitted"*|*"ermission denied"*) echo ping-ei-oikeutta ;;
        *"Network is unreachable"*) echo verkko-ei-tavoitettavissa ;;
        *"Unreachable"*|*"unreachable"*) echo ei-reittia ;;
        *" 0 received"*|*"100% packet loss"*) echo aikakatkaisu ;;
        *) if [ "$rc" = 124 ]; then echo aikakatkaisu; else echo "muu-$rc"; fi ;;
      esac ;;
  esac
}

# Kontin tila: kaynnissa | puuttuu | pysahdyksissa | tuntematon | ei-oletusreittia
kontin_tila() {
  local id=$1 s
  if ! s=$(timeout 30 pct status "$id" 2>&1); then echo puuttuu; return 0; fi
  case "$s" in
    *"status: running"*) ;;
    *"status: stopped"*) echo pysahdyksissa; return 0 ;;
    *) echo tuntematon; return 0 ;;
  esac
  # Ilman oletusreittia kaikki kielletyt yritykset epaonnistuisivat kontin sisalla
  # eika taulua testattaisi lainkaan.
  s=$(timeout 30 pct exec "$id" -- ip route show default 2>/dev/null || true)
  if [ -z "$s" ]; then echo ei-oletusreittia; return 0; fi
  echo kaynnissa
}

declare -A TILAT=()
tarkista_kontti() {  # id nimi
  local id=$1 nimi=$2 t
  if [ -n "$KUIVA" ]; then
    echo "KUIVA $nimi CT$id: tila ajossa komennoilla: pct status $id; pct exec $id -- ip route show default"
    TILAT[$id]=kaynnissa; return 0
  fi
  t=$(kontin_tila "$id")
  TILAT[$id]=$t
  if [ "$t" = kaynnissa ]; then
    echo "OK-TILA $nimi CT$id on kaynnissa ja silla on oletusreitti"
  else
    echo "VIRHE-TILA $nimi CT$id: $t - kaikki sen suunnat merkitaan VIRHE (ohitettu-kontti-$t)"
  fi
}

# Proxmoxin palomuurilippu: ajo- ja kohdekontin liitannassa pitaa olla firewall=0, eika
# valiliitantoja fwbr<CT>i<N>, fwln<CT>i<N> tai fwpr<CT>p<N> saa olla. Kontin sillassa
# sallitaan vain kontin oma portti veth<CT>i0 (ei fwpr-, tap- eika vieraan kontin porttia).
# Muuten sillan porttia ei voi sitoa konttiin, ja pve-firewallin pudotukset sekoittaisivat
# laskuritodisteen. Vain luku: pct config ja /sys/class/net.
tarkista_palomuuri() {  # id nimi
  local id=$1 nimi=$2 c silta vika="" p portit fw
  if [ -n "$KUIVA" ]; then
    echo "KUIVA $nimi CT$id: firewall=0 ja sillan portit: pct config $id; ls /sys/class/net; ls /sys/class/net/<silta>/brif (vain veth${id}i0)"
    return 0
  fi
  if ! c=$(timeout 30 pct config "$id" 2>/dev/null); then
    rivi VIRHE "isanta:$nimi-CT$id-palomuuri" "firewall=0,vain-veth${id}i0" "asetuksia-ei-luettu"; return 0
  fi
  if grep -qE '^net[0-9]+: (.*,)?firewall=1(,|$)' <<<"$c"; then vika="$vika,firewall=1"; fi
  fw=$(ls /sys/class/net 2>/dev/null | grep -E "^(fwbr|fwln)${id}i[0-9]+$|^fwpr${id}p[0-9]+$" | tr '\n' ' ' || true)
  [ -z "$fw" ] || vika="$vika,valiliitannat(${fw% })"
  silta=$(sed -nE 's/^net0: (.*,)?bridge=([^,]+).*/\2/p' <<<"$c")
  if [ -z "$silta" ] || [ ! -d "/sys/class/net/$silta/brif" ]; then
    vika="$vika,silta-puuttuu(${silta:-net0})"
  else
    portit=$(ls "/sys/class/net/$silta/brif" 2>/dev/null || true)
    for p in $portit; do
      [ "$p" = "veth${id}i0" ] || vika="$vika,vieras-portti($silta:$p)"
    done
    [[ " $(tr '\n' ' ' <<<"$portit") " == *" veth${id}i0 "* ]] || vika="$vika,oma-portti-puuttuu($silta)"
  fi
  if [ -z "$vika" ]; then
    rivi OK "isanta:$nimi-CT$id-palomuuri" "firewall=0,vain-veth${id}i0" "firewall=0,vain-veth${id}i0($silta)"
  else
    rivi VIRHE "isanta:$nimi-CT$id-palomuuri" "firewall=0,vain-veth${id}i0" "${vika#,}"
  fi
}

TAULU_OK=1
# Yksi testi: lahde(nimi,ct) kohde(nimi,ip) tyyppi portti odotus(estetty|sallittu)
testaa() {
  local lnimi=$1 lct=$2 knimi=$3 ip=$4 tyyppi=$5 portti=$6 odotus=$7 tulos suunta ennen jalkeen
  if [ "$tyyppi" = icmp ]; then suunta="$lnimi(CT$lct)->$knimi:$ip/icmp"
  else suunta="$lnimi(CT$lct)->$knimi:$ip:$portti/$tyyppi"; fi
  if [ -n "$KUIVA" ]; then
    tee_cmd "$lct" "$tyyppi" "$ip" "$portti"
    local lisa=""
    [ "$odotus" = estetty ] && lisa=" + hiljainen ikkuna ${AIKARAJA}s ja laskurin kasvu: nft list table inet $NFT_TAULU"
    echo "KUIVA $suunta odotus=$odotus$lisa $(nayta_cmd)"
    return 0
  fi
  if [ "${TILAT[$lct]}" != kaynnissa ]; then
    rivi VIRHE "$suunta" "$odotus" "ohitettu-kontti-${TILAT[$lct]}"
    return 0
  fi
  if [ "$odotus" = sallittu ]; then
    tulos=$(yritys "$lct" "$tyyppi" "$ip" "$portti")
    if [ "$tulos" = yhteys ]; then rivi OK "$suunta" "$odotus" "$tulos"; else rivi VIRHE "$suunta" "$odotus" "$tulos"; fi
    return 0
  fi
  if [ -z "$TAULU_OK" ]; then
    rivi VIRHE "$suunta" "$odotus" "ohitettu-nft-taulu-puuttuu"
    return 0
  fi
  local hiljaa
  hiljaa=$(pudotukset)
  sleep "$AIKARAJA"
  ennen=$(pudotukset)
  if [ -z "$hiljaa" ] || [ -z "$ennen" ]; then
    rivi VIRHE "$suunta" "$odotus" "laskuria-ei-luettu"; return 0
  fi
  if [ "$ennen" != "$hiljaa" ]; then
    rivi VIRHE "$suunta" "$odotus" "taustaliikennetta(laskuri+$((ennen - hiljaa))-ilman-yritysta)"
    return 0
  fi
  tulos=$(yritys "$lct" "$tyyppi" "$ip" "$portti")
  jalkeen=$(pudotukset)
  if [ -z "$jalkeen" ]; then
    rivi VIRHE "$suunta" "$odotus" "$tulos,laskuria-ei-luettu"; return 0
  fi
  local kasvu=$((jalkeen - ennen))
  case "$tulos" in
    aikakatkaisu|lahetetty)
      if [ "$kasvu" -gt 0 ]; then rivi OK "$suunta" "$odotus" "$tulos,taulu-pudotti+$kasvu"
      else rivi VIRHE "$suunta" "$odotus" "$tulos,taulu-ei-pudottanut(laskuri+0)"; fi ;;
    *) rivi VIRHE "$suunta" "$odotus" "$tulos,laskuri+$kasvu" ;;
  esac
}

echo "== 1 konttien tila ja ajoverkon taulu (vain luku)"
tarkista_kontti "$AJO_CT" ajo
tarkista_kontti "$KOHDE_CT" kohde
tarkista_kontti "$CT_122" k122
tarkista_palomuuri "$AJO_CT" ajo
tarkista_palomuuri "$KOHDE_CT" kohde
if [ -n "$KUIVA" ]; then
  echo "KUIVA taulu: nft list table inet $NFT_TAULU; asennusikkuna: nft get element inet $NFT_TAULU $NFT_ASENNUS { $AJO_IP }"
else
  if [ -n "$(pudotukset)" ]; then
    rivi OK "isanta:nft-taulu-inet-$NFT_TAULU" olemassa olemassa
  else
    TAULU_OK=""
    rivi VIRHE "isanta:nft-taulu-inet-$NFT_TAULU" olemassa puuttuu
  fi
  if [ -n "$TAULU_OK" ] && nft get element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $AJO_IP }" >/dev/null 2>&1; then
    rivi VIRHE "isanta:asennusikkuna-$AJO_IP" kiinni auki
  elif [ -n "$TAULU_OK" ]; then
    rivi OK "isanta:asennusikkuna-$AJO_IP" kiinni kiinni
  fi
fi

echo "== 2 sallitut suunnat (odotus: yhteys syntyy)"
testaa k122 "$CT_122" valittaja "$AJO_IP" tcp "$VALITTAJA_PORTTI" sallittu
testaa ajo "$AJO_CT" kohde "$KOHDE_IP" tcp "$KOHDE_PORTTI" sallittu

echo "== 3 kielletyt suunnat (odotus: yhteys ei synny ja taulu pudottaa)"
# Konttien valilla sallitaan vain 122 -> valittajaportti ja ajo -> kohde (ja niiden paluu).
for p in $ESTO_PORTIT; do
  [ "$p" = "$VALITTAJA_PORTTI" ] || testaa k122 "$CT_122" ajo "$AJO_IP" tcp "$p" estetty
done
for p in $ESTO_PORTIT $KOHDE_PORTTI; do testaa k122 "$CT_122" kohde "$KOHDE_IP" tcp "$p" estetty; done
for p in $ESTO_PORTIT $VALITTAJA_PORTTI; do testaa kohde "$KOHDE_CT" ajo "$AJO_IP" tcp "$p" estetty; done
if [ "$ICMP" = 1 ]; then
  testaa k122 "$CT_122" kohde "$KOHDE_IP" icmp - estetty
  testaa kohde "$KOHDE_CT" ajo "$AJO_IP" icmp - estetty
fi
for l in "ajo $AJO_CT" "kohde $KOHDE_CT"; do
  read -r lnimi lct <<<"$l"
  for k in "${KIELLETYT[@]}"; do
    read -r knimi ip <<<"$k"
    for p in $ESTO_PORTIT; do testaa "$lnimi" "$lct" "$knimi" "$ip" tcp "$p" estetty; done
    if [ "$ICMP" = 1 ]; then testaa "$lnimi" "$lct" "$knimi" "$ip" icmp - estetty; fi
  done
  # UDP-vuoto nimipalveluun: arvioidaan vain laskurista.
  for ip in $REITITIN; do testaa "$lnimi" "$lct" reititin "${ip%/*}" udp 53 estetty; done
done

echo "== 4 kontrolli: isanta tavoittaa kielletyn osoitteen (muuten estotesti ei todista mitaan)"
for k in "${KIELLETYT[@]}"; do
  read -r knimi ip <<<"$k"
  [ "$knimi" = internet ] && continue
  if [ -n "$KUIVA" ]; then
    tee_cmd "" icmp "$ip"
    echo "KUIVA isanta->$knimi:$ip odotus=tavoitettava $(nayta_cmd) (ja TCP-portit $ESTO_PORTIT, kunnes yksi vastaa)"
    continue
  fi
  tulos=$(yritys "" icmp "$ip")
  if [ "$tulos" = yhteys ]; then tulos="yhteys-icmp"; else
    for p in $ESTO_PORTIT; do
      t=$(yritys "" tcp "$ip" "$p")
      if [ "$t" = yhteys ] || [ "$t" = torjuttu ]; then tulos="$t-$p/tcp"; break; fi
    done
  fi
  case "$tulos" in
    yhteys-*|torjuttu-*) rivi OK "isanta->$knimi:$ip" tavoitettava "$tulos" ;;
    *) rivi VIRHE "isanta->$knimi:$ip" tavoitettava "ei-tavoitettu($tulos)" ;;
  esac
done

if [ -n "$KUIVA" ]; then
  echo "== KUIVA valmis: mitaan ei ajettu. Aja --aja isannalla rootina."
  exit 0
fi
echo "== YHTEENVETO OK=$OK_N VIRHE=$VIRHE_N loki=$LOKI"
if [ "$VIRHE_N" = 0 ]; then echo "KAIKKI OK"; exit 0; fi
echo "ESTOT EIVAT TODENNETTY: korjaa VIRHE-rivit ennen vaihetta 4"
exit 1
