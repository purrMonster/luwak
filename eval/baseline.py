"""Score Vault Cortex on the same questions as luwak.  python eval/baseline.py URL TOKEN eval/public.yaml

Vault Cortex is the off-the-shelf comparison. Its vault must hold the same files as luwak's sources, one folder per
source (eval/README.md). Each question is asked as written, and again without its small words, because by words alone
Vault Cortex wants every word of a query to appear in the note.
"""
from __future__ import annotations

import json
import re
import sys

import httpx
import yaml

SMALL = set("a an and any are at be before but by can could did do does each for from get has have how i if in into is it its "
            "let long many me much my need needs of on or our should so than that the their them then there these they this to too "
            "until up us was we were what what's when where which who why will with would yet you your don't doesn't".split())


def client(url: str, token: str):
    http = httpx.Client(timeout=120, headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"})

    def rpc(method: str, params: dict, note: bool = False):
        body = {"jsonrpc": "2.0", "method": method, "params": params} | ({} if note else {"id": 1})
        r = http.post(url, json=body)
        r.raise_for_status()
        if session := r.headers.get("mcp-session-id"):
            http.headers["mcp-session-id"] = session
        if note:
            return None
        text = r.text if r.text.startswith("{") else next(x[5:] for x in r.text.splitlines() if x.startswith("data:"))
        got = json.loads(text)
        if "error" in got or got["result"].get("isError"):
            raise SystemExit(f"Vault Cortex refused: {text[:300]}")
        return got["result"]

    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "luwak-eval", "version": "1"}})
    rpc("notifications/initialized", {}, note=True)
    return rpc


def paths(rpc, query: str) -> list[str]:
    result = rpc("tools/call", {"name": "vault_search", "arguments": {"query": query, "limit": 8}})
    data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
    rows = data if isinstance(data, list) else next((v for v in data.values() if isinstance(v, list)), [])
    return list(dict.fromkeys(r["path"] for r in rows))


def main(url: str, token: str, file: str):
    qs = [q for q in yaml.safe_load(open(file, encoding="utf-8"))["questions"] if q.get("files")]
    rpc = client(url, token)
    for name, change in (("as written", lambda q: re.sub(r"[?*^():\"]", " ", q)),
                         ("key words", lambda q: " ".join(w for w in re.findall(r"[\w'.-]+", q) if w.lower() not in SMALL))):
        first = five = 0
        missed = []
        for q in qs:
            got = paths(rpc, change(q["q"]))
            first += bool(got[:1]) and got[0] in q["files"]
            hit = any(p in q["files"] for p in got[:5])
            five += hit
            if not hit:
                missed.append(q["id"])
        print(f"{name:10} right file first {first}/{len(qs)} · in top 5 {five}/{len(qs)} · missed {missed}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
