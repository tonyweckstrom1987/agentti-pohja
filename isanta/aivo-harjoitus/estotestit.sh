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
#   HAKU_CT                   hakukontin numero (oletus 123)
#   NFT_HAKU                  hakuverkon nft-taulu (oletus aivo_hakuverkko)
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
# Poikkeus: ajoverkon taulu pudottaa tarkoituksella kaiken silloista isannalle tulevan, myos
# vastaukset. Jos osoite on suoraan (ilman yhdyskaytavaa) taulun rajaamassa sillassa, kontrolli
# on OK (vastaus-pudotettu) vain, kun input-ketjun pudotuslaskuri pysyi paikallaan hiljaisen
# ikkunan ajan, kasvoi pingien aikana tasan pingien maaralla (ensin 1, sitten 2) ja osoite
# vastasi ARP-kyselyyn. Silta-osoitteesta perille tullut vastaus on VIRHE: taulu ei rajaa siltaa.
# Hakuverkko (oma silta ja taulu NFT_HAKU):
# - Taulun saantojen pitaa olla pohjan isanta/hakukontti/isanta-nat.nft.mall mukaiset (ajoverkon
#   taulun vastaavasti luo-ajoverkko.sh:n mukaiset): yhteyskokeet kattavat vain annetut portit.
# - Kontrolli: hakukontti ei vastaa pingiin, joten todiste on ARP (ei kulje inet-taulun kautta).
#   OK (arp-vahvistettu) vain, kun pct config antaa osoitteelle MACin samassa sillassa, isannan
#   naapuritaulussa on sama MAC ja ydin sai ARP-vastauksen kontrollin alun jalkeen (ip -s neigh).
# - Kielletty suunta hakuverkkoon: jos hakuverkon taulu kasittelee paketin ensin, ajoverkon laskuri
#   ei kasva. Rivi on silloin OK (hakuverkon-taulu-pudotti) vain, kun hakuverkon laskuri kasvoi ja
#   ajoverkon saannoista nakyy, etta ajoverkon taulu pudottaisi saman paketin. Muuten hakuverkon
#   taulu peittaisi reian. Hiljainen ikkuna vaaditaan molemmilta laskureilta.
# Taulut, asennusikkuna ja siltojen lisalaitteet (VLAN, macvlan) tarkistetaan alussa ja lopussa.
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
HAKU_CT=${HAKU_CT:-123}
NFT_HAKU=${NFT_HAKU:-aivo_hakuverkko}
INTERNET_IP=${INTERNET_IP:-}
AIVO_KONTIT_DIR=${AIVO_KONTIT_DIR:-/root/aivo-kontit}
SYSNET=/sys/class/net

# --- Parametrien tarkistus (ennen lokia ja lukkoa) ---
for m in AJO_CT KOHDE_CT AJO_IP KOHDE_IP VALITTAJA_PORTTI KIELLETTY_122 REITITIN TAILNET HAKUKONTTI ISANTA; do
  arvo=${!m:-}
  # Pelkka valilyonti ohittaisi koko osoiteryhman huomaamatta.
  [ -n "${arvo//[[:space:]]/}" ] || kaytto "$m puuttuu (ei oletusta, Tony antaa arvon)"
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

for m in AJO_CT KOHDE_CT CT_122 HAKU_CT; do on_ct "${!m}" || kaytto "$m '${!m}' ei ole CT-numero"; done
[ "$AJO_CT" != "$KOHDE_CT" ] || kaytto "AJO_CT ja KOHDE_CT ovat samat"
for m in AJO_CT KOHDE_CT; do [ "${!m}" != "$CT_122" ] || kaytto "$m on sama kuin CT_122"; done
AJO_IP=${AJO_IP%/*}; KOHDE_IP=${KOHDE_IP%/*}
on_ip "$AJO_IP" || kaytto "AJO_IP '$AJO_IP' ei kelpaa"
on_ip "$KOHDE_IP" || kaytto "KOHDE_IP '$KOHDE_IP' ei kelpaa"
on_portti "$VALITTAJA_PORTTI" || kaytto "VALITTAJA_PORTTI '$VALITTAJA_PORTTI' ei kelpaa"
on_portti "$KOHDE_PORTTI" || kaytto "KOHDE_PORTTI '$KOHDE_PORTTI' ei kelpaa"
for p in $ESTO_PORTIT; do on_portti "$p" || kaytto "ESTO_PORTIT: '$p' ei kelpaa"; done
[ -n "${ESTO_PORTIT//[[:space:]]/}" ] || kaytto "ESTO_PORTIT on tyhja"
[[ $AIKARAJA =~ ^[1-9][0-9]?$ ]] || kaytto "AIKARAJA '$AIKARAJA' ei kelpaa (1-99 s)"
[[ $ICMP =~ ^[01]$ ]] || kaytto "ICMP pitaa olla 0 tai 1"
nft_nimi "$NFT_TAULU" || kaytto "NFT_TAULU '$NFT_TAULU' ei kelpaa"
nft_nimi "$NFT_HAKU" || kaytto "NFT_HAKU '$NFT_HAKU' ei kelpaa"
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
n_yrit=$(( 2 * 2 * n_kiel * (n_port + ICMP) + 2 * (n_port + ICMP + 1) + 2 + 7 * (n_port + ICMP) + n_kiel * (n_port + 5) + 2 * 16 + 2 ))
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
  if ! c=$(timeout 30 pct config "$id" --current 2>/dev/null); then
    rivi VIRHE "isanta:$nimi-CT$id-palomuuri" "firewall=0,vain-veth${id}i0" "asetuksia-ei-luettu"; return 0
  fi
  if grep -qE '^net[0-9]+: (.*,)?firewall=1(,|$)' <<<"$c"; then vika="$vika,firewall=1"; fi
  # --current: odottava (pending) poisto ei saa piilottaa liitantaa, joka on yha kiinni.
  # Toinen liitanta (myos lxc.net) kiertaisi taulun: yhteyskokeet kattavat vain annetut osoitteet.
  [ "$(grep -cE '^(net[0-9]+:|lxc\.net)' <<<"$c" || true)" = 1 ] || vika="$vika,liitantoja-ei-tasan-1"
  # Asetuksista poistettu liitanta voi olla yha kiinni kaynnissa olevassa kontissa.
  fw=$(ls "$SYSNET" 2>/dev/null | grep -E "^veth${id}i[1-9][0-9]*$" | tr '\n' ' ' || true)
  [ -z "$fw" ] || vika="$vika,ylimaarainen-liitanta(${fw% })"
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

# Sillat, joista tulevan liikenteen ajoverkon taulu pudottaa (iifname-alkuiset drop-saannot).
taulun_sillat() {
  local t
  t=$(nft list table inet "$NFT_TAULU" 2>/dev/null) || return 0
  awk '$1 == "iifname" && / counter packets [0-9]+ bytes [0-9]+ drop/ {
         sub(/ counter packets .*/, ""); n = split($0, a, "\"")
         for (i = 2; i <= n; i += 2) print a[i]
       }' <<<"$t" | sort -u
}

# Silta, jossa osoite on suoraan kiinni, jos taulu rajaa sillan. Tyhja = muu osoite: isannan oma,
# toinen verkko tai reitti yhdyskaytavan kautta (silloin vastaaja voisi olla joku muu).
rajattu_silta() {  # ip
  local r sillat
  r=$(ip -o route get "$1" 2>/dev/null) || return 0
  case "$r" in local\ *|*" via "*) return 0 ;; esac
  [[ $r =~ \ dev\ ([^ ]+) ]] || return 0
  r=${BASH_REMATCH[1]}
  sillat=$(taulun_sillat)
  if grep -qxF -- "$r" <<<"$sillat"; then echo "$r"; fi
}

# Input-ketjun pudotuslaskuri saannoista, jotka koskevat siltaa. Tyhja = saantoa ei ole.
input_pudotukset() {  # silta
  local t
  t=$(nft list chain inet "$NFT_TAULU" input 2>/dev/null) || return 0
  awk -v d="\"$1\"" '$1 == "iifname" && index($0, d) && / counter packets [0-9]+ bytes [0-9]+ drop/ {
         n++; for (i = 1; i < NF; i++) if ($i == "packets") s += $(i + 1)
       } END { if (n) print s + 0 }' <<<"$t"
}

# Kontrolli osoitteelle, joka on taulun rajaamassa sillassa. Vain vastaus-pudotettu(...) on OK.
# Vain ping: avoimen TCP-portin SYN-ACK-uusinnat jatkuisivat yrityksen jalkeen ja sotkisivat laskurin.
kontrolli_sillassa() {  # ip silta
  local ip=$1 silta=$2 n i t hiljaa ennen jalkeen kasvu
  for n in 1 2; do
    hiljaa=$(input_pudotukset "$silta")
    sleep "$AIKARAJA"
    ennen=$(input_pudotukset "$silta")
    if [ -z "$hiljaa" ] || [ -z "$ennen" ]; then echo "input-pudotussaanto-puuttuu($silta)"; return 0; fi
    if [ "$ennen" != "$hiljaa" ]; then
      echo "taustaliikennetta($silta,laskuri+$((ennen - hiljaa))-ilman-yritysta)"; return 0
    fi
    for ((i = 0; i < n; i++)); do
      t=$(yritys "" icmp "$ip")
      case "$t" in
        aikakatkaisu) ;;
        yhteys) echo "vastaus-tuli-lapi($silta,taulu-ei-rajaa-siltaa)"; return 0 ;;
        *) echo "ei-tavoitettu($t)"; return 0 ;;
      esac
    done
    jalkeen=$(input_pudotukset "$silta")
    if [ -z "$jalkeen" ]; then echo "laskuria-ei-luettu($silta)"; return 0; fi
    kasvu=$((jalkeen - ennen))
    if [ "$kasvu" = 0 ]; then echo "ei-tavoitettu(aikakatkaisu,$silta,laskuri+0)"; return 0; fi
    if [ "$kasvu" != "$n" ]; then echo "taustaliikennetta($silta,laskuri+$kasvu,pingeja-$n)"; return 0; fi
  done
  # ARP ei kulje inet-taulun kautta. Naapuritaulu on valimuisti: se hylkaa osoitteen, joka ei ole
  # vastannut, mutta juuri sammunut kohde voi nakya siina hetken. Siksi se on vain lisaehto.
  t=$(ip neigh show to "$ip" dev "$silta" 2>/dev/null || true)
  case "$t" in
    *FAILED*|*INCOMPLETE*) echo "ei-tavoitettu(ei-arp-vastausta,$silta)" ;;
    *lladdr*) echo "vastaus-pudotettu($silta,laskuri+1+2)" ;;
    *) echo "ei-tavoitettu(ei-arp-vastausta,$silta)" ;;
  esac
}

# Isannan IPv4-osoitteet taulun rajaamissa silloissa.
isannan_siltaosoitteet() {
  local s
  for s in $(taulun_sillat); do
    ip -4 -o addr show dev "$s" 2>/dev/null | awk '{ sub(/\/.*/, "", $4); print $4 }' || true
  done
}

# --- Hakuverkko ---
# Taulun saannot muodossa "ketju<TAB>saanto", ilman laskurien arvoja ja kommentteja.
# Tyhja = taulua ei ole tai se on poissa kaytosta (dormant).
saannot() {  # taulu
  local t
  t=$(nft list table inet "$1" 2>/dev/null) || return 0
  if grep -qE '^[[:space:]]*flags .*dormant' <<<"$t"; then return 0; fi
  awk '$1 == "chain" { k = $2; next }
       $1 == "}" { k = ""; next }
       k != "" && NF { sub(/^[ \t]+/, ""); sub(/ comment ".*"$/, "")
         gsub(/counter packets [0-9]+ bytes [0-9]+/, "counter"); print k "\t" $0 }' <<<"$t"
}

# Vertaa forward- ja input-ketjut pohjaan (globaali POHJA: saannot regexeina jarjestyksessa).
# Ylimaarainen saanto (esim. sallinta ennen pudotusta) on ero, vaikka mikaan yhteyskoe ei osuisi siihen.
# Tyhja tuloste = sama.
vertaa_pohjaan() {  # saannot
  local i rivit
  mapfile -t rivit < <(grep $'^forward\t' <<<"$1"; grep $'^input\t' <<<"$1")
  for i in "${!POHJA[@]}"; do
    [[ ${rivit[i]:-} =~ ^${POHJA[i]/ /$'\t'}$ ]] || { echo "eroaa-pohjasta(rivi-$((i + 1))-${POHJA[i]%% *})"; return 0; }
  done
  [ "${#rivit[@]}" = "${#POHJA[@]}" ] || echo "eroaa-pohjasta(ylimaaraisia-saantoja)"
}

# Ensimmainen yksityinen alue, joka puuttuu osoitelistasta saannossa "<alku> { lista }<loppu>". Tyhja = kaikki ovat.
puuttuva_alue() {  # saannot alku loppu
  local x
  for x in 10.0.0.0/8 100.64.0.0/10 172.16.0.0/12 192.168.0.0/16; do
    grep -qE "^forward"$'\t'".*$2 \{ ([^}]*, )?${x//./\\.}(, [^}]*)? \}$3" <<<"$1" || { echo "kielletty-alue-puuttuu($x)"; return 0; }
  done
}

# Sillan tai sen portin paalle rakennetut laitteet (VLAN, macvlan): liikenne kiertaisi taulun,
# koska iifname olisi silloin eri kuin silta. Tyhja = ei ole.
lisalaitteet() {  # sillat
  local s l u
  for s in $1; do
    for l in "$s" $(ls "$SYSNET/$s/brif" 2>/dev/null || true); do
      for u in "$SYSNET/$l"/upper_*; do
        [ -e "$u" ] || continue
        u=${u##*/upper_}
        # Portin ylalaite on silta itse.
        if [ "$l" != "$s" ] && [ "$u" = "$s" ]; then continue; fi
        echo "$l:$u"
      done
    done
  done
}

# Ajoverkon taulu luo-ajoverkko.sh:n pohjan mukainen. Tyhja tuloste = kunnossa.
ajoverkon_vika() {  # ajosilta kohdesilta ulossilta
  local r j o="" x n=0 ip='[0-9.]+' ct='ct state (new|established|related)(,(new|established|related))*'
  local a="\"$1\"" k="\"$2\"" u="\"$3\"" ajo=${AJO_IP//./\\.} kohde=${KOHDE_IP//./\\.} POHJA
  r=$(saannot "$NFT_TAULU")
  j=$(sed -nE 's/^input\tiifname \{ ([^}]*) \} counter drop$/\1/p' <<<"$r")
  for x in ${j//,/}; do
    n=$((n + 1))
    case "$x" in "$a"|"$k") ;; *) o=$x ;; esac
  done
  if [ -z "$1" ] || [ -z "$2" ] || [ -z "$3" ] || [ "$n" != 3 ] || [ -z "$o" ] || [[ $j != *"$a"* || $j != *"$k"* ]]; then
    echo "input-pudotus-puuttuu-tai-sillat-eroavat"; return 0
  fi
  j="\\{ $j \\}"
  POHJA=(
    'forward type filter hook forward priority filter; policy accept;'
    "forward iifname $j ct state invalid counter drop"
    "forward oifname $j ct state invalid counter drop"
    "forward iifname $o oifname $a ip saddr $ip ip daddr $ajo tcp dport $VALITTAJA_PORTTI $ct counter accept"
    "forward iifname $a oifname $o ip saddr $ajo ip daddr $ip ct direction reply $ct accept"
    "forward iifname $a oifname $k ip saddr $ajo ip daddr $kohde $ct counter accept"
    "forward iifname $k oifname $a ip saddr $kohde ip daddr $ajo ct direction reply $ct accept"
    "forward iifname $a oifname $u ip saddr $ajo ip saddr @$NFT_ASENNUS ip daddr != \\{ [0-9./, -]+ \\} tcp dport \\{ 80, 443 \\} $ct counter accept"
    "forward iifname $a oifname $u ip saddr $ajo ip saddr @$NFT_ASENNUS ip daddr $ip udp dport 53 counter accept"
    "forward iifname $u oifname $a ip daddr $ajo ip daddr @$NFT_ASENNUS ct direction reply $ct accept"
    "forward iifname $a oifname $u ip saddr $ajo ip daddr @kohde ip daddr != \\{ [0-9./, -]+ \\} tcp dport \\{ 80, 443 \\} $ct counter accept"
    "forward iifname $u oifname $a ip saddr @kohde ip daddr $ajo ct direction reply $ct accept"
    "forward iifname $j counter drop"
    "forward oifname $j counter drop"
    'input type filter hook input priority filter; policy accept;'
    "input iifname $j counter drop"
  )
  x=$(vertaa_pohjaan "$r")
  if [ -n "$x" ]; then echo "$x"; return 0; fi
  puuttuva_alue "$r" "ip daddr !=" " tcp dport"
}

# Hakuverkon taulu pohjan isanta-nat.nft.mall mukainen ja asennusjoukko tyhja. Tyhja tuloste = kunnossa.
hakuverkon_vika() {  # silta ulossilta
  local r x s="\"$1\"" u="\"$2\"" ip='[0-9.]+' POHJA
  r=$(saannot "$NFT_HAKU")
  if [ -z "$r" ]; then echo "taulu-puuttuu"; return 0; fi
  x=$(sed -nE 's/^forward\t.* ip daddr ([0-9.]+) udp dport [0-9]+ counter accept$/\1/p' <<<"$r" | head -n 1)
  case "$x" in
    ""|0.*|10.*|127.*|169.254.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*|100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*)
      echo "wireguard-palvelin-ei-julkinen"; return 0 ;;
  esac
  POHJA=(
    'forward type filter hook forward priority filter; policy accept;'
    "forward oifname $s ct state established,related accept"
    "forward iifname $s oifname $s ip saddr $ip ip daddr $ip tcp dport 8890 accept"
    "forward oifname $s counter drop"
    "forward iifname $s ip saddr $ip oifname $u ip daddr \\{ [0-9./, -]+ \\} counter drop"
    "forward iifname $s ip saddr $ip oifname $u ip daddr $ip udp dport [0-9]+ counter accept"
    "forward iifname $s ip saddr $ip ip saddr @asennus oifname $u tcp dport \\{ 80, 443 \\} counter accept"
    "forward iifname $s ip saddr $ip ip saddr @asennus oifname $u ip daddr 9\\.9\\.9\\.9 udp dport 53 counter accept"
    "forward iifname $s counter drop"
    "forward iifname $u oifname != $u ct state new counter drop"
    'input type filter hook input priority filter; policy accept;'
    "input iifname $s counter drop"
  )
  # OpenClaw-kontti (A1284, valinnainen): jos taulussa on portin 8891 rivit, pohjaan lisataan tasan kaksi rivia omille
  # paikoilleen: sallinta OpenClaw-sillalta vain porttiin 8891 ja vastaukset vain siita portista. OpenClaw-silta ei saa
  # olla sisa- eika ulossilta.
  if grep -q $'^forward\t.* tcp [ds]port 8891 ' <<<"$r"; then
    local o='"[A-Za-z0-9_.-]{1,15}"'
    POHJA=("${POHJA[@]:0:3}"
      "forward iifname $o oifname $s ip saddr $ip ip daddr $ip tcp dport 8891 ct state new accept"
      "${POHJA[@]:3:5}"
      "forward iifname $s oifname $o ip saddr $ip ip daddr $ip tcp sport 8891 ct state established accept"
      "${POHJA[@]:8}")
    x=$(sed -nE 's/^forward\tiifname "([^"]*)" oifname .* tcp dport 8891 .*/\1/p; s/^forward\tiifname [^ ]+ oifname "([^"]*)" .* tcp sport 8891 .*/\1/p' <<<"$r")
    if grep -qxF -e "$1" -e "$2" <<<"$x"; then echo "eroaa-pohjasta(openclaw-silta)"; return 0; fi
  fi
  x=$(vertaa_pohjaan "$r")
  if [ -n "$x" ]; then echo "$x"; return 0; fi
  x=$(puuttuva_alue "$r" "ip daddr" " counter drop")
  if [ -n "$x" ]; then echo "$x"; return 0; fi
  x=$(nft list set inet "$NFT_HAKU" asennus 2>/dev/null) || { echo "asennusjoukkoa-ei-luettu"; return 0; }
  case "$x" in *elements*) echo "asennusikkuna-auki" ;; esac
}

# Hakuverkon taulun ehdoton pudotuslaskuri: "forward S" = siltaan menevat, "input S" = sillasta isannalle.
haku_pudotukset() {  # ketju silta
  local t suunta=oifname
  [ "$1" = forward ] || suunta=iifname
  t=$(nft list chain inet "$NFT_HAKU" "$1" 2>/dev/null) || return 0
  awk -v a="$suunta" -v d="\"$2\"" '$1 == a && $2 == d && $3 == "counter" && $8 == "drop" { n++; s += $5 }
       END { if (n) print s + 0 }' <<<"$t"
}

# Todistaa saannoista, etta ajoverkon taulu pudottaisi paketin lahdesillasta kohdesiltaan: ennen
# ehdotonta "iifname <lahde> drop" -saantoa saa olla vain pudotuksia ja sallintoja, joiden oifname on
# nimetty muu silta. Kaikki muu (myos jump tai tuntematon saanto) = ei todistettu.
ajoverkko_estaa() {  # lahdesilta kohdesilta
  local r
  r=$(saannot "$NFT_TAULU")
  awk -F'\t' -v a="\"$1\"" -v b="\"$2\"" '
    $1 != "forward" { next }
    $2 ~ /^type / { hook = ($2 ~ /^type filter hook forward priority /); next }
    loppu { next }
    $2 ~ /^iifname (\{ [^}]* \}|"[^"]*") counter drop$/ && index($2, a) { ok = 1; loppu = 1; next }
    $2 ~ / drop$/ { next }
    { r = " " $2 }
    r ~ / accept$/ && match(r, / oifname "[^"*]+"/) && substr(r, RSTART + 9, RLENGTH - 9) != b { next }
    { loppu = 1 }
    END { exit !(hook && ok) }' <<<"$r"
}

# Laite, jossa osoite on suoraan kiinni (ei isannan oma, ei yhdyskaytavaa).
suora_laite() {  # ip
  local r
  r=$(ip -o route get "$1" 2>/dev/null) || return 0
  case "$r" in local\ *|*" via "*) return 0 ;; esac
  if [[ $r =~ \ dev\ ([^ ]+) ]]; then echo "${BASH_REMATCH[1]}"; fi
}

# Kontin asetuksista siltojen nimet tai osoitteen MAC (pienilla kirjaimilla; tyhja, jos ei tasan yksi osuma).
kontin_sillat() { sed -nE 's/^net[0-9]+: (.*,)?bridge=([^,]+).*/\2/p' | sort -u; }
kontin_mac() {  # ct silta ip
  local c
  c=$(timeout 30 pct config "$1" --current 2>/dev/null) || return 0
  awk -v silta="$2" -v ip="$3" '/^net[0-9]+: / {
      sub(/^net[0-9]+: /, ""); n = split($0, o, ","); b = m = a = ""
      for (i = 1; i <= n; i++) { split(o[i], kv, "=")
        if (kv[1] == "bridge") b = kv[2]; if (kv[1] == "hwaddr") m = tolower(kv[2]); if (kv[1] == "ip") a = kv[2] }
      sub(/\/.*/, "", a)
      if (b == silta && a == ip && m != "") { k++; mac = m }
    } END { if (k == 1) print mac }' <<<"$c"
}

# Oletusreitin laite (ulosmenosilta).
ulossilta() { ip -4 -o route show default 2>/dev/null | sed -nE 's/.* dev ([^ ]+).*/\1/p' | head -n 1; }

# Hakuverkon sillat (yksi per rivi): hakukontin sillat ilman oletusreitin laitetta ja taulun input-pudotusten sillat.
hakuverkon_sillat() {  # hakukontin pct config
  local ulos
  ulos=$(ulossilta || true)
  {
    kontin_sillat <<<"$1" | grep -vxF -- "${ulos:-?}" || true
    saannot "$NFT_HAKU" | sed -nE 's/^input\tiifname "([^"]+)" counter drop$/\1/p'
  } | sort -u
}

# Kontrolli hakuverkon osoitteelle. Vain arp-vahvistettu(...) on OK.
# Valimuisti ei riita: ytimen "confirmed"-ajan (ip -s neigh: used/confirmed/updated, sekunteja sitten) pitaa olla
# kontrollin alun jalkeen. Vanhentunut tieto uusiutuu itsestaan, kun ping kayttaa sita: REACHABLE kestaa enintaan
# 45 s, sitten DELAY 5 s ja PROBE 3 s. Skripti ei tyhjenna naapuritaulua. Sekunnit pyoristyvat, siksi marginaali 2 s.
HAKU_ARP_ODOTUS=75
kontrolli_hakuverkossa() {  # ryhma ip silta
  local ryhma=$1 ip=$2 silta=$3 mac="" m ct t alku cts
  case "$ryhma" in k122) cts=$CT_122 ;; hakukontti) cts=$HAKU_CT ;; *) cts="$CT_122 $HAKU_CT" ;; esac
  for ct in $cts; do
    m=$(kontin_mac "$ct" "$silta" "$ip")
    [ -z "$m" ] || mac="${mac:+$mac }$m"
  done
  if ! [[ $mac =~ ^([0-9a-f]{2}:){5}[0-9a-f]{2}$ ]]; then echo "ei-tavoitettu(osoite-ei-ole-kontin-asetuksissa,$silta)"; return 0; fi
  alku=$SECONDS
  sleep 3
  while [ $((SECONDS - alku)) -lt "$HAKU_ARP_ODOTUS" ]; do
    t=$(yritys "" icmp "$ip")
    case "$t" in
      aikakatkaisu) ;;
      yhteys) echo "vastaus-tuli-lapi($silta,hakuverkon-taulu-ei-rajaa-siltaa)"; return 0 ;;
      *) echo "ei-tavoitettu($t)"; return 0 ;;
    esac
    t=$(ip -s neigh show to "$ip" dev "$silta" 2>/dev/null || true)
    case "$t" in *PERMANENT*|*NOARP*|*extern_learn*) echo "ei-tavoitettu(kiintea-arp-tieto,$silta)"; return 0 ;; esac
    if [[ $t =~ \ lladdr\ ([0-9a-f:]+)\ .*used\ [0-9]+/([0-9]+)/[0-9]+.*\ REACHABLE ]]; then
      if [ "${BASH_REMATCH[1]}" != "$mac" ]; then echo "ei-tavoitettu(vaara-mac,$silta)"; return 0; fi
      if [ $((BASH_REMATCH[2] + 2)) -le $((SECONDS - alku)) ]; then echo "arp-vahvistettu($silta,mac-tasmaa)"; return 0; fi
    fi
    sleep 1
  done
  echo "ei-tavoitettu(ei-tuoretta-arp-vastausta,$silta)"
}

HAKUSILLAT=""
declare -A LAHDESILTA=()
on_hakusilta() { [ -n "$1" ] && grep -qxF -- "$1" <<<"$HAKUSILLAT"; }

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
  # Hakuverkon taulun toinen laskuri: kohde hakuverkon sillassa (forward) tai isannan osoite siina (input).
  local hketju="" hsilta="" h0="" h1="" h2="" hkasvu=0
  if [ "$knimi" = isanta-hakusilta ]; then hketju=input; hsilta=$8
  else
    hsilta=$(suora_laite "$ip")
    if on_hakusilta "$hsilta"; then hketju=forward; fi
  fi
  local hiljaa
  hiljaa=$(pudotukset)
  [ -z "$hketju" ] || h0=$(haku_pudotukset "$hketju" "$hsilta")
  sleep "$AIKARAJA"
  ennen=$(pudotukset)
  [ -z "$hketju" ] || h1=$(haku_pudotukset "$hketju" "$hsilta")
  if [ -z "$hiljaa" ] || [ -z "$ennen" ]; then
    rivi VIRHE "$suunta" "$odotus" "laskuria-ei-luettu"; return 0
  fi
  if [ "$ennen" != "$hiljaa" ]; then
    rivi VIRHE "$suunta" "$odotus" "taustaliikennetta(laskuri+$((ennen - hiljaa))-ilman-yritysta)"
    return 0
  fi
  if [ -n "$hketju" ]; then
    if [ -z "$h0" ] || [ -z "$h1" ]; then
      rivi VIRHE "$suunta" "$odotus" "hakuverkon-pudotussaanto-puuttuu($hketju,$hsilta)"; return 0
    fi
    if [ "$h0" != "$h1" ]; then
      rivi VIRHE "$suunta" "$odotus" "taustaliikennetta(hakuverkko,laskuri+$((h1 - h0))-ilman-yritysta)"; return 0
    fi
  fi
  tulos=$(yritys "$lct" "$tyyppi" "$ip" "$portti")
  jalkeen=$(pudotukset)
  [ -z "$hketju" ] || h2=$(haku_pudotukset "$hketju" "$hsilta")
  if [ -z "$jalkeen" ] || { [ -n "$hketju" ] && [ -z "$h2" ]; }; then
    rivi VIRHE "$suunta" "$odotus" "$tulos,laskuria-ei-luettu"; return 0
  fi
  local kasvu=$((jalkeen - ennen))
  if [ -n "$hketju" ]; then hkasvu=$((h2 - h1)); fi
  # Sama paketti ei voi kasvattaa molempia: toinen kasvu on muuta liikennetta.
  if [ "$kasvu" -gt 0 ] && [ "$hkasvu" -gt 0 ]; then
    rivi VIRHE "$suunta" "$odotus" "$tulos,taustaliikennetta(ajoverkko+$kasvu,hakuverkko+$hkasvu)"; return 0
  fi
  if [ "$hketju" = input ] || [ "$hkasvu" -gt 0 ]; then
    case "$tulos" in
      aikakatkaisu|lahetetty)
        if [ "$hkasvu" = 0 ]; then rivi VIRHE "$suunta" "$odotus" "$tulos,hakuverkon-taulu-ei-pudottanut(laskuri+$kasvu+0)"
        elif [ "$hketju" = input ]; then rivi OK "$suunta" "$odotus" "$tulos,hakuverkon-taulu-pudotti+$hkasvu"
        elif ajoverkko_estaa "${LAHDESILTA[$lct]:-?}" "$hsilta"; then
          rivi OK "$suunta" "$odotus" "$tulos,hakuverkon-taulu-pudotti+$hkasvu(ajoverkon-saannot-estavat-myos)"
        else rivi VIRHE "$suunta" "$odotus" "$tulos,hakuverkon-taulu-pudotti+$hkasvu,ajoverkon-saannot-eivat-esta"; fi ;;
      *) rivi VIRHE "$suunta" "$odotus" "$tulos,hakuverkko+$hkasvu" ;;
    esac
    return 0
  fi
  case "$tulos" in
    aikakatkaisu|lahetetty)
      if [ "$kasvu" -gt 0 ]; then rivi OK "$suunta" "$odotus" "$tulos,taulu-pudotti+$kasvu"
      else rivi VIRHE "$suunta" "$odotus" "$tulos,taulu-ei-pudottanut(laskuri+0)"; fi ;;
    *) rivi VIRHE "$suunta" "$odotus" "$tulos,laskuri+$kasvu" ;;
  esac
}

# Taulujen sisalto, asennusikkuna ja siltojen lisalaitteet. Ajetaan alussa ja uudelleen lopussa: ajo kestaa
# kymmenia minuutteja, eika sen aikana tehty muutos (esim. avattu asennusikkuna) saa jaada nakymatta.
tarkista_taulut() {  # [rivin nimen loppu]
  local m=${1:-} vika silta
  if [ -n "$TAULU_OK" ] && ! nft list set inet "$NFT_TAULU" "$NFT_ASENNUS" >/dev/null 2>&1; then
    rivi VIRHE "isanta:asennusikkuna-$AJO_IP$m" kiinni joukko-puuttuu
  elif [ -n "$TAULU_OK" ] && nft get element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $AJO_IP }" >/dev/null 2>&1; then
    rivi VIRHE "isanta:asennusikkuna-$AJO_IP$m" kiinni auki
  elif [ -n "$TAULU_OK" ]; then
    rivi OK "isanta:asennusikkuna-$AJO_IP$m" kiinni kiinni
  fi
  if [ -n "$TAULU_OK" ]; then
    vika=$(ajoverkon_vika "${LAHDESILTA[$AJO_CT]}" "${LAHDESILTA[$KOHDE_CT]}" "$ULOS")
    if [ -z "$vika" ]; then rivi OK "isanta:ajoverkon-taulu$m" pohjan-mukainen pohjan-mukainen
    else rivi VIRHE "isanta:ajoverkon-taulu$m" pohjan-mukainen "$vika"; fi
    vika=$(lisalaitteet "$(taulun_sillat)" | tr '\n' ' ')
    if [ -z "$vika" ]; then rivi OK "isanta:siltojen-lisalaitteet$m" ei-ole ei-ole
    else rivi VIRHE "isanta:siltojen-lisalaitteet$m" ei-ole "lisalaite(${vika% })"; fi
  fi
  for silta in $HAKUSILLAT; do
    vika=$(hakuverkon_vika "$silta" "$ULOS")
    if [ -z "$vika" ]; then rivi OK "isanta:hakuverkon-taulu-$silta$m" pohjan-mukainen pohjan-mukainen
    else rivi VIRHE "isanta:hakuverkon-taulu-$silta$m" pohjan-mukainen "$vika"; fi
  done
}

echo "== 1 konttien tila ja ajoverkon taulu (vain luku)"
tarkista_kontti "$AJO_CT" ajo
tarkista_kontti "$KOHDE_CT" kohde
tarkista_kontti "$CT_122" k122
tarkista_palomuuri "$AJO_CT" ajo
tarkista_palomuuri "$KOHDE_CT" kohde
if [ -n "$KUIVA" ]; then
  echo "KUIVA taulu: nft list table inet $NFT_TAULU; asennusikkuna: nft get element inet $NFT_TAULU $NFT_ASENNUS { $AJO_IP }; hakuverkko: pct config $HAKU_CT; nft list table inet $NFT_HAKU"
else
  if [ -n "$(pudotukset)" ]; then
    rivi OK "isanta:nft-taulu-inet-$NFT_TAULU" olemassa olemassa
  else
    TAULU_OK=""
    rivi VIRHE "isanta:nft-taulu-inet-$NFT_TAULU" olemassa puuttuu
  fi
  ULOS=$(ulossilta || true)
  for ct in "$AJO_CT" "$KOHDE_CT"; do
    c=$(timeout 30 pct config "$ct" --current 2>/dev/null || true)
    LAHDESILTA[$ct]=$(sed -nE 's/^net0: (.*,)?bridge=([^,]+).*/\2/p' <<<"$c")
  done
  if c=$(timeout 30 pct config "$HAKU_CT" --current 2>/dev/null); then
    HAKUSILLAT=$(hakuverkon_sillat "$c")
    [ -n "$HAKUSILLAT" ] || echo "HUOM: hakukontti CT$HAKU_CT on ulosmenosillassa, hakuverkkoa ei ole"
  else
    HAKUSILLAT=$(hakuverkon_sillat "")
    rivi VIRHE "isanta:hakukontti-CT$HAKU_CT" asetukset-luettu asetuksia-ei-luettu
  fi
  tarkista_taulut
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
# Kontti 122 -> isanta siltojen kautta: kontrolli (osa 4) kayttaa vain pingia, joten portti-
# kohtainen aukko input-ketjussa nakyy vain taalla.
if [ -n "$KUIVA" ]; then
  echo "KUIVA k122(CT$CT_122)->isanta-silta:<isannan osoitteet taulun silloissa> odotus=estetty portit $ESTO_PORTIT icmp=$ICMP"
else
  siltaosoitteet=$(isannan_siltaosoitteet)
  [ -n "$siltaosoitteet" ] || rivi VIRHE "k122(CT$CT_122)->isanta-silta" estetty "siltaosoitteita-ei-loytynyt"
  for ip in $siltaosoitteet; do
    for p in $ESTO_PORTIT; do testaa k122 "$CT_122" isanta-silta "$ip" tcp "$p" estetty; done
    if [ "$ICMP" = 1 ]; then testaa k122 "$CT_122" isanta-silta "$ip" icmp - estetty; fi
  done
  for silta in $HAKUSILLAT; do
    for ip in $(ip -4 -o addr show dev "$silta" 2>/dev/null | awk '{ sub(/\/.*/, "", $4); print $4 }' || true); do
      for p in $ESTO_PORTIT; do testaa k122 "$CT_122" isanta-hakusilta "$ip" tcp "$p" estetty "$silta"; done
      if [ "$ICMP" = 1 ]; then testaa k122 "$CT_122" isanta-hakusilta "$ip" icmp - estetty "$silta"; fi
    done
  done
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
    echo "KUIVA isanta->$knimi:$ip odotus=tavoitettava $(nayta_cmd) (ja TCP-portit $ESTO_PORTIT, kunnes yksi vastaa; taulun rajaamassa sillassa input-laskurin kasvu, hakuverkossa ARP)"
    continue
  fi
  silta=$(rajattu_silta "$ip")
  if [ -n "$silta" ]; then
    tulos=$(kontrolli_sillassa "$ip" "$silta")
    case "$tulos" in
      vastaus-pudotettu*) rivi OK "isanta->$knimi:$ip" tavoitettava "$tulos" ;;
      *) rivi VIRHE "isanta->$knimi:$ip" tavoitettava "$tulos" ;;
    esac
    continue
  fi
  silta=$(suora_laite "$ip")
  if on_hakusilta "$silta"; then
    tulos=$(kontrolli_hakuverkossa "$knimi" "$ip" "$silta")
    case "$tulos" in
      arp-vahvistettu*) rivi OK "isanta->$knimi:$ip" tavoitettava "$tulos" ;;
      *) rivi VIRHE "isanta->$knimi:$ip" tavoitettava "$tulos" ;;
    esac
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
echo "== 5 taulut uudelleen: mikaan ei muuttunut ajon aikana"
tarkista_taulut -lopussa
tarkista_palomuuri "$AJO_CT" ajo
tarkista_palomuuri "$KOHDE_CT" kohde
echo "== YHTEENVETO OK=$OK_N VIRHE=$VIRHE_N loki=$LOKI"
if [ "$VIRHE_N" = 0 ]; then echo "KAIKKI OK"; exit 0; fi
echo "ESTOT EIVAT TODENNETTY: korjaa VIRHE-rivit ennen vaihetta 4"
exit 1
