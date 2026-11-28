"""Local web UI + JSON API for the prototype. Standard library only.

    python server.py            # http://127.0.0.1:8765
    python server.py --port 9000

Binds to 127.0.0.1 by default: this is a demo of a system whose first rule
is that student and doctor data never leave the building.
"""
from __future__ import annotations

import argparse
import copy
import json
import mimetypes
import threading
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from assist import numbers
from assist.answer import answer, naive_answer
from assist.evaluate import report as eval_report
from assist.index import Index, chunk_doc, load_docs
from capacity import model as cap
from hirrx import match

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"


class State:
    """In-memory demo state. Retire/erase are reversible via reset()."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.docs = load_docs()
        self.index = Index(self.docs)
        self.resumes, self.jobs = match.load()
        self.store = match.CandidateStore.load(self.resumes, self.jobs)
        self._eval: dict | None = None
        self._fair: dict | None = None

    def set_status(self, ids: list[str], status: str) -> list[str]:
        changed = []
        for i, d in enumerate(self.docs):
            if d.id in ids and d.status != status:
                self.docs[i] = replace(d, status=status)
                changed.append(d.id)
        if changed:
            self.index = Index(self.docs)
            self._eval = None
        return changed

    def eval(self) -> dict:
        if self._eval is None:
            self._eval = eval_report(self.index)
        return self._eval

    def fairness(self) -> dict:
        if self._fair is None:
            self._fair = {
                "group": match.fairness(self.resumes, self.jobs, attribute="group"),
                "top_college": match.fairness(self.resumes, self.jobs, attribute="top_college"),
                "gap": match.gap_invariance(self.resumes, self.jobs) if any(
                    r["id"] == "R07" for r in self.resumes) else None,
            }
        return self._fair


S = State()


def _doc_row(d) -> dict:
    return {"id": d.id, "title": d.title, "kind": d.kind, "official": d.official, "status": d.status,
            "session": d.session, "college": d.college, "state": d.state, "issued": d.issued,
            "supersedes": d.supersedes, "superseded_by": d.superseded_by,
            "lines": list(d.lines), "chunks": len(chunk_doc(d))}


def _capacity(over: dict) -> dict:
    allowed = {f for f in cap.Inputs.__dataclass_fields__}
    clean = {}
    for k, v in over.items():
        if k in allowed:
            default = getattr(cap.Inputs(), k)
            clean[k] = type(default)(v)
    return cap.run(replace(cap.Inputs(), **clean))


class Handler(BaseHTTPRequestHandler):
    server_version = "CounsellorAssistDemo/1.0"

    def log_message(self, fmt: str, *args) -> None:  # quieter console
        if "/api/" in (args[0] if args else ""):
            super().log_message(fmt, *args)

    # ----------------------------------------------------------- helpers
    def _json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 64_000:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def _static(self, path: str) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (WEB / rel).resolve()
        if WEB not in target.parents and target != WEB / "index.html" or not target.is_file():
            # SPA: unknown non-asset paths get the app, which renders its own 404
            if "." not in rel.rsplit("/", 1)[-1]:
                target = WEB / "index.html"
            else:
                return self._json({"error": "not found", "path": path}, 404)
        data = target.read_bytes()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8" if ctype.startswith("text") or
                         ctype.endswith("javascript") else ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    # ----------------------------------------------------------- routes
    def do_GET(self) -> None:  # noqa: N802
        u = urlparse(self.path)
        p, qs = u.path, parse_qs(u.query)
        try:
            if p == "/api/health":
                return self._json({"ok": True, "docs": len(S.docs), "chunks": len(S.index.chunks),
                                   "resumes": len(S.resumes), "network": "local only"})
            if p == "/api/docs":
                return self._json({"docs": [_doc_row(d) for d in S.docs],
                                   "latest_session": S.index.latest_session})
            if p == "/api/eval":
                return self._json(S.eval())
            if p == "/api/jobs":
                return self._json({"jobs": S.jobs})
            if p == "/api/match":
                job = next((j for j in S.jobs if j["id"] == qs.get("job", ["J1"])[0]), None)
                if not job:
                    return self._json({"error": "unknown job"}, 404)
                names = {r["id"]: r for r in S.resumes}
                rows = []
                for s in match.rank(S.resumes, job):
                    d = s.as_dict()
                    r = names[s.resume_id]
                    d.update(name=r["name"], pg=r["pg_specialty"],
                             has_break=bool(r["career_breaks"]))
                    rows.append(d)
                return self._json({"job": job, "rows": rows})
            if p == "/api/fairness":
                return self._json(S.fairness())
            if p == "/api/holdings":
                rid = qs.get("id", [""])[0]
                return self._json(S.store.holdings(rid))
            if p == "/api/capacity":
                return self._json(cap.run())
            if p.startswith("/api/"):
                return self._json({"error": "no such endpoint", "path": p}, 404)
            return self._static(p)
        except Exception as e:  # graceful: the UI shows this and offers retry
            return self._json({"error": type(e).__name__, "detail": str(e)}, 500)

    def do_POST(self) -> None:  # noqa: N802
        p = urlparse(self.path).path
        try:
            body = self._body()
            if p == "/api/ask":
                q = str(body.get("q", "")).strip()
                if not 3 <= len(q) <= 300:
                    return self._json({"error": "validation", "detail": "Ask in 3 to 300 characters."}, 422)
                with S.lock:
                    ours = answer(q, S.index).as_dict()
                    pilot = naive_answer(q, S.index)
                    chunks = {c.id: c.text for c in S.index.chunks}
                g = numbers.guard(pilot.sentences, chunks)
                ours["pilot"] = {"answer": pilot.text, "guard_passed": g.passed,
                                 "violations": [{"number": v.number, "cited": v.cited} for v in g.violations]}
                ours["chunk_text"] = {c: chunks[c] for s in ours["sentences"] for c in s["cites"]}
                return self._json(ours)
            if p == "/api/docs/status":
                ids = [str(i) for i in body.get("ids", [])][:100]
                status = body.get("status")
                if status not in ("active", "superseded"):
                    return self._json({"error": "validation", "detail": "status must be active or superseded"}, 422)
                with S.lock:
                    changed = S.set_status(ids, status)
                return self._json({"changed": changed, "status": status})
            if p == "/api/erase":
                rid = str(body.get("id", ""))
                with S.lock:
                    if rid not in S.store.resumes:
                        return self._json({"error": "not found", "detail": f"{rid} is not held"}, 404)
                    receipt = S.store.erase(rid, str(body.get("ref") or "DPDP-DEMO"))
                    S.resumes = [r for r in S.resumes if r["id"] != rid]
                    S._fair = None
                return self._json(receipt)
            if p == "/api/capacity":
                return self._json(_capacity(body.get("overrides", {})))
            if p == "/api/reset":
                with S.lock:
                    S.reset()
                return self._json({"ok": True})
            return self._json({"error": "no such endpoint", "path": p}, 404)
        except (ValueError, TypeError, json.JSONDecodeError) as e:
            return self._json({"error": "bad request", "detail": str(e)}, 400)
        except Exception as e:
            return self._json({"error": type(e).__name__, "detail": str(e)}, 500)


def serve(port: int = 8765, host: str = "127.0.0.1") -> None:
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"Counsellor Assist demo on http://{host}:{port}  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    serve(a.port, a.host)
