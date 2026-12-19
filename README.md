# Kubernetes házi feladat: kétrétegű webalkalmazás (Nginx + Python)

Neptun-kód / névtér: gf9l18

## 1. Alkalmazás áttekintése

Az alkalmazás egy egyszerű, kétrétegű webalkalmazás, amit Kubernetesen futtatok. Három komponensből áll:

- Nginx frontend: egy egyszerű HTML oldalt szolgál ki, és az /api/... és /health kéréseket továbbítja a Python backendnek (reverse proxy). Kívülről NodePort Service-en keresztül érhető el (port: 31891).
- Python backend: Flask alkalmazás, négy végponttal:
  - /api/message: egy egyszerű JSON üzenetet ad vissza,
  - /api/info: a backend példány hostnevét és verzióját adja (ebből látszik, melyik Pod válaszolt),
  - /api/compute?seconds=N: prímszámokat keres N másodpercig (max. 15), így CPU-terhelést okoz,
  - /health: 200-as választ ad, ezt használja a readiness és a liveness probe.
- Load generator: ugyanaz a Python image, de APP_MODE=load-generator móddal indul. Folyamatosan /api/compute kéréseket küld a backend Service-nek, így CPU-terhelést hoz létre, ami elindítja a Horizontal Pod Autoscalert (HPA).

Az Nginx, a Python backend és a load generator külön Deployment. A backend 2 és 5 replika között skálázódik a HPA-val. Minden erőforrás a gf9l18 névtérben fut.

## 2. Architektúra

```
   Böngésző / HTTP kliens
            |
            | http://<node-ip>:31891   (NodePort)
            v
   +-------------------------+
   | Service: nginx-frontend |   NodePort 31891 -> 80
   +-------------------------+
            |
            v
   +-------------------------+      ConfigMap: nginx-config
   | Deployment: nginx       | <--- (default.conf, index.html)
   | (1 replika)             |
   +-------------------------+
            |
            | http://python-backend:8342  (Service DNS-név)
            v
   +-------------------------+
   | Service: python-backend |   ClusterIP, 8342 -> 5000
   +-------------------------+
            |
            v
   +-------------------------+      HPA: python-hpa
   | Deployment:             | <--- (2-5 replika, CPU cél: 50%)
   | python-backend          |
   | (APP_MODE=server)       |
   +-------------------------+
            ^
            | http://python-backend:8342  (közvetlenül, az Nginx megkerülésével)
            |
   +-------------------------+      ConfigMap: load-generator-config
   | Deployment:             | <--- (BACKEND_URL, REQUEST_INTERVAL,
   | python-load-generator   |       COMPUTE_DURATION, CONCURRENT_REQUESTS)
   | (APP_MODE=load-generator|
   |  1 replika)             |
   +-------------------------+
```

A kommunikáció mindenhol Service DNS-néven megy, Pod IP-ket sehol nem használok. Az Nginx és a load generator is a python-backend Service-t éri el, a Service osztja szét a kéréseket a backend Podok között.

## 3. Docker image készítése

A Python alkalmazás a python-app mappában van (app.py, Dockerfile, requirements.txt). Az image a hivatalos python:3.12-slim image-re épül. A backend és a load generator ugyanazt az image-et használja, a módot az APP_MODE környezeti változó dönti el (server vagy load-generator).

Build és feltöltés Docker Hubra (a klaszter node-jai onnan húzzák le az image-et, ezért a repónak publikusnak kell lennie):

```
cd python-app
docker build -t gorombeyandras/python-homework:1.0 .
docker push gorombeyandras/python-homework:1.0
```

A rolling update kísérlethez készült egy második verzió is (az /api/message szövege módosítva):

```
docker build -t gorombeyandras/python-homework:2.0 .
docker push gorombeyandras/python-homework:2.0
```

Helyi kipróbálás:

```
docker run --rm -p 5000:5000 gorombeyandras/python-homework:1.0
curl http://localhost:5000/api/info
```

## 4. Kubernetes telepítés (nyers manifesztekkel)

A manifesztek a k8s/ mappában vannak. A telepítésnél a sorrend számít, mert az Nginx induláskor feloldja a python-backend nevet, ezért a Service-nek előbb léteznie kell:

```
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/python-deployment.yaml
kubectl apply -f k8s/python-service.yaml
kubectl apply -f k8s/nginx-configmap.yaml
kubectl apply -f k8s/nginx-deployment.yaml
kubectl apply -f k8s/nginx-service.yaml
kubectl apply -f k8s/load-generator-configmap.yaml
kubectl apply -f k8s/python-hpa.yaml
kubectl apply -f k8s/load-generator-deployment.yaml
```

Ellenőrzés:

```
kubectl get all -n gf9l18
kubectl get endpoints -n gf9l18
```

A python-backend endpoint alatt két IP:5000 címnek kell szerepelnie. A frontend elérése: http://<node-ip>:31891.

Fontosabb beállítások:

- Python backend: 2 replika, 5000-es konténerport, readiness és liveness probe a /health végponton. A Service ClusterIP, a portja 8342, a targetPort 5000.
- Nginx: 1 replika, a konfigurációt és a HTML oldalt a nginx-config ConfigMap adja (fájlként mountolva, subPath-szal). A Service NodePort típusú (31891 -> 80).
- Load generator: 1 replika, a beállításait envFrom-mal kapja a load-generator-config ConfigMapből.
- HPA: python-hpa.yaml, autoscaling/v2.

## 5. Terheléskeltés (load generator)

A load generator ugyanabból az image-ből indul, APP_MODE=load-generator móddal. Minden körben CONCURRENT_REQUESTS darab párhuzamos kérést küld a backend /api/compute végpontjára (ThreadPoolExecutor-ral), megvárja, hogy mind befejeződjön, majd REQUEST_INTERVAL másodpercet alszik, és ezt végtelenül ismétli. Az eredményeket és a hibákat logolja.

A beállítások a load-generator-config ConfigMapben vannak, nem a kódban:

| Paraméter | Jelentés | Kezdeti érték |
|---|---|---|
| BACKEND_URL | A backend Service címe | http://python-backend:8342 |
| REQUEST_INTERVAL | Szünet a kérés-csomagok között (mp) | 1 |
| COMPUTE_DURATION | Egy számítás hossza (mp) | 5 |
| CONCURRENT_REQUESTS | Párhuzamos kérések száma egy csomagban | 3 |

Az érdemi "gombok" a CONCURRENT_REQUESTS és a COMPUTE_DURATION, mert a számítás ideje dominál. A REQUEST_INTERVAL kevésbé számít, mivel a csomag csak a számítások befejezése után vár.

Fontos: a ConfigMapből kapott környezeti változók a konténer indulásakor kerülnek be, és később nem frissülnek. Ezért a ConfigMap módosítása után újra kell indítani a Deploymentet:

```
kubectl apply -f k8s/load-generator-configmap.yaml
kubectl rollout restart deployment/python-load-generator -n gf9l18
```

Az indulási logsor kiírja az aktuális értékeket (interval=... duration=... concurrency=...), ebből ellenőrizhető, hogy az új beállítás érvényesült.

Kísérletek:

| Kísérlet | Beállítás (interval / duration / concurrency) | Eredmény |
|---|---|---|
| Alacsony terhelés | 10 / 1 / 1 | Alacsony CPU, a HPA visszaáll a 2 replikás minimumra (cpu: 18%/50%) |
| Alapérték | 1 / 5 / 3 | A HPA 5 replikára skáláz (cpu: 153%/50%, ill. 194%/50%) |
| Magas terhelés | 1 / 5 / 5 | A HPA a maximumra, 5 replikára skáláz (cpu: 267%/50%) |

A kimenetek és képernyőmentések a 10.7, 10.8 és 10.9 pontban vannak.

## 6. Erőforrás-kezelés

Minden Deploymentnek van CPU és memória request és limit értéke:

| Komponens | CPU request | CPU limit | Memória request | Memória limit |
|---|---|---|---|---|
| Python backend | 100m | 500m | 128Mi | 256Mi |
| Nginx frontend | 50m | 250m | 64Mi | 128Mi |
| Load generator | 50m | 200m | 64Mi | 128Mi |

Request és limit különbsége. A request a garantált minimum: a scheduler ez alapján választ node-ot a Podnak, és ennyi erőforrás mindig rendelkezésre áll. A limit a felső korlát, ennél többet a konténer nem használhat.

CPU-limit túllépése. A CPU összenyomható erőforrás. Ha a konténer többet akarna használni a limitnél, a kernel visszafogja (throttling), tehát lassabban fut, de nem áll le és nem indul újra.

Memóriahatár túllépése. A memória nem összenyomható. Ha a konténer túllépi a limitet, a kernel kilövi (OOMKilled, exit code 137), a kubelet pedig újraindítja a konténert. Ismétlődő esetben CrashLoopBackOff lesz. A HPA ebben nem játszik szerepet, mert CPU alapján skáláz.

Miért fontos a CPU request a HPA-nak? A HPA a kihasználtságot a requesthez viszonyítva számolja (tényleges használat / request). Request nélkül nem tud százalékot számolni, a célérték <unknown> marad, és nem skáláz.

Melyik komponens használja a legtöbb CPU-t a magas terhelésnél? A python-backend, mert ott fut a CPU-igényes prímkeresés. A load generator csak kéréseket küld és vár, az Nginx csak továbbít, ezek CPU-használata elenyésző. Ezt támasztja alá, hogy a HPA a backend Podok CPU-kihasználtságát mérte 267%-osnak a magas terhelésnél (10.8 pont). Terhelés nélkül a kubectl top pods mindhárom Podra elenyésző értéket mutat (10.6 pont).

## 7. HPA (Horizontal Pod Autoscaler)

A python-hpa a python-backend Deploymentet skálázza:

- API verzió: autoscaling/v2
- Replikák: minimum 2, maximum 5
- Metrika: CPU-kihasználtság, cél: 50% (átlagosan)

A kihasználtság a request-hez viszonyított érték: tényleges CPU-használat / CPU request. 100m request mellett az 50% azt jelenti, hogy a HPA akkor elégedett, ha a Podok átlagosan kb. 50m CPU-t használnak. A kívánt replikaszám:

```
kívánt = felkerekítve( jelenlegi replikaszám × mért kihasználtság / cél )
```

Metrikákhoz a metrics-server szükséges (a klaszteren elérhető volt, kubectl top működött).

Megfigyelések a kísérletek során:

- A kísérlet (alap): terhelés nélkül a backend 2 replikán fut, a mért érték cpu: 1%/50% (10.5 pont). A load generator alacsony terhelésénél (10 / 1 / 1) ez kb. 18%/50%.
- B kísérlet (felskálázás): az alap 1 / 5 / 3 beállításnál a HPA már 5 replikára skálázott (mért érték: cpu: 153%/50%, ill. 194%/50%). Az 1 / 5 / 5 beállításnál a mért érték cpu: 267%/50% volt, a replikaszám 5 (a maximum), több nem lett (10.8 pont).
- C kísérlet (visszaskálázás): a terhelés csökkentése után a HPA lefelé lassabban reagál (kb. 5 perc stabilizációs ablak, és lépésenként csökkent). Először 3 replikán állt meg (cpu: 49%/50%), mert a terhelés ennyi Podnál volt egyensúlyban (3 × 49m ≈ 147m összmunka). Még alacsonyabb terhelés mellett (10 / 1 / 1) nagyjából 15 perc alatt visszatért a 2-es minimumra (cpu: 18%/50%, 10.9 pont).

A HPA-t a következő parancsokkal követtem:

```
kubectl get hpa -n gf9l18
kubectl top pods -n gf9l18
kubectl describe hpa python-hpa -n gf9l18
```

A describe Events része mutatja a SuccessfulRescale eseményeket.

Összefüggés: a CPU request a nevezője a kihasználtságnak. Kisebb request mellett ugyanaz a terhelés magasabb százalékot ad, ezért a HPA hamarabb skáláz. A mért érték a Podok átlaga, ezért több Pod mellett az átlag csökken, és a rendszer egyensúlyba kerül.

## 8. Hibatűrés

Ebben a szakaszban azt mutatom meg, mi történik, ha egy Podot kézzel törlök. A kísérleteket a 2 replikás backendnél és az 1 replikás Nginxnél is elvégeztem.

### 8.1 Python backend Pod törlése

A törlés előtt két backend Pod futott (python-backend-588bdccf8b-84xwm és ...-m4rxf):

![A futó Podok a törlés előtt](docs/img/10-a-pods-before.png)

A második Podot töröltem:

![A python-backend-588bdccf8b-m4rxf Pod törlése](docs/img/10-b-delete-python-pod.png)

A törlés után megjelent egy új Pod (python-backend-588bdccf8b-7zl8t), a régi helyett:

![A Podok a törlés után: az új Pod már fut](docs/img/10-c-pods-after.png)

A kubectl get pods -n gf9l18 -w kimenetén látszik az új Pod életciklusa. Amint a régi Pod Terminating állapotba került, az új elindult: Pending, ContainerCreating, Running, végül 1/1 Ready. Az egész kb. 6 másodperc volt.

![A Podok figyelése a törlés közben](docs/img/10-d-pods-watch.png)

Az alkalmazás az Nginxen keresztül tovább működik, a válaszban szereplő hostname már az új Podé:

![Az /api/info válasza az új Poddal](docs/img/10-e-frontend-new-host.png)

### 8.2 Nginx Pod törlése

Az Nginx Podot (nginx-frontend-79d7cf776d-bl58r) is töröltem:

![Az Nginx Pod törlése](docs/img/11-a-delete-nginx-pod.png)

A figyelés kimenetén látszik, hogy a régi Pod Terminating lett, és azonnal elindult egy új (nginx-frontend-79d7cf776d-626qw):

![Az új Nginx Pod létrejötte](docs/img/11-b-pods-watch.png)

Kis idő múlva az új Pod már Running, 1/1:

![Az új Nginx Pod fut](docs/img/11-c-pods-after.png)

A frontend ezután is működik:

![A frontend az új Nginx Poddal](docs/img/11-d-frontend-works.png)

Mivel az Nginxből csak 1 replika van, a régi Pod törlése és az új Pod Ready állapota között nincs, aki kiszolgálja a kéréseket, ezért ott rövid kiesés várható. A Pythonnál 2 replika van, így közben a másik Pod kiszolgálja a kéréseket. (A kiesés időtartamát külön nem mértem.)

### 8.3 Kérdések

What is the role of a Deployment?

A Deployment határozza meg a végcélt, amit el szeretnénk érni, azt az állapotot, amit fenn szeretnénk tartani (pl. hogy 2 Podunk legyen).

What is the role of a ReplicaSet?

A ReplicaSet lényege, hogy fenntartsa a Deployment által meghatározott Podokat. Ha például törlünk egy Podot, akkor létrehoz egy újat.

What is the role of a Service?

Elérhetővé tesz egy alkalmazást egy endpointon keresztül, még akkor is, ha a workload több backenden oszlik el. Fenntart egy állandó DNS-nevet, így amikor a Podok törlődnek, és módosul az IP-címük, nekünk nem kell a címmódosítással foglalkozni. Ezen kívül a terheléselosztásért is felel a Podok között.

Why does deleting a Pod not permanently break the application?

Mert a ReplicaSet gondoskodik róla, hogy rövid időn belül helyreállítsa a Podok számát. Amíg kevesebb Pod van (mert még nem indult el az új), a Service a maradék között osztja el a terhelést.

What happens to the HPA replica count when a Python Pod is deleted?

A tényleges replikák száma eggyel csökken, majd szinte rögtön utána visszaáll az eredeti értékre, mert a felkonfigurált replikaszámot (ami természetesen nem változott) fenn akarja tartani.

## 9. Helm

A teljes alkalmazás Helm chartként is telepíthető. A chart a helm/webapp mappában van (a chart neve: gf9l18hw). Tartalmazza a Python Deploymentet, Service-t és HPA-t, az Nginx Deploymentet, Service-t és ConfigMapet, valamint a load generator Deploymentet és ConfigMapet. A névteret nem a chart hozza létre, hanem a Helm --create-namespace kapcsolója.

Az állítható értékek a values.yaml-ban vannak (python.*, hpa.*, nginx.*, loadGenerator.*): image és tag, replikák, CPU/memória request és limit, HPA min/max/cél, NodePort, valamint a load generator paraméterei. A templatek nem tartalmaznak beégetett értékeket.

A load generator és az Nginx Deploymentben van egy checksum/config annotáció, ami a ConfigMap tartalmának hash-e. Ha a ConfigMap változik, a hash is változik, így a Helm upgrade automatikusan újraindítja a Podokat, nincs szükség kézi rollout restart-ra.

Telepítés és frissítés (egy paranccsal, a repó gyökeréből):

```
./deploy.sh
```

A script ellenőrzi, hogy a Helm telepítve van-e, majd helm upgrade --install webapp ./helm/webapp --namespace gf9l18 --create-namespace paranccsal telepít (ha a release még nem létezik) vagy frissít (ha már létezik), végül kiírja a release állapotát.

Ellenőrzés:

```
helm lint ./helm/webapp
helm template webapp ./helm/webapp --namespace gf9l18
helm list -n gf9l18
helm status webapp -n gf9l18
helm get values webapp -n gf9l18
```

Konfiguráció módosítása: a values.yaml-ban átírom az értéket (pl. loadGenerator.config.requestInterval), majd újra futtatom a ./deploy.sh-t. A Helm új revíziót hoz létre (helm history webapp -n gf9l18), a load generator Pod újraindul, és a logban az új érték jelenik meg.

Eltávolítás:

```
helm uninstall webapp -n gf9l18
```

Az uninstall törli mindazt, amit a release létrehozott (Deploymentek, Podok, Service-ek, ConfigMapek, HPA). A névtér megmarad, mert azt nem a release hozta létre, hanem a --create-namespace kapcsoló, így a Helm nem kezeli az életciklusát. Ugyanazzal a ./deploy.sh-val az alkalmazás újra telepíthető.

Megjegyzés: a Python Deployment replicas: 2 értéket tartalmaz. Ha a HPA közben felskálázta, egy helm upgrade átmenetileg visszaállíthatja 2-re, de a HPA utána újra felskáláz.

## 10. Tesztek eredménye

A tesztek a feladat 16 lépését követik. Minden kimenetet és képernyőmentést a jump szerveren (kubectl, helm), illetve a böngészőben (SSH-alagúton keresztül, localhost:8080) készítettem.

### 10.1 Access the frontend

A frontend az Nginx NodePort Service-én keresztül érhető el. A böngészőből SSH-alagúton át (ssh -L 8080:<node-ip>:31891) a localhost:8080 címen nyílik meg:

![A frontend oldala böngészőben](docs/img/01-frontend-localhost.png)

### 10.2 Call /api/message

![Az /api/message válasza](docs/img/02-api-message.png)

### 10.3 Call /api/info repeatedly

Az /api/info ismételt hívásánál a hostname mező különböző backend Podok nevét adja vissza, vagyis a Service elosztja a kéréseket a Podok között:

![Az /api/info válasza: az egyik backend Pod](docs/img/03-api-info-a.png)

![Az /api/info válasza: egy másik backend Pod](docs/img/03-api-info-b.png)

![Az /api/info válasza: ismételt hívás](docs/img/03-api-info-c.png)

### 10.4 Call /api/compute

A gomb 5 másodpercig prímszámokat keres. A válaszban látszik a számítást végző Pod neve, a futási idő és az eredmény:

![Az /api/compute válasza](docs/img/04-api-compute.png)

### 10.5 Inspect backend replicas

Terhelés nélkül csak 2 backend replika van (2/2), a HPA célértéke cpu: 1%/50%:

![kubectl get all -n gf9l18: 2 backend replika](docs/img/05-get-all-2-replicas.png)

### 10.6 Inspect resource consumption

Terhelés nélkül a backend Podok 1m CPU-t és 26Mi memóriát használnak, az Nginx 0m CPU-t és 7Mi memóriát:

![kubectl top pods -n gf9l18](docs/img/06-top-pods.png)

Kérdések és válaszok:

1. What is the difference between CPU requests and CPU limits?

A CPU request meghatározza, hogy minimum mennyi CPU-nak kell rendelkezésre állnia, a limit pedig a felső plafont állítja be neki, aminél többet nem tudunk használni.

2. What happens when a container tries to consume more CPU than its limit?

Nem tud, a limit egy "hard cap", semmi esetben sem tudja azt átlépni. A konténer nem áll le, csak lassabb lesz.

3. What happens when a container exceeds its memory limit?

A konténer leáll, és a RestartPolicy szerint újraindul vagy nem.

4. Why are CPU requests important for HPA?

A HPA a kihasználtságot a CPU request alapján számolja: kihasználtság = jelenlegi használat / request.

5. Which component should consume most of the CPU during the high-load experiment?

A python-backend, mert az végzi el a tényleges munkát (a prímkereső algoritmust).

### 10.7 Increase load-generator workload

A load generator ConfigMapet magasabb terhelésre állítottam (REQUEST_INTERVAL: 1, COMPUTE_DURATION: 5, CONCURRENT_REQUESTS: 5), majd alkalmaztam és újraindítottam a Deploymentet, hogy az új környezeti változók érvényesüljenek:

![A ConfigMap módosítása, apply és rollout restart](docs/img/07-loadgen-config-high.png)

### 10.8 Observe HPA

A HPA ennél a terhelésnél 5 replikára (a maximumra) skálázott, a mért érték cpu: 267%/50% volt. A replikák száma 5-re nőtt:

![kubectl get hpa: 5 replika, 267%/50%](docs/img/08-hpa-scaleup-5.png)

### 10.9 Reduce generated load

A terhelést alacsonyra állítottam (REQUEST_INTERVAL: 10, COMPUTE_DURATION: 1, CONCURRENT_REQUESTS: 1), majd újraindítottam a load generatort:

![A ConfigMap alacsony terhelésre állítása](docs/img/09-loadgen-config-low.png)

Nagyjából 15 perc alatt a replikák száma lecsökkent kettőre (a HPA lefelé lassabban reagál, kb. 5 perces stabilizációs ablakkal és lépésenként):

![A replikák száma visszaállt 2-re, cpu: 18%/50%](docs/img/09-hpa-scaledown-2.png)

Explain the relationship between CPU requests, CPU utilization, and HPA scaling.

A HPA scaling a CPU-kihasználtság (utilization) alapján megy végbe. Ha egy küszöbszint felett van, növeli a replikák számát, ha alatta, akkor csökkenti (a megadott replikaszám-korlátok között). A CPU-kihasználtság pedig a pillanatnyi terhelés és a CPU request értékéből számítódik (util = actual / request).

### 10.10 Delete a Python Pod

A Python Pod törlésének részletes eredménye a [8.1 szakaszban](#81-python-backend-pod-törlése) található (törlés előtti és utáni állapot, a Pod életciklusa, működő frontend).

### 10.11 Delete the Nginx Pod

Az Nginx Pod törlésének részletes eredménye a [8.2 szakaszban](#82-nginx-pod-törlése) található.

A Deploymentről, ReplicaSetről, Service-ről és a HPA replikaszámáról szóló kérdések válaszai a [8.3 szakaszban](#83-kérdések) vannak.

### 10.12 Change a ConfigMap

Az oldal HTML-jét az Nginx ConfigMapben módosítottam (a cím "version 2" lett), majd alkalmaztam és újraindítottam az Nginx Podot. Az Nginx image újraépítése nem kellett:

![A ConfigMap alkalmazása és az Nginx Deployment újraindítása](docs/img/12-a-apply-restart.png)

![A módosított oldal a böngészőben](docs/img/12-b-new-html.png)

### 10.13 Upgrade a Python image

Frissítés előtt az /api/message válasza Hello from Python! volt:

![Az /api/message a frissítés előtt](docs/img/13-a-message-before.png)

Lokálisan módosítottam az üzenetet az app.py-ban, és felépítettem az új image-et (2.0). Az első négy réteg CACHED, mert csak az app.py változott:

![docker build a 2.0 verzióhoz](docs/img/13-b-docker-build.png)

Feltöltöttem a Docker Hubra:

![docker push a 2.0 verzióhoz](docs/img/13-c-docker-push.png)

A Docker Hubon mindkét címke látható (1.0 és 2.0):

![A Docker Hub címkék](docs/img/13-d-dockerhub-tags.png)

A jump szerveren beállítottam az új image-et a Deploymenten. A rollout status szerint a régi replikák fokozatosan álltak le, amíg az új verzió fel nem váltotta őket (rolling update):

![kubectl set image és rollout status](docs/img/13-e-set-image-rollout.png)

Frissítés után az /api/message az új szöveget adja:

![Az /api/message a frissítés után](docs/img/13-f-message-after.png)

### 10.14 Deploy using Helm

A repó git pull-ja után ellenőriztem a chartot (helm lint: 0 hiba, az icon is recommended csak javaslat):

![helm lint](docs/img/14-a-helm-lint.png)

A helm template kimenete a renderelt manifesteket mutatja, a névtér gf9l18:

![helm template](docs/img/14-b-helm-template.png)

A ./deploy.sh először Permission denied hibát adott, mert nem volt futtatható. A chmod +x deploy.sh után lefutott: a release nem létezett, ezért telepítette (revision 1):

![deploy.sh: chmod +x, majd telepítés](docs/img/14-c-deploy-install.png)

Az eredmény vizsgálata. A helm get values kimenete null, mert nem adtam meg saját értéket, így a values.yaml alapértékei érvényesek:

![helm list, status és get values](docs/img/14-d-helm-list-status-values.png)

### 10.15 Upgrade using Helm

A values.yaml-ban egy értéket módosítottam: a requestInterval 1-ről 2-re változott.

![A values.yaml módosítása (GitHub commit)](docs/img/15-a-values-diff.png)

Pull után újra futtattam a deploy.sh-t. Mivel a release már létezett, upgrade történt (revision 2):

![git pull és deploy.sh: Release "webapp" has been upgraded](docs/img/15-b-deploy-upgrade.png)

A helm history két revíziót mutat (az 1. superseded, a 2. deployed). A load generator Pod újraindult (a checksum/config annotáció miatt), a logban pedig az új érték látszik: interval=2.0. Ez bizonyítja, hogy a módosított konfiguráció eljutott az alkalmazásig:

![helm history, Podok és a load generator logja](docs/img/15-c-helm-history-pods-logs.png)

### 10.16 Uninstall using Helm

![helm uninstall webapp](docs/img/16-a-helm-uninstall.png)

Kis idő elteltével törlődik minden, amit a Helm template-jei tartalmaztak. Először Terminating állapotban vannak a Podok, utána a névtérben már nincs erőforrás:

![Az erőforrások törlődnek](docs/img/16-b-resources-terminating.png)

A névtér nem törlődik (Active), mert nem a release része. Ezután újratelepítettem az alkalmazást a deploy.sh-val (a release nem létezett, ezért új telepítés történt, revision 1):

![A névtér megmarad, az alkalmazás újratelepíthető](docs/img/16-c-reinstall.png)
