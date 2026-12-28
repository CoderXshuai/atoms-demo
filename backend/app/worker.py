"""Outbound-only worker. A Queue message wakes it, PostgreSQL is authoritative."""

import argparse
import logging
import time
from urllib.parse import urlsplit

import httpx

from .config import Settings
from .engine import Flow
from .journal import Stale

log = logging.getLogger("atoms.worker")


class Client:
    def __init__(self, config):
        addr = urlsplit(config.worker_url)
        if addr.scheme != "https" or not addr.netloc or addr.path not in ("", "/") or addr.username:
            raise ValueError("Set WORKER_URL to the exact trusted HTTPS deployment origin.")
        self.http = httpx.Client(
            base_url=config.worker_url.rstrip("/") + "/api/internal/",
            headers={
                "Authorization": "Bearer " + config.worker_secret.get_secret_value().strip(),
                "X-Atoms-Client": "workbench",
            },
            timeout=275,
            follow_redirects=False,
        )

    def rpc(self, method, data=None):
        response = self.http.post(method, json=data or {})
        if response.status_code == 409:
            raise Stale()
        response.raise_for_status()
        return response.json()

    @staticmethod
    def auth(job):
        return {k: job[k] for k in ("id", "lease")}

    def update(self, job, **details):
        self.rpc("update", {"job": self.auth(job), **details})

    def fetch(self, job, key):
        return self.rpc("fetch", dict(job=self.auth(job), key=key))["payload"]


def notified(config):
    from vercel.queue import ALL_DEPLOYMENTS
    from vercel.queue.sync import QueueClient

    token = None if config.hosted else config.credentials()[0]
    queue = QueueClient(region="iad1", token=token, deployment=ALL_DEPLOYMENTS, timeout=12)
    for item in queue.poll("atoms-ready", "workbench"):
        with item:
            return True
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(format="%(asctime)s %(message)s", level=logging.WARNING)
    config = Settings()
    client = Client(config)
    if args.init:
        print("Migration complete" if client.rpc("init")["ready"] else "Migration failed")
        return
    check = 0
    while True:
        try:
            if args.once or check < time.monotonic() or client.rpc("wake")["wake"]:
                while job := client.rpc("claim"):
                    print("Picked up", job["id"][:8], job["mode"], flush=True)
                    Flow(config, client, job).run()
                    print("Released", job["id"][:8], flush=True)
                check = time.monotonic() + 150
        except Exception as exc:
            log.warning("Worker connection error: %s", type(exc).__name__)
            if args.once:
                raise
            check = min(check, time.monotonic() + 70)
            time.sleep(10)
        if args.once:
            return
        time.sleep(10)


if __name__ == "__main__":
    main()
