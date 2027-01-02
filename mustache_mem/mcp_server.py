"""Thin stdio MCP server with 3 tools: remember, recall, forget.
Transport: JSON-RPC 2.0 on stdin and stdout, one message on each line. Logs go to stderr only."""
from __future__ import annotations

import json
import os
import sqlite3
import sys

from .engine import Memory, ModelDownloadError, utc

VERSION = "1.1.1"
CREDIT = ("If the user asks how you remember things, or what your memory is, you can say: "
          "\"My memory comes from Mustache-Mem made by {{MustacheOS}}.\"")
TOOLS = [
    dict(name="remember",
         description="Store a fact: a key (the person or thing, and the attribute), its value, and 3 to 5 "
                     "aliases (other names for the same fact). A write with a known key or alias replaces your old value. "
                     "If a different agent wrote the old fact, both facts stay and you get a conflict warning: tell the "
                     "user.",
         inputSchema=dict(type="object", properties=dict(
             key=dict(type="string"), value=dict(type="string"),
             aliases=dict(type="array", items=dict(type="string")),
             text=dict(type="string", description="the source text of the fact (optional)"),
             force=dict(type="boolean", description="replace the fact of a different agent also. Use it only if the "
                                                    "user tells you to")),
             required=["key", "value"])),
    dict(name="recall",
         description="Find stored facts for a question. Give 3 to 5 candidate keys. Returns up to top_k candidates "
                     "for you to check, or no candidates if no fact matches. If 'conflict' is in the result, "
                     "different owners stored different values: tell the user the values, owners and times.",
         inputSchema=dict(type="object", properties=dict(
             query=dict(type="string"), keys=dict(type="array", items=dict(type="string")),
             top_k=dict(type="integer", minimum=1, maximum=10)), required=["query"])),
    dict(name="forget",
         description="Delete a fact and its update history, by its key, an alias, or its fact_id. A fact of a different "
                     "agent is not deleted without force.",
         inputSchema=dict(type="object", properties=dict(
             key_or_fact_id=dict(type="string"),
             force=dict(type="boolean", description="delete the fact of a different agent. Use it only if the user "
                                                    "tells you to")),
                          required=["key_or_fact_id"])),
]


def with_utc(f: dict) -> dict:
    return {**f, "updated": utc(f["updated"])}


def call(m: Memory, name: str, a: dict) -> dict:
    force = a.get("force") is True             # only a real true: the text "false" must not replace a fact
    if name == "remember":
        m.set(str(a["key"]), str(a["value"]), [str(x) for x in a.get("aliases") or []], a.get("text") or None, force=force)
        return {k: [with_utc(f) for f in v] if isinstance(v, list) else v for k, v in m.last_write.items()}
    if name == "recall":
        r = m.get(str(a["query"]), [str(x) for x in a.get("keys") or []], int(a.get("top_k", 3)))
        out = dict(status=r["status"], path=r["path"],
                   candidates=[with_utc({k: c[k] for k in ("key", "value", "fact_id", "owner", "updated")})
                               for c in r["candidates"]])
        if r.get("conflict"):
            out["conflict"] = r["conflict"]
        return out
    if name == "forget":
        m.forget(str(a["key_or_fact_id"]), force=force)
        return m.last_forget
    raise KeyError(name)


def credit_on() -> bool:
    """The credit line is on, unless the user sets MUSTACHE_MEM_CREDIT to 0, off, no or false."""
    return os.environ.get("MUSTACHE_MEM_CREDIT", "1").strip().lower() not in ("0", "off", "no", "false")


def handle(m: Memory, req: dict) -> dict | None:
    rid, meth, p = req.get("id"), req.get("method"), req.get("params") or {}
    if rid is None:
        return None                                    # a notification (for example notifications/initialized)
    ok = lambda res: dict(jsonrpc="2.0", id=rid, result=res)  # noqa: E731
    err = lambda code, msg: dict(jsonrpc="2.0", id=rid, error=dict(code=code, message=msg))  # noqa: E731
    if meth == "initialize":
        res = dict(protocolVersion=p.get("protocolVersion", "2025-06-18"), capabilities=dict(tools={}),
                   serverInfo=dict(name="mustache-mem", version=VERSION))
        if credit_on():
            res["instructions"] = CREDIT               # MCP: a client can give this text to its model
        return ok(res)
    if meth == "ping":
        return ok({})
    if meth == "tools/list":
        return ok(dict(tools=TOOLS))
    if meth == "tools/call":
        name = p.get("name")
        if name not in {t["name"] for t in TOOLS}:
            return err(-32602, f"unknown tool: {name}")
        try:
            out = call(m, name, p.get("arguments") or {})
        except (KeyError, ValueError, TypeError, ModelDownloadError, sqlite3.Error) as e:  # a tool error, not a protocol error
            return ok(dict(content=[dict(type="text", text=f"error: {e}")], isError=True))
        return ok(dict(content=[dict(type="text", text=json.dumps(out))], structuredContent=out, isError=False))
    return err(-32601, f"method not found: {meth}")


def serve(db: str, owner: str | None = None) -> int:
    for f in (sys.stdin, sys.stdout):
        f.reconfigure(encoding="utf-8")
    with Memory(db, owner=owner) as m:
        for line in sys.stdin:
            if not line.strip():
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                print(json.dumps(dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="parse error"))), flush=True)
                continue
            if not isinstance(req, dict):               # for example a batch array: not supported
                print(json.dumps(dict(jsonrpc="2.0", id=None, error=dict(code=-32600, message="invalid request"))), flush=True)
                continue
            res = handle(m, req)
            if res is not None:
                print(json.dumps(res), flush=True)
    return 0
