import logging
import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Flask, jsonify, request

APP_MODE = os.environ.get("APP_MODE", "server")
APP_VERSION = os.environ.get("APP_VERSION", "1.0")

MAX_COMPUTE_SECONDS = 15
DEFAULT_COMPUTE_SECONDS = 5

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("app")

app = Flask(__name__)



def get_hostname():
    return socket.gethostname()


def is_prime(n):
    if n < 2:
        return False
    i = 2
    while i * i <= n:
        if n % i == 0:
            return False
        i += 1
    return True


def burn_cpu(seconds):
    """Prímeket keres, amíg le nem telik az idő. Visszaadja: (talált prímek, eltelt idő)."""
    start = time.time()
    count = 0
    n = 2
    while time.time() - start < seconds:
        if is_prime(n):
            count += 1
        n += 1
    return count, time.time() - start



@app.route("/api/message")
def message():
    return jsonify(message="Hello from Python version 2!",
                   application="Kubernetes homework")


@app.route("/api/info")
def info():
    return jsonify(hostname=get_hostname(), version=APP_VERSION)


@app.route("/api/compute")
def compute():
    try:
        seconds = float(request.args.get("seconds", DEFAULT_COMPUTE_SECONDS))
    except ValueError:
        return jsonify(error="seconds must be a number"), 400

    seconds = max(0.0, min(seconds, MAX_COMPUTE_SECONDS))
    result, elapsed = burn_cpu(seconds)
    return jsonify(hostname=get_hostname(),
                   execution_time=round(elapsed, 2),
                   calculation="prime numbers",
                   result=result)


@app.route("/health")
def health():
    return jsonify(status="healthy"), 200


def run_server():
    log.info("Starting server mode")
    app.run(host="0.0.0.0", port=5000)



def run_load_generator():
    backend_url = os.environ["BACKEND_URL"].rstrip("/")
    interval = float(os.environ.get("REQUEST_INTERVAL", "1"))
    duration = float(os.environ.get("COMPUTE_DURATION", "5"))
    concurrency = int(os.environ.get("CONCURRENT_REQUESTS", "3"))

    log.info("Load generator: url=%s interval=%s duration=%s concurrency=%s",
             backend_url, interval, duration, concurrency)

    def one_request(idx):
        try:
            r = requests.get(f"{backend_url}/api/compute",
                             params={"seconds": duration},
                             timeout=duration + 10)
            r.raise_for_status()
            data = r.json()
            log.info("request %d ok: host=%s time=%ss",
                     idx, data["hostname"], data["execution_time"])
        except requests.RequestException as e:
            log.error("request %d failed: %s", idx, e)

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        while True:
            futures = [pool.submit(one_request, i) for i in range(concurrency)]
            for f in futures:
                f.result()          # megvárjuk a batch végét
            time.sleep(interval)



if __name__ == "__main__":
    if APP_MODE == "server":
        run_server()
    elif APP_MODE == "load-generator":
        run_load_generator()
    else:
        raise SystemExit(f"Unknown APP_MODE: {APP_MODE}")