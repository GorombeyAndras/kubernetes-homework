#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="gf9l18"
RELEASE="webapp"
CHART="./helm/webapp"

if ! command -v helm >/dev/null 2>&1; then
  echo "Hiba: a Helm nincs telepítve." >&2
  exit 1
fi

# telepít, ha a release nem létezik; frissít, ha igen
helm upgrade --install "$RELEASE" "$CHART" \
  --namespace "$NAMESPACE" \
  --create-namespace

helm status "$RELEASE" --namespace "$NAMESPACE"