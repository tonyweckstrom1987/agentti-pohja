#!/bin/bash
# Peruu luo-ajoverkko.sh:n muutokset isannalla: sillat alas, oma nft-taulu pois ja skriptin luomat
# kaksi tiedostoa pois. Poistaa vain asiat, joissa on merkki "luo-ajoverkko.sh".
# Ennen muutosta tarkistetaan, ettei mikaan kontti tai virtuaalikone ole kiinni silloissa: ei
# nykyisissa asetuksissa, odottavissa muutoksissa eika tilannekuvissa (palautus liittaisi kontin
# olemattomaan siltaan), eika sillassa ole kaynnissa olevia portteja. Jos on, skripti pysahtyy ja
# kertoo kontin. Kontteja, tilannekuvia ja varmuuskopioita ei poisteta.
#
# Kaytto (rootina isannalla, vain bashilla): bash peru-ajoverkko.sh --kuiva|--aja
# Sillat luetaan tiedostosta /etc/network/interfaces.d/aivo-ajoverkko. Jos annat lisaksi
# OHJAUSSILTA/AJOSILTA/KOHDESILTA, niiden pitaa vastata tiedostoa.
# Valinnaiset: NFT_TAULU (aivo_ajoverkko), AIVO_KONTIT_DIR (/root/aivo-kontit).
if [ -z "${BASH_VERSION:-}" ]; then
  echo "Aja bashilla: bash $0 --kuiva|--aja" >&2
  exit 2
fi
set -euo pipefail
. "$(dirname "$0")/yhteiset.sh"

TILA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --kuiva|--aja) TILA=$1; shift ;;
    *) echo "tuntematon: $1"; exit 2 ;;
  esac
done
MERKKI="luo-ajoverkko.sh"
IF_TIEDOSTO=/etc/network/interfaces.d/aivo-ajoverkko
[[ $NFT_TAULU =~ ^[a-z][a-z0-9_]{0,30}$ ]] || { echo "NFT_TAULU '$NFT_TAULU' ei kelpaa"; exit 2; }
case "$NFT_TAULU" in konttiverkko|aivo_hakuverkko) echo "NFT_TAULU $NFT_TAULU ei ole tama taulu"; exit 2;; esac
NFT_TIEDOSTO="/etc/${NFT_TAULU//_/-}.nft"

trap '' HUP   # ennen aloita-kutsua, jotta myos lokin tee perii taman (aja silti mieluiten tmuxissa)
aloita peru-ajoverkko
trap 'r=$?; lopeta_loki; exit $r' EXIT

echo "== 1 mita poistetaan (vain luku)"
SILLAT=""
IF_ON=""; NFT_ON=""; TAULU_ON=""
if voi_tarkistaa "tiedostot ja taulu"; then
  if [ -e "$IF_TIEDOSTO" ]; then
    grep -q "^# $MERKKI" "$IF_TIEDOSTO" || virhe "$IF_TIEDOSTO ei ole luo-ajoverkko.sh:n tekema - ei kosketa"
    IF_ON=1
    SILLAT=$(awk '$1 == "auto" {print $2}' "$IF_TIEDOSTO" | tr '\n' ' ')
    SILLAT=${SILLAT% }
    [ -n "$SILLAT" ] || virhe "$IF_TIEDOSTO: ei auto-riveja"
    grep -q "^# taulu=$NFT_TAULU " "$IF_TIEDOSTO" || virhe "$IF_TIEDOSTO on tehty toiselle taululle kuin $NFT_TAULU"
  fi
  if [ -e "$NFT_TIEDOSTO" ]; then
    grep -q "^# $MERKKI" "$NFT_TIEDOSTO" || virhe "$NFT_TIEDOSTO ei ole luo-ajoverkko.sh:n tekema - ei kosketa"
    NFT_ON=1
  fi
  if t=$(nft list table inet "$NFT_TAULU" 2>/dev/null); then
    grep -q "$MERKKI" <<<"$t" || virhe "taulussa inet $NFT_TAULU ei ole merkkia $MERKKI - ei kosketa"
    TAULU_ON=1
    # Taulun omat sillat mukaan, vaikka interfaces-tiedosto puuttuisi: taulua ei poisteta, jos jokin on ylhaalla.
    for s in $(grep -F "$MERKKI: muu silloista pois" <<<"$t" | grep -oE '"vmbr[0-9]{1,4}"' | tr -d '"' | sort -u); do
      [[ " $SILLAT " == *" $s "* ]] || SILLAT="${SILLAT:+$SILLAT }$s"
    done
  fi
  # Annetut sillat mukaan, jos tiedostoa ei ole.
  if [ -z "$IF_ON" ]; then
    for s in ${OHJAUSSILTA:-} ${AJOSILTA:-} ${KOHDESILTA:-}; do
      [[ " $SILLAT " == *" $s "* ]] || SILLAT="${SILLAT:+$SILLAT }$s"
    done
  fi
else
  SILLAT="${OHJAUSSILTA:-<ohjaussilta>} ${AJOSILTA:-<ajosilta>} ${KOHDESILTA:-<kohdesilta>}"
  IF_ON=1; NFT_ON=1; TAULU_ON=1
fi
for s in $SILLAT; do
  [[ $s =~ ^vmbr[0-9]{1,4}$ || $s == "<"*">" ]] || virhe "sillan nimi '$s' ei kelpaa"
  case "$s" in vmbr0|vmbr1|vmbr2|vmbr3|vmbr4) virhe "silta $s ei ole ajoverkon silta - ei kosketa";; esac
done
for v in OHJAUSSILTA AJOSILTA KOHDESILTA; do
  a=${!v:-}
  [ -z "$a" ] || [[ " $SILLAT " == *" $a "* ]] || virhe "$v=$a ei ole tiedostossa $IF_TIEDOSTO (siellä: $SILLAT)"
done
kyl() { if [ -n "$1" ]; then echo on; else echo ei; fi; }
echo "sillat: ${SILLAT:-ei}; $IF_TIEDOSTO: $(kyl "$IF_ON"); $NFT_TIEDOSTO: $(kyl "$NFT_ON"); taulu inet $NFT_TAULU: $(kyl "$TAULU_ON")"
if [ -z "$SILLAT$IF_ON$NFT_ON$TAULU_ON" ]; then
  echo "== ei mitaan poistettavaa $(date -Is). Loki $LOKI"
  exit 0
fi

echo "== 2 onko kontteja kiinni silloissa (vain luku)"
if voi_tarkistaa "konttien liitannat"; then
  mountpoint -q /etc/pve && [ -d /etc/pve/nodes ] || virhe "/etc/pve ei ole liitettyna (pve-cluster?) - konttien asetuksia ei voi tarkistaa"
  # Lukossa oleva kontti (luonti, palautus, tilannekuva, varmuuskopio) voi olla liittymassa siltaan: ei jatketa.
  # Pysahtyy myos asiaan kuulumattomaan lukkoon (esim. yon varmuuskopio): turvallinen suunta, aja uudelleen myohemmin.
  lukot=$( { pct list | awk 'NR > 1 && NF >= 4 {print "CT" $1 " (" $3 ")"}'
             qm list | awk 'NR > 1 {print $1}' | while read -r v; do
               l=$(qm config "$v" | sed -n 's/^lock: //p'); [ -z "$l" ] || echo "VM$v ($l)"; done; } | tr '\n' ' ')
  [ -z "$lukot" ] || virhe "konteilla on lukko: $lukot- odota tai selvita ensin"
  echo "OK ei lukittuja kontteja"
  kiinni=""
  for s in $SILLAT; do
    # Asetustiedostot kaikista solmuista: nykyinen asetus, [pending] ja tilannekuvat ([nimi]).
    for f in /etc/pve/nodes/*/lxc/*.conf /etc/pve/nodes/*/qemu-server/*.conf; do
      [ -e "$f" ] || continue
      osumat=$(awk -v s="$s" '
        /^\[/ { osa = $0; next }
        $0 ~ "^net[0-9]+:.*bridge=" s "(,|$)" || $0 ~ "^lxc\\.net\\.[0-9]+\\.link *[=:] *" s " *$" { print (osa == "" ? "nykyinen asetus" : osa) }
      ' "$f" | sort -u | tr '\n' ' ')
      if [ -n "$osumat" ]; then
        id=$(basename "$f" .conf)
        tyyppi=CT; case "$f" in */qemu-server/*) tyyppi=VM;; esac
        kiinni="$kiinni\n  $tyyppi$id sillassa $s: ${osumat% } ($f)"
      fi
    done
    # Kaynnissa olevat portit (veth<ID>i<N> = kontti, tap<ID>i<N>/fwpr<ID>p<N> = virtuaalikone/palomuuri).
    if [ -d "/sys/class/net/$s/brif" ]; then
      for p in $(ls "/sys/class/net/$s/brif"); do
        kiinni="$kiinni\n  portti $p sillassa $s (kontti/VM $(sed -E 's/^[a-z]+([0-9]+).*/\1/' <<<"$p"))"
      done
    fi
  done
  if [ -n "$kiinni" ]; then
    printf 'PYSAHDYS: silloissa on yha kontteja tai tilannekuvia:%b\n' "$kiinni"
    virhe "irrota kontit ensin (pct set <ID> --delete netN) ja paata tilannekuvista. Mitaan ei muutettu."
  fi
  echo "OK yksikaan kontti, VM tai tilannekuva ei viittaa siltoihin $SILLAT, eika silloissa ole portteja"
fi

if [ -n "$KUIVA" ]; then
  echo "== KUIVA: muutoksia ei tehty. Ajossa seuraavat vaiheet:"
  echo "KUIVA + varmuuskopio $AIVO_KONTIT_DIR/ajoverkko/peru-<aika>/ ($IF_TIEDOSTO, $NFT_TIEDOSTO, taulu, ip, muut taulut)"
  for s in $SILLAT; do echo "KUIVA + ifdown $s   (pre-down: $s.forwarding=0)"; done
  echo "KUIVA + nft delete table inet $NFT_TAULU   (vasta kun kaikki sillat ovat poissa)"
  echo "KUIVA + rm $NFT_TIEDOSTO $IF_TIEDOSTO"
  echo "KUIVA + tarkistukset: sillat, taulu ja tiedostot poissa; muut taulut ja oletusreitti ennallaan"
  echo "== valmis (kuiva) $(date -Is). Loki $LOKI"
  exit 0
fi

echo "== 3 varmuuskopio ennen muutosta"
VARMUUS="$AIVO_KONTIT_DIR/ajoverkko/peru-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$VARMUUS"; chmod 700 "$AIVO_KONTIT_DIR/ajoverkko"
if [ -n "$IF_ON" ]; then cp -a "$IF_TIEDOSTO" "$VARMUUS/"; fi
if [ -n "$NFT_ON" ]; then cp -a "$NFT_TIEDOSTO" "$VARMUUS/"; fi
if [ -n "$TAULU_ON" ]; then nft -s list table inet "$NFT_TAULU" >"$VARMUUS/taulu.txt"; fi
ip -br addr >"$VARMUUS/ip-addr.txt"
muut_taulut() {
  nft list tables | awk -v t="$NFT_TAULU" '!($2 == "inet" && $3 == t) {print $2, $3}' | sort | while read -r p t; do
    echo "## $p $t"; nft -s list table "$p" "$t"
  done
}
muut_taulut >"$VARMUUS/muut-taulut.txt"
ip -4 route show default >"$VARMUUS/oletusreitti.txt"
[ -s "$VARMUUS/oletusreitti.txt" ] || virhe "oletusreitti tyhja - ei jatketa"
echo "OK varmuuskopio $VARMUUS"

echo "== 4 sillat alas"
# Taulu poistetaan vasta, kun yksikaan silta ei ole ylhaalla: muuten ylhaalla oleva silta jaisi ilman rajoja.
for s in $SILLAT; do
  if [ -e "/sys/class/net/$s" ]; then
    if [ -n "$IF_ON" ]; then
      ifdown "$s" || huom "ifdown $s epaonnistui"
    fi
    if [ -e "/sys/class/net/$s" ]; then
      sysctl -q -w "net.ipv4.conf.$s.forwarding=0" || true
      virhe "silta $s on yha olemassa (forwarding=0 asetettu). Taulua ja tiedostoja ei poistettu. Tarkista: ip link show $s"
    fi
  fi
  echo "OK silta $s poissa"
done

echo "== 5 taulu ja tiedostot pois"
if [ -n "$TAULU_ON" ]; then aja nft delete table inet "$NFT_TAULU"; fi
if [ -n "$NFT_ON" ]; then aja rm -f "$NFT_TIEDOSTO"; fi
if [ -n "$IF_ON" ]; then aja rm -f "$IF_TIEDOSTO"; fi

echo "== 6 tarkistukset"
if nft list table inet "$NFT_TAULU" >/dev/null 2>&1; then virhe "taulu inet $NFT_TAULU on yha olemassa"; fi
[ ! -e "$NFT_TIEDOSTO" ] && [ ! -e "$IF_TIEDOSTO" ] || virhe "tiedosto jai jaljelle"
muut_taulut | diff -u "$VARMUUS/muut-taulut.txt" - || virhe "muut nft-taulut muuttuivat"
ip -4 route show default | diff -u "$VARMUUS/oletusreitti.txt" - || virhe "oletusreitti muuttui"
echo "OK taulu ja tiedostot poissa; muut taulut ja oletusreitti ennallaan; ip_forward=$(sysctl -n net.ipv4.ip_forward)"
echo "== valmis $(date -Is). Varmuuskopio $VARMUUS. Loki $LOKI"
