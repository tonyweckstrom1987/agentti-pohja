#!/bin/bash
# Luo Aivon ajokontin (suunnitelma aivo-oppimistiimi-rakennus.md 1).
# Kaytto: bash luo-ajokontti.sh [--asetukset TIEDOSTO] --ajo CT --kuiva|--aja
# Asetukset (oletus $AIVO_KONTIT_DIR/asetukset, malli asetukset.esimerkki): AJOSILTA AJO_IP AJO_GW
#   NIMIPALVELIN (sama kuin luo-ajoverkko.sh:n nft-saannossa) INTERNET_TESTI (julkinen osoite,
#   jonka 443-portin pitaa olla estetty ikkunan jalkeen). Ymparistomuuttuja voittaa tiedoston.
# Edellyttaa: luo-ajoverkko.sh ajettu (silta + nft-taulu, jossa joukko asennus).
# Tekee: unprivileged Debian 13, ei mp/dev/lxc./nestingia, onboot 0,
#   verkko vain ajosillassa, asennusikkuna pakettivarastoon maaraajaksi,
#   harjoitustyokalut Debianin pakettivarastosta, kayttajat valittaja ja
#   harjoitus (ei sudoa). Ei Tailscalea, ei Toria, ei avaimia.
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
lue_asetukset
tarkista_ct_numero "$CT"
: "${AJOSILTA:?AJOSILTA puuttuu}" "${AJO_IP:?AJO_IP puuttuu}" "${AJO_GW:?AJO_GW puuttuu}"
[[ $AJO_IP =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]] || { echo "AJO_IP muotoa a.b.c.d/nn"; exit 2; }
IP=${AJO_IP%/*}
# NIMIPALVELIN tulee samasta asetuksesta kuin luo-ajoverkko.sh:n nft-saanto, joka sallii
# asennusikkunassa nimipalvelun vain siihen osoitteeseen. Ei oletusta: puuttuva arvo -> paluukoodi 2.
vaadi_osoite NIMIPALVELIN
vaadi_osoite INTERNET_TESTI
IKKUNA=${IKKUNA:-1h}
TYOKALUT=${TYOKALUT:-nmap ffuf curl jq python3 netcat-openbsd dnsutils ca-certificates}
LEVY_GT=${LEVY_GT:-16}

aloita luo-ajokontti
LUOTU=""
trap 'r=$?; sulje_ikkuna; if [ $r != 0 ] && [ -n "$LUOTU" ]; then kesken_jaanyt "$CT"; fi; lopeta_loki; exit $r' EXIT

IKKUNA_AUKI=""
sulje_ikkuna() {
  [ -n "$IKKUNA_AUKI" ] || return 0
  IKKUNA_AUKI=""
  if [ -n "$KUIVA" ]; then
    echo "KUIVA + nft delete element inet $NFT_TAULU $NFT_ASENNUS { $IP }"
  else
    nft delete element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $IP }" 2>/dev/null \
      && echo "OK asennusikkuna suljettu" \
      || echo "OK asennusikkuna oli jo vanhentunut"
  fi
}

echo "== 1 tarkistukset (vain luku)"
tarkista_vapaa "$CT"
tarkista_tallennus
tarkista_silta "$AJOSILTA" "$AJO_GW" "$CT"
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
valitse_pohja

echo "== 2 luonti"
aja pct create "$CT" "local:vztmpl/$POHJA" \
  --hostname aivo-ajo --unprivileged 1 --onboot 0 \
  --cores 2 --memory 2048 --swap 512 \
  --rootfs "$TALLENNUS:$LEVY_GT" \
  --net0 "name=eth0,bridge=$AJOSILTA,ip=$AJO_IP,gw=$AJO_GW,firewall=0" \
  --nameserver "$NIMIPALVELIN" --searchdomain aivo-ajo.invalid \
  --description "Aivon ajokontti: harjoituskomennot, ei avaimia, ei Tailscalea"
LUOTU=1
[ -n "$KUIVA" ] || tarkista_config "$CT" "$AJOSILTA"
aja pct start "$CT"
odota_verkko "$CT"

echo "== 3 asennusikkuna ($IKKUNA) ja paketit"
IKKUNA_AUKI=1
aja nft add element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $IP timeout $IKKUNA }"
aja pct exec "$CT" -- env DEBIAN_FRONTEND=noninteractive apt-get update
# shellcheck disable=SC2086  # TYOKALUT on tarkoituksella sanalista
aja pct exec "$CT" -- env DEBIAN_FRONTEND=noninteractive \
  apt-get install -y --no-install-recommends $TYOKALUT
aja pct exec "$CT" -- sh -c 'if dpkg -s sudo >/dev/null 2>&1; then DEBIAN_FRONTEND=noninteractive apt-get purge -y sudo; fi'
aja pct exec "$CT" -- apt-get clean
sulje_ikkuna

echo "== 4 kayttajat ja kansiot"
aja pct exec "$CT" -- sh -c '
  set -e
  id valittaja >/dev/null 2>&1 || useradd --system --home-dir /var/lib/valittaja --create-home --shell /usr/sbin/nologin valittaja
  id harjoitus >/dev/null 2>&1 || useradd --create-home --shell /bin/bash harjoitus
  passwd -l valittaja >/dev/null
  passwd -l harjoitus >/dev/null
  passwd -l root >/dev/null
  install -d -m 0750 -o root -g valittaja /etc/aivo-ajo
  for k in valittaja harjoitus; do
    for r in sudo adm wheel lxd docker disk; do
      if id -nG "$k" | tr " " "\n" | grep -qx "$r"; then echo "VIRHE: $k ryhmassa $r"; exit 1; fi
    done
  done
  if command -v sudo >/dev/null 2>&1; then echo "VIRHE: sudo asennettu"; exit 1; fi
  echo "OK kayttajat valittaja ja harjoitus, ei sudoa"'
# Ei etayhteyspalveluja: komennot kulkevat vain komentovalittajan kautta.
aja pct exec "$CT" -- sh -c 'for s in ssh.service ssh.socket postfix.service; do systemctl disable --now "$s" 2>/dev/null || true; done'

echo "== 5 tarkistukset"
if [ -z "$KUIVA" ]; then
  tarkista_config "$CT" "$AJOSILTA"
  if pct exec "$CT" -- sh -c 'for o in tailscale tailscaled tor wg openvpn; do command -v "$o" >/dev/null && exit 0; done; exit 1'; then
    virhe "kontissa on verkkotunneliohjelma"
  fi
  echo "OK ei tailscale/tor/wg/openvpn"
  if tcp_kontista "$CT" "$INTERNET_TESTI" 443; then virhe "internet auki ikkunan jalkeen"; fi
  echo "OK ei internetia ikkunan sulkemisen jalkeen ($INTERNET_TESTI:443 estetty)"
  pct exec "$CT" -- sh -c 'nmap --version | head -n 1; ffuf -V 2>/dev/null || true'
else
  echo "KUIVA: tarkista_config, ei tunneliohjelmia, $INTERNET_TESTI:443 estetty"
fi

echo "== 6 pysaytys (puhdas.sh ottaa tilannekuvan pysaytetysta)"
pysayta "$CT"
echo "== valmis CT$CT, loki $LOKI"
