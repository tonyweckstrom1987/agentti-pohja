#!/usr/bin/env bash
# koonti.sh - VAIN LUKU: tulostaa stdoutiin koodin ja dokumentit otsikolla "=== tiedosto ===".
# Mukaan: *.py, tests/*.py, DEPLOY.md, README.md, systemd/*.
# EI koskaan: arkisto/, profiili/, *.env, *.log, ehdotukset/, .git. Ei kirjoita mitaan, ei poista mitaan.
set -euo pipefail
export LC_ALL=C
cd "$(dirname "${BASH_SOURCE[0]}")"

for f in *.py tests/*.py DEPLOY.md README.md systemd/*; do
  [ -f "$f" ] && [ ! -L "$f" ] || continue          # vain tavalliset tiedostot, ei symlinkkeja
  case "$f" in
    arkisto/*|profiili/*|ehdotukset/*|.git/*|*.env|*.log) continue ;;   # varmuusrajaus
  esac
  printf '=== %s ===\n' "$f"
  cat -- "$f"
  printf '\n'
done
