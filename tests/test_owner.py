"""Tests for the owner rule: two agents, one memory file (run: python tests/test_owner.py)."""
import json, os, sqlite3, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mustache_mem.engine import Memory

ENV = {k: v for k, v in os.environ.items() if k != "MUSTACHE_MEM_OWNER"}
ENV.update(PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
os.environ.pop("MUSTACHE_MEM_OWNER", None)


def tmpdb():
    return os.path.join(tempfile.mkdtemp(), "mem.db")


def live(m):
    return m.db.execute("SELECT owner, value FROM facts WHERE dead=0 ORDER BY id").fetchall()


def two(force=False):
    """Neon and Claude write a different value for the same key."""
    m = Memory(":memory:")
    a = m.set("Falcon test loss", "2.761", ["Falcon eval loss"], owner="neon")
    b = m.set("Falcon test loss", "2.849", ["Falcon final loss"], owner="claude", force=force)
    return m, a, b


# --- write ---
def test_other_owner_keeps_both_and_warns():
    m, a, b = two()
    w = m.last_write
    assert live(m) == [("neon", "2.761"), ("claude", "2.849")]
    assert w["fact_id"] == b and w["replaced"] is None and w["how"] is None
    assert [(c["fact_id"], c["owner"], c["value"]) for c in w["conflicts"]] == [(a, "neon", "2.761")]
    assert w["warning"].startswith(f"conflict with fact #{a}, owner neon")


def test_prefix_in_the_key_and_a_common_alias():
    # the fault in 1.1.0: the key "opus. ..." replaced the fact "neon. ..." because one alias was the same
    m = Memory(":memory:")
    m.set("neon. Falcon test loss", "2.761", ["Falcon eval loss"], owner="neon")
    m.set("opus. Falcon test loss", "2.849", ["Falcon eval loss"], owner="opus")
    assert len(live(m)) == 2 and m.last_write["conflicts"][0]["owner"] == "neon"
    r = m.get("x", ["neon. Falcon test loss"])
    assert {c["owner"] for c in r["candidates"]} == {"neon", "opus"}


def test_each_owner_updates_its_own_fact():
    m, a, b = two()
    c = m.set("Falcon eval loss", "2.700", owner="neon")
    assert m.last_write["replaced"] == a and m.last_write["conflicts"][0]["fact_id"] == b
    assert live(m) == [("claude", "2.849"), ("neon", "2.700")] and m.chain(c) == [c, a]


def test_force_replaces_and_keeps_the_history():
    m, a, b = two(force=True)
    assert live(m) == [("claude", "2.849")]
    assert m.last_write["replaced"] == a and m.last_write["forced"][0]["owner"] == "neon"
    assert m.chain(b) == [b, a]
    assert [c["value"] for c in m.get("x", ["Falcon eval loss"])["candidates"]] == ["2.849"]
    # force with an own fact and a fact of a different owner: the two are replaced, and forget removes all the history
    m, a, b = two()
    c = m.set("Falcon test loss", "2.5", owner="claude", force=True)
    assert live(m) == [("claude", "2.5")] and sorted(m.chain(c)) == [a, b, c]
    assert m.forget(str(c), owner="claude")
    assert m.db.execute("SELECT (SELECT count(*) FROM facts) + (SELECT count(*) FROM aliases) + (SELECT count(*) FROM fts)"
                        ).fetchone()[0] == 0


def test_same_value_is_not_a_conflict():
    m = Memory(":memory:")
    m.set("Falcon test loss", "2.761", owner="neon")
    m.set("Falcon test loss", "2.761", owner="claude")
    assert "warning" not in m.last_write and m.last_write["agrees"][0]["owner"] == "neon"
    r = m.get("Falcon test loss")
    assert len(r["candidates"]) == 2 and "conflict" not in r


def test_short_key_and_text_update_follow_the_rule():
    m = Memory(":memory:")
    m.set("birthday", "May 1", ["birth date"], owner="neon")
    m.set("birthday", "May 2", owner="claude")
    assert len(live(m)) == 2 and m.last_write["conflicts"]
    r = m.get("x", ["birth date"])
    assert {c["value"] for c in r["candidates"]} == {"May 1", "May 2"} and len(r["conflict"]) == 2
    m = Memory(":memory:", tau=0.3)
    m.set("Rowan access code", "1250", ["Rowan door code"], text="The access code for Rowan is 1250.", owner="neon")
    m.set("IWGP Heavyweight Championship Update", "4583", ["Paul Heyman"], owner="claude",
          text="Paul Heyman The Freak Update: the access code for Rowan was changed to 4583.")
    assert len(live(m)) == 2 and m.last_write["conflicts"]
    assert {c["value"] for c in m.get("x", ["Rowan door code"])["candidates"]} == {"1250", "4583"}


def test_short_key_for_different_attributes_is_not_a_conflict():
    m = Memory(":memory:")
    m.set("Rowan", "1111", ["Rowan access code"], owner="neon")
    m.set("Rowan", "2222", ["Rowan alarm code"], owner="claude")
    assert "conflicts" not in m.last_write
    r = m.get("x", ["Rowan access code"])
    assert [c["value"] for c in r["candidates"]] == ["1111"] and "conflict" not in r


# --- read ---
FACTS = [("Davina parking spot", "B12"), ("Orion deploy region", "eu-west-1"), ("Maple street gym hours", "6 to 22"),
         ("Hollis vault PIN", "0076"), ("Anna shoe size", "39"), ("office wifi name", "blue-net")]
QUESTION = "what loss did the Falcon model get on the test?"


def test_gate_3_does_not_stop_a_conflict():
    m, a, b = two()
    for k, v in FACTS:
        m.set(k, v, owner="neon")
    r = m.get(QUESTION)
    assert r["status"] == "hit" and r["path"] == "fallback", r
    assert {(c["owner"], c["value"]) for c in r["candidates"][:2]} == {("neon", "2.761"), ("claude", "2.849")}
    assert sorted(r["conflict"]) == [a, b] and all(c["updated"] > 0 for c in r["candidates"])
    assert len(m.get(QUESTION, top_k=1)["candidates"]) == 2       # the two values, also with top_k=1


def test_gate_3_still_stops_a_doubt_with_other_facts():
    # two near facts of ONE owner: a doubt in 1.1.0, and still a doubt when a different owner has a copy of one of them
    def store(copy):
        m = Memory(":memory:")
        m.set("Rowan access code", "1250", owner="neon")
        m.set("Rowan alarm code", "9911", owner="neon")
        if copy:
            m.set("Rowan access code", "7777", owner="claude")
        return m.get("Which code does Rowan use?")
    assert store(False)["path"] == store(True)["path"] == "gate3"


def test_no_hit_for_an_unknown_fact():
    m, _, _ = two()
    for o in ("neon", "claude"):
        for k, v in FACTS:
            m.set(k, v + o, owner=o)
    for q in ("what is the capital of France?", "when does the train to Boston leave?", "how tall is the dog?"):
        assert m.get(q)["status"] == "abstain", q


# --- forget ---
def test_forget():
    m, a, b = two()
    assert not m.forget("Falcon eval loss", owner="claude")       # only neon has this alias
    assert "owner neon" in m.last_forget["warning"] and len(live(m)) == 2
    assert not m.forget(str(a), owner="claude")
    assert m.forget("Falcon test loss", owner="claude")           # your own fact goes, the other fact stays
    assert live(m) == [("neon", "2.761")] and m.last_forget["kept"] == [dict(fact_id=a, owner="neon")]
    assert m.forget("Falcon test loss", owner="claude", force=True) and live(m) == []
    m, a, b = two()
    assert not m.forget("Falcon test loss", owner="user", force=True) and len(live(m)) == 2     # two facts: no guess
    assert not m.forget("999") and "warning" not in m.last_forget


# --- default owner ---
def cli(p, *args, **env):
    return subprocess.run([sys.executable, "-m", "mustache_mem", "--db", p, *args], capture_output=True, text=True,
                          env={**ENV, **env}, encoding="utf-8")


def test_cli_owner():
    p = tmpdb()
    cli(p, "set", "Falcon test loss", "1.0")
    r = cli(p, "set", "Falcon test loss", "2.0", MUSTACHE_MEM_OWNER="Neon ")
    assert r.returncode == 0 and "owner user" in json.loads(r.stdout)["warning"]
    cli(p, "--owner", "claude", "set", "Falcon test loss", "3.0", MUSTACHE_MEM_OWNER="neon")      # the flag wins
    with Memory(p) as m:
        assert live(m) == [("user", "1.0"), ("neon", "2.0"), ("claude", "3.0")]
    out = cli(p, "get", "Falcon test loss").stdout
    assert out.count("[owner ") == 3 and "[owner neon, 20" in out
    r = cli(p, "forget", "3")
    assert r.returncode == 4 and r.stdout.strip() == "refused" and "owner claude" in r.stderr
    assert cli(p, "forget", "3", "--force").returncode == 0
    r = cli(p, "set", "Falcon test loss", "4.0", "--force")
    assert json.loads(r.stdout)["forced"][0]["owner"] == "neon"
    assert cli(p, "get", "Falcon test loss").stdout.strip() == "Falcon test loss: 4.0"


def mcp(p, owner, *calls):
    msgs = [dict(jsonrpc="2.0", id=i, method="tools/call", params=dict(name=n, arguments=a)) for i, (n, a) in enumerate(calls)]
    r = subprocess.run([sys.executable, "-m", "mustache_mem", "--db", p, "mcp"], input="\n".join(map(json.dumps, msgs)) + "\n",
                       capture_output=True, text=True, env={**ENV, **({"MUSTACHE_MEM_OWNER": owner} if owner else {})},
                       encoding="utf-8", timeout=300)
    return [json.loads(x)["result"]["structuredContent"] for x in r.stdout.splitlines()]


def test_mcp_two_servers():
    p = tmpdb()
    mcp(p, "neon", ("remember", dict(key="Falcon test loss", value="2.761")))
    w, w2, r, f = mcp(p, "claude", ("remember", dict(key="Falcon test loss", value="2.849")),
                      ("remember", dict(key="Falcon test loss", value="2.850", force="false")),
                      ("recall", dict(query="x", keys=["Falcon test loss"])),
                      ("forget", dict(key_or_fact_id="1")))
    assert w["warning"].startswith("conflict with fact #1, owner neon") and w["conflicts"][0]["updated"].endswith("Z")
    assert w2["replaced"] == w["fact_id"] and "forced" not in w2
    assert {(c["owner"], c["value"]) for c in r["candidates"]} == {("neon", "2.761"), ("claude", "2.850")}
    assert len(r["conflict"]) == 2 and all(c["updated"].endswith("Z") for c in r["candidates"])
    assert f["forgotten"] is False and "owner neon" in f["warning"]
    w = mcp(p, None, ("remember", dict(key="Hollis vault PIN", value="0076")))[0]
    with Memory(p) as m:
        assert m._fact(w["fact_id"])["owner"] == "user"


# --- a file of version 1.1.0 ---
def test_old_file_gets_owners_one_time():
    p = tmpdb()
    db = sqlite3.connect(p)
    db.executescript("""
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE facts(id INTEGER PRIMARY KEY, key TEXT, value TEXT, text TEXT, updated REAL, vec BLOB,
                           dead INTEGER DEFAULT 0, replaced_by INTEGER);
        CREATE TABLE aliases(alias TEXT PRIMARY KEY, fact_id INTEGER);
        CREATE VIRTUAL TABLE fts USING fts5(body);
        INSERT INTO meta VALUES ('embed_model', 'mustache-embed-1'), ('schema', '2');
        INSERT INTO facts VALUES (1, 'Falcon test loss', '1.0', '', 5.0, zeroblob(1024), 0, NULL);
        INSERT INTO aliases VALUES ('falcon loss test', 1);
        INSERT INTO fts(rowid, body) VALUES (1, 'Falcon test loss 1.0');
    """)
    db.close()
    for _ in range(2):
        with Memory(p) as m:
            c = m.get("Falcon test loss")["candidates"]
            assert [(x["owner"], x["value"], x["updated"]) for x in c] == [("user", "1.0", 5.0)]
            assert m.db.execute("SELECT v FROM meta WHERE k='schema'").fetchone()[0] == "3"
    with Memory(p) as m:
        m.set("Falcon test loss", "2.0")
        assert m.last_write["replaced"] == 1 and m.last_write["how"] == "alias"      # no owner set: as in 1.1.0


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("ok", k)
