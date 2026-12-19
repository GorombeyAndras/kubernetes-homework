# webapp Helm chart

Telepítés / frissítés: `./deploy.sh` (a repó gyökeréből)
Eltávolítás: `helm uninstall webapp -n gf9l18`

Fő értékek a `values.yaml`-ban: `python.*`, `hpa.*`, `nginx.*`, `loadGenerator.*`.
Felülírás: `helm upgrade --install webapp ./helm/webapp -n gf9l18 --set loadGenerator.config.requestInterval=2`