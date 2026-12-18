"""Loopback-only F01–04 pilot. No database, vendor connection, callback or billable activity."""

import argparse
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from email.parser import BytesParser
from email.policy import default
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import compare_digest
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

MODES = ("normal", "lost", "absent", "failed", "running")


@dataclass(repr=False)
class Pilot:
    key: str
    scenario: str
    draft: int
    final: int
    url: str = ""
    jobs: dict = field(default_factory=dict)
    quotes: list = field(default_factory=list)
    posts: int = 0
    reads: int = 0
    lock: Lock = field(default_factory=Lock)


def parts(content_type, body):
    message = BytesParser(policy=default).parsebytes(b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + body)
    fields, files = {}, {}
    for part in message.iter_parts():
        key = part.get_param("name", header="content-disposition")
        value = part.get_payload(decode=True)
        if part.get_filename():
            if key != part.get_filename():
                raise ValueError
            files[key] = value
        else:
            fields[key] = value.decode()
    return fields, files


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # Never log URLs, auth headers, spec text or per-job capability tokens.
        pass

    def reply(self, value, code=200):
        video = isinstance(value, bytes)
        data = value if video else json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Type", "video/mp4" if video else "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_job(self):
        site = self.server.site
        if not compare_digest(self.headers.get("Authorization", ""), "Bearer " + site.key):
            return self.reply({}, 401)
        target = urlsplit(self.path)
        path = target.path
        if self.command == "GET":
            with site.lock:
                site.reads += 1
                job = site.jobs.get(path.split("/")[2]) if path.startswith("/jobs/") else None
                if job:
                    receipt = job["receipt"]
                    if path == f"/jobs/{job['spec']['id']}":
                        return self.reply(receipt)
                    if (
                        path == f"/jobs/{job['spec']['id']}/file"
                        and receipt["status"] == "succeeded"
                        and parse_qs(target.query).get("external_id") == [receipt["external_id"]]
                    ):
                        return self.reply(job["data"])
                return self.reply({}, 404)

        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 64 * 1024 * 1024:
            return self.reply({}, 413)
        body = self.rfile.read(size)
        if path == "/quotes":
            item = json.loads(body)
            site.quotes.append(item)
            return self.reply({"quote": site.draft if item["stage"] == "draft" else site.final, "unit": item["unit"]})
        if path != "/jobs":
            return self.reply({}, 404)

        fields, files = parts(self.headers["Content-Type"], body)
        spec = json.loads(fields.pop("spec"))
        uid = str(UUID(spec["id"]))
        if self.headers["Idempotency-Key"] != uid:
            return self.reply({}, 400)
        # A fresh callback token does not change the production input.
        fingerprint = (spec, {k: sha256(data).hexdigest() for k, data in files.items()})
        with site.lock:
            site.posts += 1
            if prev := site.jobs.get(uid):
                if prev["fingerprint"] != fingerprint:
                    return self.reply({}, 409)
                return self.reply(prev["receipt"])
            if site.scenario == "absent":
                self.close_connection = True
                return None
            price = site.draft if spec["stage"] == "draft" else site.final
            receipt = {"external_id": "mock-" + uid, "seq": 1}
            data = b""
            if site.scenario == "failed" or price is None or price != spec["quote"]:
                receipt.update(status="failed", actual=0)
            else:
                from app.generator import render

                with TemporaryDirectory() as directory:
                    dest = Path(directory) / "take.mp4"
                    render(spec, files, dest)
                    data = dest.read_bytes()
                if site.scenario == "running":
                    receipt.update(status="running")
                else:
                    receipt.update(status="succeeded", actual=price, sha256=sha256(data).hexdigest())
            site.jobs[uid] = {
                "fingerprint": fingerprint,
                "spec": spec,
                "callback": fields,
                "receipt": receipt,
                "data": data,
            }
            if site.scenario == "lost":
                # Accept exactly once, then drop the connection before the first HTTP status byte.
                self.close_connection = True
                return None
            return self.reply(receipt, 201)

    def do_POST(self):
        try:
            self.handle_job()
        except (KeyError, TypeError, ValueError, RuntimeError, AttributeError):
            self.reply({}, 400)

    do_GET = do_POST


@contextmanager
def server(key, port=0, scenario="normal", draft=500, final=1500):
    if not key or scenario not in MODES:
        raise ValueError("Provide a disposable test key and a known mode")
    site = Pilot(key, scenario, draft, final)
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as http:
        http.site = site
        site.url = f"http://127.0.0.1:{http.server_port}"
        worker = Thread(target=http.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield site
        finally:
            http.shutdown()
            worker.join(timeout=5)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8413)
    parser.add_argument("--scenario", choices=MODES, default="normal")
    parser.add_argument("--key-env", default="STUDIO_GENERATOR_KEY")
    args = parser.parse_args()
    credential = os.getenv(args.key_env)
    if not credential:
        parser.error("Set a disposable key in the specified environment variable")
    with server(
        credential,
        args.port,
        args.scenario,
        int(os.getenv("STUDIO_GENERATOR_DRAFT_COST", "500")),
        int(os.getenv("STUDIO_GENERATOR_FINAL_COST", "1500")),
    ) as pilot:
        print(f"Pilot executor {pilot.url} ({pilot.scenario})", flush=True)
        try:
            Event().wait()
        except KeyboardInterrupt:
            pass
