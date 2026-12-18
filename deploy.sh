#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="gf9l18"
RELEASE="webapp"

command -v helm >/dev/null || { echo "Helm nincs telepítve"; exit 1; }

helm upgrade --install "$RELEASE" ./helm/webapp \
  --namespace "$NAMESPACE" --create-namespace

helm status "$RELEASE" --namespace "$NAMESPACE"