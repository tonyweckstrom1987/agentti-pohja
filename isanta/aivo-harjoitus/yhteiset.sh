#!/bin/bash
# Aivon ajo- ja kohdekontin skriptien yhteiset funktiot.
# Ladataan muista skripteista: . "$(dirname "$0")/yhteiset.sh"
# Ei aja mitaan itse. Ei salaisuuksia.
#
# Parametrit (ymparistomuuttujat, samat nimet kaikissa skripteissa):
#   AJOSILTA, KOHDESILTA   sisaiset sillat (luo-ajoverkko.sh), pakollisia luonnissa
#   AJO_IP, AJO_GW         ajokontin osoite/peite ja yhdyskaytava (isannan osoite ajosillassa)
#   KOHDE_IP, KOHDE_GW     kohdekontin osoite/peite ja yhdyskaytava
#   NFT_TAULU              isannan nft-taulu (oletus aivo_ajoverkko)
#   NFT_ASENNUS            taulun asennusikkunan joukko (oletus asennus)
#   TALLENNUS              konttien storage (oletus konttilevy)
#   POHJA                  Debian-pohja local:vztmpl:ssa (oletus: uusin debian-13 listalta)
#   CT_122                 Aivon kontti (oletus 122)
#   TUNNISTE_AJO           nollaustunnisteen polku ajokontissa
#   TUNNISTE_122           nollaustunnisteen polku kontissa 122
#   AIVO_KONTIT_DIR        loki- ja latauskansio isannalla (oletus /root/aivo-kontit)
#
# Verkot, osoitteet ja nimipalvelin luetaan asetustiedostosta (lue_asetukset): valitsin
# --asetukset TIEDOSTO tai oletus $AIVO_KONTIT_DIR/asetukset. Oikea tiedosto on vain isannalla.
# Mallina asetukset.esimerkki (vain RFC 5737 -dokumentaatio-osoitteita).

if [ -z "${BASH_VERSION:-}" ]; then
  echo "Aja bashilla: bash $0" >&2
  exit 2
fi

NFT_TAULU=${NFT_TAULU:-aivo_ajoverkko}
NFT_ASENNUS=${NFT_ASENNUS:-asennus}
TALLENNUS=${TALLENNUS:-konttilevy}
CT_122=${CT_122:-122}
TUNNISTE_AJO=${TUNNISTE_AJO:-/etc/aivo-ajo/nollaustunniste}
TUNNISTE_122=${TUNNISTE_122:-/var/lib/aivo-agentit/ajoverkko/nollaustunniste}
AIVO_KONTIT_DIR=${AIVO_KONTIT_DIR:-/root/aivo-kontit}

KUIVA=""
PCT_ON=""
command -v pct >/dev/null 2>&1 && PCT_ON=1

virhe() { echo "VIRHE: $*"; exit 1; }
# Parametrivirhe ennen lokia: paluukoodi 2.
parametrivirhe() { echo "VIRHE: $*"; exit 2; }

# ---------- asetustiedosto ----------
# Sallitut nimet. Tiedostoa ei ajeta (ei sourcea): rivit jasennetaan ja tarkistetaan.
ASETUS_NIMET="OHJAUSSILTA AJOSILTA KOHDESILTA ULOSSILTA OHJAUS_IP OHJAUS_GW AJO_IP AJO_GW KOHDE_IP KOHDE_GW VALITTAJA_PORTTI VARATUT NIMIPALVELIN INTERNET_TESTI"
ASETUKSET=${ASETUKSET:-}
# lue_asetukset: lukee NIMI=arvo- ja NIMI="arvo arvo" -rivit. Ymparistomuuttuja voittaa
# tiedoston arvon. Tyhja arvo = ei asetettu. Tuntematon nimi tai vaara rivi -> paluukoodi 2.
# Jos --asetukset puuttuu eika oletustiedostoa ole, ei lueta mitaan (arvot ymparistosta).
lue_asetukset() {
  local tiedosto=${ASETUKSET:-$AIVO_KONTIT_DIR/asetukset} rivi nimi arvo n=0
  local lainattu='^([A-Z][A-Z0-9_]*)="([A-Za-z0-9./:_ -]*)"[[:space:]]*$'
  local paljas='^([A-Z][A-Z0-9_]*)=([A-Za-z0-9./:_-]*)[[:space:]]*$'
  if [ ! -e "$tiedosto" ]; then
    [ -z "$ASETUKSET" ] || parametrivirhe "asetustiedostoa $tiedosto ei ole"
    return 0
  fi
  [ -f "$tiedosto" ] && [ -r "$tiedosto" ] || parametrivirhe "asetustiedosto $tiedosto ei ole luettava tiedosto"
  while IFS= read -r rivi || [ -n "$rivi" ]; do
    n=$((n + 1))
    [[ $rivi =~ ^[[:space:]]*(#.*)?$ ]] && continue
    if [[ $rivi =~ $lainattu ]] || [[ $rivi =~ $paljas ]]; then
      nimi=${BASH_REMATCH[1]}; arvo=${BASH_REMATCH[2]}
    else
      parametrivirhe "$tiedosto:$n: rivi ei ole muotoa NIMI=arvo (sallitut merkit A-Z a-z 0-9 . / : _ -)"
    fi
    [[ " $ASETUS_NIMET " == *" $nimi "* ]] || parametrivirhe "$tiedosto:$n: tuntematon asetus $nimi"
    if [ -z "${!nimi:-}" ] && [ -n "$arvo" ]; then printf -v "$nimi" '%s' "$arvo"; fi
  done <"$tiedosto"
  echo "asetukset: $tiedosto"
}

# RFC 5737 -dokumentaatio-osoite (esimerkkitiedoston osoitteet).
dokumentaatio_ip() {
  [[ $1 =~ ^(192\.0\.2|198\.51\.100|203\.0\.113)\.([0-9]{1,3})$ ]] && [ "${BASH_REMATCH[2]}" -le 255 ]
}

# vaadi_osoite NIMI: muuttujassa on IPv4-osoite. Esimerkkiosoite kelpaa vain kuiva-ajoon.
# Puuttuva tai vaara arvo -> paluukoodi 2 ennen mitaan muutosta.
vaadi_osoite() {
  local nimi=$1 arvo=${!1:-} o='(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
  [ -n "$arvo" ] || parametrivirhe "$nimi puuttuu (asetustiedosto tai ymparistomuuttuja, ei oletusta)"
  [[ $arvo =~ ^$o\.$o\.$o\.$o$ ]] || parametrivirhe "$nimi '$arvo' ei ole IPv4-osoite"
  if [ "${TILA:-}" = --aja ] && dokumentaatio_ip "$arvo"; then
    parametrivirhe "$nimi $arvo on esimerkkiosoite (RFC 5737): kelpaa vain --kuiva-ajoon"
  fi
}
huom() { echo "HUOM: $*"; }

# Tulostaa komennon aina. Ajaa sen vain, jos --aja.
aja() {
  local s
  s=$(printf '%q ' "$@")
  if [ -n "$KUIVA" ]; then
    echo "KUIVA + ${s% }"
  else
    echo "+ ${s% }"
    "$@"
  fi
}

# Vain luku -tarkistus: ajetaan aina, jos pct on saatavilla.
# Kuiva-ajossa ilman pct:ta tarkistus ohitetaan nakyvasti.
voi_tarkistaa() {
  if [ -n "$PCT_ON" ]; then return 0; fi
  [ -n "$KUIVA" ] || virhe "pct puuttuu: aja Proxmox-isannalla rootina"
  echo "OHITETTU (ei pct:ta tassa koneessa): $*"
  return 1
}

# Yhteinen alku: tila (--kuiva/--aja), loki ja ajon lukko.
aloita() {
  local nimi=$1
  case "${TILA:-}" in
    --kuiva) KUIVA=1 ;;
    --aja) KUIVA="" ;;
    *) virhe "anna --kuiva tai --aja" ;;
  esac
  if [ -z "$KUIVA" ]; then
    [ "$(id -u)" = 0 ] || virhe "aja rootina isannalla"
    [ -n "$PCT_ON" ] || virhe "pct puuttuu: aja Proxmox-isannalla"
  fi
  local kansio="$AIVO_KONTIT_DIR/loki"
  if ! mkdir -p "$kansio" 2>/dev/null || [ ! -w "$kansio" ]; then
    [ -n "$KUIVA" ] || virhe "lokikansio $kansio ei ole kirjoitettava"
    kansio=$(mktemp -d /tmp/aivo-kontit-kuiva.XXXXXX)
  fi
  chmod 700 "$kansio" 2>/dev/null || true
  LOKI="$kansio/$nimi.$(date +%Y%m%d-%H%M%S).txt"
  exec > >(tee -a "$LOKI") 2>&1
  TEE_PID=$!
  # Vain yksi aivo-kontit-skripti kerrallaan.
  exec 9>"$kansio/.ajolukko"
  flock -n 9 || virhe "toinen aivo-kontit-skripti on kaynnissa"
  echo "== $nimi $(date -Is) tila=${TILA} loki=$LOKI"
}

lopeta_loki() {
  exec >&- 2>&-
  [ -n "${TEE_PID:-}" ] && wait "$TEE_PID" 2>/dev/null || true
}

tarkista_ct_numero() {
  [[ ${1:-} =~ ^[1-9][0-9]{2,8}$ ]] || virhe "CT-numero '$1' ei kelpaa"
}

# Palauttaa 0, jos numerolla on jo kontti tai virtuaalikone missa tahansa solmussa.
ct_varattu() {
  local id=$1 f
  for f in /etc/pve/nodes/*/lxc/"$id".conf /etc/pve/nodes/*/qemu-server/"$id".conf; do
    [ -e "$f" ] && return 0
  done
  return 1
}

tarkista_vapaa() {
  local id=$1
  voi_tarkistaa "CT$id vapaa" || return 0
  if ct_varattu "$id"; then virhe "CT$id on jo kaytossa - valitse toinen numero"; fi
  echo "OK CT$id on vapaa"
}

tarkista_olemassa() {
  local id=$1
  voi_tarkistaa "CT$id olemassa" || return 0
  [ -e "/etc/pve/lxc/$id.conf" ] || virhe "CT$id ei ole tassa solmussa"
  echo "OK CT$id on olemassa"
}

# Lukko (esim. snapshot-delete, backup) estaa muutokset: virheloki 3.12.
tarkista_lukko() {
  local id=$1 l
  voi_tarkistaa "CT$id lukko" || return 0
  l=$(pct config "$id" | sed -n 's/^lock: //p')
  [ -z "$l" ] || virhe "CT$id on lukossa ($l) - selvita ensin, ala jatka"
  echo "OK CT$id ei lukkoa"
}

snapshot_on() {
  pct listsnapshot "$1" | awk '{print $2}' | grep -qx -- "$2"
}

# Ajo- ja kohdekontin rajat: unprivileged, ei mp/dev/lxc./features, onboot 0.
tarkista_config() {
  local id=$1 silta=$2 c
  voi_tarkistaa "CT$id asetukset" || return 0
  c=$(pct config "$id")
  grep -qx 'unprivileged: 1' <<<"$c" || virhe "CT$id ei ole unprivileged"
  if grep -qE '^((mp|dev)[0-9]+|features|hookscript):|^lxc\.' <<<"$c"; then
    virhe "CT$id:ssa on kielletty rivi (mp/dev/lxc./features/hookscript)"
  fi
  if grep -q '^onboot: 1' <<<"$c"; then virhe "CT$id: onboot 1"; fi
  local n
  n=$(grep -cE '^net[0-9]+:' <<<"$c" || true)
  [ "$n" = 1 ] || virhe "CT$id: verkkoliitantoja $n (pitaa olla 1)"
  grep -qE "^net0: .*bridge=${silta}(,|$)" <<<"$c" || virhe "CT$id ei ole sillassa $silta"
  tarkista_ei_palomuuria "$id" "$c"
  echo "OK CT$id asetukset: unprivileged, ei mp/dev/lxc./features, onboot 0, vain $silta, firewall=0"
}

# Proxmoxin palomuurilippu (firewall=1) kytkee kontin sillaan valisillan fwbr<CT>i<N> ja
# veth-parin fwln/fwpr kautta. Silloin sillassa ei nay kontin omaa porttia, porttitarkistus ei
# voi sitoa porttia konttiin, ja pve-firewallin saannot voivat pudottaa paketteja ennen
# ajoverkon taulua (estotestien laskuritodiste sekoaisi). Siksi kontit ovat firewall=0.
palomuuriportti_re() { echo "^(fwbr|fwln)${1}i[0-9]+$|^fwpr${1}p[0-9]+$"; }
tarkista_ei_palomuuria() {
  local id=$1 c=${2:-} l
  voi_tarkistaa "CT$id firewall=0" || return 0
  [ -n "$c" ] || c=$(pct config "$id")
  if grep -qE '^net[0-9]+: (.*,)?firewall=1(,|$)' <<<"$c"; then
    virhe "CT$id: verkkoliitannassa firewall=1 (pitaa olla 0, valisilta fwbr ohittaisi porttitarkistuksen)"
  fi
  l=$(ls /sys/class/net 2>/dev/null | grep -E "$(palomuuriportti_re "$id")" || true)
  [ -z "$l" ] || virhe "CT$id: palomuurin valiliitanta olemassa: $(tr '\n' ' ' <<<"$l")"
}

# Siltaviittaus kontin tai virtuaalikoneen asetuksissa kaikissa solmuissa.
# Paluu: 0 = viittaus loytyi (tiedostot tulostetaan), 1 = ei viittausta, 2 = lukuvirhe.
# nullglob: ilman virtuaalikoneita kirjaimellinen glob antaisi grepille paluuarvon 2
# osumasta huolimatta, eika if-ehto laukeaisi. Tyhja lista ei saa paatya grepille
# (se lukisi silloin syotetta).
silta_viitattu() {
  local s=$1 juuri=${2:-/etc/pve/nodes} rc=0 out
  local -a confit
  mapfile -t confit < <(shopt -s nullglob; for f in "$juuri"/*/lxc/*.conf "$juuri"/*/qemu-server/*.conf; do echo "$f"; done)
  [ "${#confit[@]}" -gt 0 ] || return 1
  out=$(grep -lsE "bridge=$s(,|$)|^lxc\.net\.[0-9]+\.link *[=:] *$s *$" "${confit[@]}" </dev/null) || rc=$?
  if [ -n "$out" ]; then echo "$out"; return 0; fi
  [ "$rc" = 1 ] && return 1
  return 2
}

# Silta: olemassa, ei fyysista porttia, isannan osoite = yhdyskaytava.
# Kolmas parametri (valinnainen): kontit, joiden portit sillassa sallitaan. Portin pitaa
# olla kontin oma veth<CT>i<N> (firewall=0): fwpr/fwln/tap ja vieraat kontit hylataan.
tarkista_silta() {
  local silta=$1 gw=$2 sallitut=${3:-} portit p ct
  [ -n "$silta" ] || virhe "silta puuttuu (AJOSILTA/KOHDESILTA)"
  voi_tarkistaa "silta $silta" || return 0
  ip link show "$silta" >/dev/null 2>&1 || virhe "siltaa $silta ei ole - aja ensin luo-ajoverkko.sh"
  portit=$(ls "/sys/class/net/$silta/brif" 2>/dev/null || true)
  for p in $portit; do
    [[ $p =~ ^veth([0-9]+)i[0-9]+$ ]] \
      || virhe "sillassa $silta on muu kuin kontin oma portti: $p (sallittu vain veth<CT>i<N>, firewall=0)"
    ct=${BASH_REMATCH[1]}
    if [ -n "$sallitut" ] && [[ " $sallitut " != *" $ct "* ]]; then
      virhe "sillassa $silta on vieraan kontin portti: $p (sallittu: $sallitut)"
    fi
  done
  ip -4 -o addr show dev "$silta" | grep -q " ${gw}/" \
    || virhe "isannan osoite $gw ei ole sillassa $silta"
  echo "OK silta $silta: ei fyysista porttia, isanta $gw"
}

tarkista_nft() {
  voi_tarkistaa "nft-taulu $NFT_TAULU" || return 0
  nft list table inet "$NFT_TAULU" >/dev/null 2>&1 \
    || virhe "nft-taulua inet $NFT_TAULU ei ole - aja ensin luo-ajoverkko.sh"
  echo "OK nft-taulu inet $NFT_TAULU on olemassa"
}

tarkista_tallennus() {
  voi_tarkistaa "storage $TALLENNUS" || return 0
  pvesm status --storage "$TALLENNUS" 2>/dev/null | awk 'NR>1{print $2,$3}' \
    | grep -qE '^lvmthin active$' \
    || virhe "storage $TALLENNUS ei ole aktiivinen lvmthin (snapshot vaatii)"
  echo "OK storage $TALLENNUS (lvmthin, aktiivinen)"
}

valitse_pohja() {
  if [ -n "${POHJA:-}" ]; then
    :
  elif [ -n "$PCT_ON" ]; then
    POHJA=$(pveam list local 2>/dev/null | awk '{print $1}' \
      | sed -n 's#^local:vztmpl/##p' \
      | grep -E '^debian-13-standard_.*_amd64\.tar\.(zst|xz|gz)$' | sort -V | tail -n 1)
    [ -n "$POHJA" ] || virhe "Debian 13 -pohjaa ei ole: pveam update; pveam available --section system; pveam download local <pohja>"
  else
    POHJA="debian-13-standard_VERSIO_amd64.tar.zst"
    echo "OHITETTU: pohjaa ei voi valita ilman pct:ta, kaytetaan paikkamerkkia"
  fi
  if [ -n "$PCT_ON" ]; then
    pveam list local | awk '{print $1}' | grep -qx "local:vztmpl/$POHJA" \
      || virhe "pohjaa $POHJA ei ole storagessa local"
  fi
  echo "OK pohja $POHJA"
}

# Odottaa, etta kontin verkko on ylhaalla (enintaan 60 s).
odota_verkko() {
  local id=$1 i
  [ -n "$KUIVA" ] && { echo "KUIVA (odota verkko CT$id)"; return 0; }
  for i in $(seq 1 30); do
    pct exec "$id" -- ip -4 -o addr show dev eth0 2>/dev/null | grep -q inet && return 0
    sleep 2
  done
  virhe "CT$id verkko ei noussut 60 s:ssa"
}

# Yhteyskoe kontista: palauttaa 0, jos TCP-yhteys syntyy.
tcp_kontista() {
  local id=$1 kohde=$2 portti=$3
  pct exec "$id" -- timeout 7 bash -c 'exec 3<>"/dev/tcp/$0/$1"' "$kohde" "$portti" 2>/dev/null
}

# Kontin pysaytys: siisti sammutus, sitten pakotettu.
pysayta() {
  local id=$1
  if [ -n "$KUIVA" ]; then
    aja pct shutdown "$id" --timeout 60
    return 0
  fi
  if pct status "$id" | grep -q 'status: running'; then
    aja pct shutdown "$id" --timeout 60 || aja pct stop "$id"
  fi
  pct status "$id" | grep -q 'status: stopped' || virhe "CT$id ei pysahtynyt"
  echo "OK CT$id pysaytetty"
}

# Mitatoi kontin 122 nollaustunnisteen (uutta ajoa ei aloiteta ennen uutta tunnistetta).
# Tiedosto tyhjennetaan: arvattavaa merkkijonoa ei kirjoiteta. Kontin 122 koodin
# pitaa hyvaksya vain muoto ^[0-9a-f]{64}$.
mitatoi_122() {
  if [ -z "$KUIVA" ] && ! pct status "$CT_122" | grep -q 'status: running'; then
    huom "CT$CT_122 ei ole kaynnissa: tunnistetta ei voitu mitatoida (vanha tunniste ei kelpaa, koska ajokontti palautetaan)"
    return 0
  fi
  aja pct exec "$CT_122" -- sh -c '
    set -e
    f=$1; d=$(dirname "$f")
    [ -d "$d" ] || exit 0
    umask 077
    : > "$f.uusi"
    chown aivo-agentti:aivo-agentti "$f.uusi"
    mv -f "$f.uusi" "$f"' sh "$TUNNISTE_122"
}

# Asennusikkuna ei saa olla auki osoitteelle (nollauksen jalkeen ajetaan vapaita komentoja).
tarkista_ikkuna_kiinni() {
  local ip=$1
  voi_tarkistaa "asennusikkuna $ip" || return 0
  if nft get element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $ip }" >/dev/null 2>&1; then
    virhe "asennusikkuna on auki osoitteelle $ip - sulje: nft delete element inet $NFT_TAULU $NFT_ASENNUS { $ip }"
  fi
  echo "OK asennusikkuna kiinni ($ip)"
}

# Luontiskriptien EXIT-trappiin: kesken jaanyt kontti pysaytetaan, ei poisteta.
kesken_jaanyt() {
  local id=$1
  [ -z "$KUIVA" ] || return 0
  [ -e "/etc/pve/lxc/$id.conf" ] || return 0
  echo "KESKEN: CT$id luotiin, mutta asennus ei valmistunut. Kontti pysaytetaan ja jatetaan talteen."
  pct stop "$id" >/dev/null 2>&1 || true
  echo "Tarkista loki. Uusinta vaatii vapaan numeron; vanhan kontin poisto vain Tonyn paatoksella."
}
