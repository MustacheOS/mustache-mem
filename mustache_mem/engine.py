"""mustache-mem engine.

Write: a fact has one canonical key, 3 to 5 aliases and one value, under one fact_id. Generic aliases are
blocked. A write replaces an old fact when (a) its key or one of its aliases already points to the old fact,
or exactly one old fact has the same one-word key ("phone number"; see _same_short_key), or (b) strict update merge:
the full canonical key of exactly one old fact (subject word(s) and attribute word(s)) is in
the words of the new write near its value, the new key does not add words to that old key ("backup access code"
is another attribute), and the dense similarity of the two is >= merge_cos. Different
attributes of the same subject (for example "server IP" and "door PIN") do not merge, because the key words differ.
A replace gives the new value a new fact_id, tombstones the old fact (dead=1, replaced_by=new id), moves all its
aliases to the new fact and deletes its text-index row. A tombstoned fact is never read again.
Owner: each fact has an owner tag (the agent or person that wrote it; MUSTACHE_MEM_OWNER, default "user"). Rules (a)
and (b) replace only a fact of the same owner. If they find a fact of a different owner, both facts stay live, and
last_write has "conflicts" and "warning". force=True replaces the other fact also. Each owner has its own alias rows.
Read: (1) fast path: exact lookup of the normalized candidate keys (O(1), SQLite primary key).
(2) fallback, only on a miss: dense (mustache-embed-1, static embeddings, CPU) and sparse (SQLite FTS5 BM25)
rankings, fused with RRF. 3 gates; if one fails, the read returns nothing:
  gate 1: drop common words from the query before scoring (stop list plus document frequency);
  gate 2: dense cosine of the top-1 fact >= tau;
  gate 3: margin: (c1 - c0) / (c2 - c0) >= margin, where c0 is the cosine floor of unrelated text.
Facts of different owners for the same slot (a common alias or the same key) count as one fact in gates 2 and 3. Thus
they do not stop each other, and the read returns all of them. All other facts still go through gate 3.
On a pass, the read returns the top-k candidates (default 3) for the main model to check."""
from __future__ import annotations

import json
import os
import math
import re
import sqlite3
import time

import numpy as np

SCHEMA = 3          # 3: owner tags (version 1.1.0 and older cannot write to such a file)
DEFAULT_OWNER = "user"
WORD = re.compile(r"[a-z0-9]+")
STOP = set("""a an the of for to in on at by with and or is are was were be been it its this that these those
what which who whom whose how when where why do does did can could would should will may might must shall
number value thing system please tell me my your our their his her them they you we i""".split())
GENERIC = set("""code codes pin pins password passcode key keys id number value server door access secret
lock combination digits digit unlock opens open main data info information""".split())


def words(s: str) -> list[str]:
    return WORD.findall(s.lower())


def norm_key(s: str) -> str:
    """Order-free normal form: 'Briselle access code' == 'access_code_briselle'."""
    return " ".join(sorted(set(w for w in words(s.replace("_", " ")) if w not in STOP)))


def drop_value(s: str, value: str) -> str:
    """The text s without the value in it, as full words only ("on" does not change "notification"). Case is ignored."""
    return " ".join(re.sub(r"(?<![^\W_])" + re.escape(value) + r"(?![^\W_])", " ", s, flags=re.I).split()) if value else s


def norm_owner(s: str | None) -> str:
    """The owner tag in one form: "Neon " == "neon". No tag: MUSTACHE_MEM_OWNER, then "user"."""
    return " ".join((s or "").lower().split()) or " ".join(os.environ.get("MUSTACHE_MEM_OWNER", "").lower().split()) \
        or DEFAULT_OWNER


def utc(t: float) -> str:
    """A time of the store as text: 2027-01-02T12:40:05Z."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def full_key(k: str) -> list[str]:
    """All words of a key. Stop words count: "phone number" is not "phone", "my birthday" is not "her birthday"."""
    return sorted(words(k.replace("_", " ")))


def alias_ok(k: str) -> bool:
    w = k.split()
    return len(w) >= 2 and any(x not in GENERIC and not x.isdigit() for x in w)


BUNDLED_NAME = "mustache-embed-1"
BUNDLED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "mustache-embed-1")
OLD_NAMES = {"minishlab/blink-8M"}    # the bundled model of versions 1.0.x: such a file is changed to the new model


class ModelDownloadError(RuntimeError):
    """The embedding model could not be loaded (a different model is downloaded from Hugging Face on the first run)."""


class Memory:
    def __init__(self, path: str = "mustache_mem.db", embed_model: str = BUNDLED_NAME, tau: float = 0.34,
                 margin: float = 1.5, c0: float = 0.15, rrf_k: int = 60, df_frac: float = 0.2,
                 merge_cos: float = 0.50, merge_window: int = 8, owner: str | None = None):
        self.path = path
        self.owner = norm_owner(owner)
        self.db = sqlite3.connect(path, timeout=10.0)
        if path != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")   # a reader does not stop a writer; a crash does not break the file
            self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, key TEXT, value TEXT, text TEXT, updated REAL, vec BLOB,
                dead INTEGER DEFAULT 0, replaced_by INTEGER, owner TEXT NOT NULL DEFAULT 'user');
            CREATE TABLE IF NOT EXISTS aliases(alias TEXT, owner TEXT NOT NULL, fact_id INTEGER, PRIMARY KEY(alias, owner));
            CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(body);
        """)
        self._add_owner_columns()
        self.embed_model, self._emb = embed_model, None
        # the stored vectors are correct for one embedding model only: keep its name in the file and check it
        r = self.db.execute("SELECT v FROM meta WHERE k='embed_model'").fetchone()
        if r is None:
            self.db.execute("INSERT INTO meta VALUES ('embed_model', ?), ('schema', ?)", (embed_model, str(SCHEMA)))
        elif r[0] != embed_model:
            if embed_model != BUNDLED_NAME or r[0] not in OLD_NAMES:
                raise ValueError(f"this memory file uses the embedding model {r[0]}, not {embed_model}")
            self._new_vectors()
        self.db.commit()
        self.merge_cos, self.merge_window = merge_cos, merge_window
        self.tau, self.margin, self.c0, self.rrf_k, self.df_frac = tau, margin, c0, rrf_k, df_frac
        self.last = {}

    def _cols(self, table: str) -> list[str]:
        return [r[1] for r in self.db.execute(f"PRAGMA table_info({table})")]

    def _add_owner_columns(self) -> None:
        """Change a file of an older version (one time). Its facts get the owner "user". If a step fails, the file stays
        as it was. Two servers can open the file at the same time: the second one waits, then finds nothing to do."""
        if "owner" not in self._cols("aliases"):
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                cols = self._cols("facts")
                if "dead" not in cols:
                    self.db.execute("ALTER TABLE facts ADD COLUMN dead INTEGER DEFAULT 0")
                    self.db.execute("ALTER TABLE facts ADD COLUMN replaced_by INTEGER")
                if "owner" not in cols:
                    self.db.execute("ALTER TABLE facts ADD COLUMN owner TEXT NOT NULL DEFAULT 'user'")
                if "owner" not in self._cols("aliases"):
                    self.db.execute("ALTER TABLE aliases RENAME TO aliases_old")
                    self.db.execute("CREATE TABLE aliases(alias TEXT, owner TEXT NOT NULL, fact_id INTEGER, "
                                    "PRIMARY KEY(alias, owner))")
                    self.db.execute("INSERT INTO aliases SELECT alias, 'user', fact_id FROM aliases_old")
                    self.db.execute("DROP TABLE aliases_old")
                self.db.execute("UPDATE meta SET v=? WHERE k='schema'", (str(SCHEMA),))
        self.db.execute("CREATE INDEX IF NOT EXISTS facts_owner ON facts(dead, owner)")
        self.db.execute("CREATE INDEX IF NOT EXISTS aliases_fact ON aliases(fact_id)")

    # --- dense model (lazy, CPU) ---
    def _embed(self, texts: list[str]) -> np.ndarray:
        if self._emb is None:
            name = self.embed_model.rsplit("/", 1)[-1]
            if self.embed_model == BUNDLED_NAME:
                from .embedder import Embedder
                try:
                    self._emb = Embedder(BUNDLED_DIR)
                except Exception as e:  # a missing or damaged file
                    raise ModelDownloadError(f"Couldn't load the {name} model from the package. "
                                             "Install mustache-mem again.") from e
            else:
                try:
                    from model2vec import StaticModel
                except ImportError as e:
                    raise ModelDownloadError("A different embedding model needs the model2vec package. "
                                             "Run: pip install model2vec") from e
                try:
                    self._emb = StaticModel.from_pretrained(self.embed_model)
                except Exception as e:  # no network, proxy, missing repo, bad cache
                    raise ModelDownloadError(f"Couldn't download the {name} model from Hugging Face. "
                                             "Check your connection and run again.") from e
        v = np.asarray(self._emb.encode(texts), dtype=np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-8)

    def _new_vectors(self) -> None:
        """Make the vectors of all live facts again with the current model (one time, for a file of version 1.0.x).
        The facts, the aliases and the history do not change. If a step fails, the file stays as it was."""
        rows = self.db.execute("SELECT f.id, f.value, t.body FROM facts f JOIN fts t ON t.rowid = f.id "
                               "WHERE f.dead=0").fetchall()
        for i in range(0, len(rows), 1000):
            part = rows[i:i + 1000]
            # the body of the text index is: text, key, aliases, value. The vector does not include the value.
            vecs = self._embed([b[:-len(v)].rstrip() if b.endswith(v) else b for _, v, b in part])
            self.db.executemany("UPDATE facts SET vec=? WHERE id=?", [(x.tobytes(), r[0]) for x, r in zip(vecs, part)])
        self.db.execute("UPDATE meta SET v=? WHERE k='embed_model'", (self.embed_model,))

    def close(self) -> None:
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # --- write ---
    def set(self, key: str, value: str, aliases: list[str] | None = None, text: str | None = None,
            owner: str | None = None, force: bool = False) -> int:
        """Store a fact and return its fact_id. self.last_write has the details. A fact of a different owner is replaced
        only with force=True. Without it, the two facts stay and last_write has "conflicts" and "warning"."""
        owner = norm_owner(owner) if owner else self.owner
        value = str(value).strip()
        if not value:
            raise ValueError("the value is empty")
        # A model can put the value into the key ("Garrick access code 5678"). The value is not part of the name.
        # With the value in the key, an update has a new key, the old fact stays live, and the read sees both.
        key = drop_value(key, value) or key
        aliases = [a for a in (drop_value(x, value) for x in (aliases or [])) if a]
        text = text or ""
        cand = [norm_key(key)] + [norm_key(a) for a in aliases]
        cand = [k for k in dict.fromkeys(cand) if k and alias_ok(k)]
        if not cand:
            cand = [norm_key(key)] if norm_key(key) else []
        if not cand:
            raise ValueError("the key has no usable words")
        body = " ".join([text, key, " ".join(aliases), value])
        vec = self._embed([" ".join([text, key, " ".join(aliases)])])[0]
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")      # no other process can write between the search and the insert
            hit, how = self._find_old(owner, key, cand, aliases, value, text)
            others = []
            for o in self._owners():
                if o != owner:
                    f, h = self._find_old(o, key, cand, aliases, value, text)
                    if f is not None:
                        others.append((f, h))
            if hit is not None:                     # the new fact gets the aliases of the old one: same slot, same conflicts
                for f, o in self._same_slot(hit):
                    if o not in [self._fact(x)["owner"] for x, _ in others]:
                        others.append((f, "alias"))
            found = [self._fact(f) for f, _ in others]
            cur = self.db.execute("INSERT INTO facts(key, value, text, updated, vec, dead, owner) VALUES (?,?,?,?,?,0,?)",
                                  (key, value, text, time.time(), vec.tobytes(), owner))
            fid = cur.lastrowid
            old = [] if hit is None else [(hit, how)]
            for f, _ in old + (others if force else []):
                self.db.execute("UPDATE facts SET dead=1, replaced_by=? WHERE id=?", (fid, f))
                self.db.execute("UPDATE OR REPLACE aliases SET fact_id=?, owner=? WHERE fact_id=?", (fid, owner, f))
                self.db.execute("DELETE FROM fts WHERE rowid=?", (f,))
            self.db.execute("INSERT INTO fts(rowid, body) VALUES (?,?)", (fid, body))
            for k in cand:
                self.db.execute("INSERT OR REPLACE INTO aliases(alias, owner, fact_id) VALUES (?,?,?)", (k, owner, fid))
            if not force:
                # a conflict found by the strict update rule has no common alias: add one, so that a read finds both facts
                for (_, h), f in zip(others, found):
                    if h == "merge":
                        self.db.execute("INSERT OR IGNORE INTO aliases(alias, owner, fact_id) VALUES (?,?,?)",
                                        (norm_key(f["key"]), owner, fid))
        if force and others:
            hit, how = (old + others)[0]
        self.last_write = dict(fact_id=fid, replaced=hit, how=how)
        brief = [{k: f[k] for k in ("fact_id", "owner", "key", "value", "updated")} for f in found]
        if force:
            if brief:
                self.last_write["forced"] = brief
            return fid
        bad = [f for f in brief if f["value"] != value]
        same = [f for f in brief if f["value"] == value]
        if bad:
            self.last_write["conflicts"] = bad
            self.last_write["warning"] = (
                "conflict with " + "; ".join(f'fact #{f["fact_id"]}, owner {f["owner"]}' for f in bad)
                + ". The other fact was not replaced. All the facts stay.")
        if same:
            self.last_write["agrees"] = same
        return fid

    def _owners(self) -> list[str]:
        """The owners that have live facts."""
        return [r[0] for r in self.db.execute("SELECT DISTINCT owner FROM facts WHERE dead=0 ORDER BY owner")]

    def _find_old(self, owner: str, key: str, cand: list[str], aliases: list[str], value: str, text: str):
        """The live fact of this owner that the write is about, and the rule that found it. Or (None, None)."""
        for k in cand:
            r = self.db.execute("SELECT fact_id FROM aliases WHERE alias=? AND owner=?", (k, owner)).fetchone()
            if r:
                return r[0], "alias"
        f = self._same_short_key(owner, key, cand)
        if f is not None:
            return f, "key"
        f = self._update_target(owner, key, aliases, value, text)
        return (f, "merge") if f is not None else (None, None)

    def _near_value(self, text: str, value: str) -> list[str]:
        """The words of the text within merge_window words of the value (all words if the value is not in it)."""
        w = words(text)
        vw = words(value)
        pos = [i for i in range(len(w)) if vw and w[i:i + len(vw)] == vw]
        if not pos:
            return w
        n = self.merge_window
        return [x for p in pos for x in w[max(0, p - n):p + len(vw) + n]]

    def _same_short_key(self, owner: str, key: str, cand: list[str]) -> int | None:
        """A key with one useful word ("phone number", "birthday") is not in the alias table if the fact also has
        longer aliases. Returns the one live fact with the same key, or None. If the old fact and the new write both
        have longer aliases and none agrees ("Rowan": access code, alarm code), they can be different attributes:
        do not replace."""
        nk = norm_key(key)
        if not nk or alias_ok(nk) or nk in GENERIC or nk.isdigit() or len(nk.split()) != 1:
            return None
        same = [r[0] for r in self.db.execute("SELECT id, key FROM facts WHERE dead=0 AND owner=?", (owner,))
                if full_key(r[1]) == full_key(key)]
        if len(same) != 1:
            return None                      # no old fact, or more than one: do not guess
        return None if any(map(alias_ok, cand)) and self._long_aliases(same[0]) else same[0]

    def _update_target(self, owner: str, key: str, aliases: list[str], value: str, text: str) -> int | None:
        """Strict update merge. Returns the one old fact that this write updates, or None."""
        near = self._near_value(text, value)
        have = set(words(key.replace("_", " "))) | set(near)
        hits = []
        for fid, okey, otext, oval in self.db.execute(
                "SELECT id, key, text, value FROM facts WHERE dead=0 AND owner=? ORDER BY id", (owner,)):
            kw = norm_key(okey).split()
            if not alias_ok(" ".join(kw)) or not set(kw) <= have:
                continue
            nk = set(norm_key(key).split())
            if set(kw) < nk:
                continue                     # the new key adds words ("backup access code"): another attribute
            if len(kw) < 3 and " ".join(kw) != norm_key(key):
                continue                     # a short old key ("rowan code") merges only on an equal key
            hits.append((fid, okey, otext, oval))
        if len(hits) != 1:
            return None                      # no old fact, or more than one: do not guess
        fid, okey, otext, oval = hits[0]
        a, b = self._embed([" ".join(self._near_value(otext, oval) + [okey]), " ".join(near)])
        return fid if float(a @ b) >= self.merge_cos else None

    def forget(self, key_or_id: str, force: bool = False, owner: str | None = None) -> bool:
        """Delete a fact and its history. A fact of a different owner is deleted only with force=True. If the key is
        known for more than one owner, only your own fact is deleted. self.last_forget has the details."""
        owner = norm_owner(owner) if owner else self.owner
        self.last_forget = dict(forgotten=False)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if str(key_or_id).isdigit():
                rows = self.db.execute("SELECT id, owner FROM facts WHERE id=?", (int(key_or_id),)).fetchall()
            else:
                rows = self.db.execute("SELECT fact_id, owner FROM aliases WHERE alias=? ORDER BY owner",
                                       (norm_key(key_or_id),)).fetchall()
            mine = [r for r in rows if r[1] == owner]
            rest = [r for r in rows if r[1] != owner]
            # with force, and no fact of your own: delete the fact of the other owner, but do not guess between two
            target = mine or (rest if force and len(rest) == 1 else [])
            left = [r for r in rest if r not in target]
            if target:
                fid = target[0][0]
                self.db.execute("DELETE FROM aliases WHERE fact_id=?", (fid,))
                self.db.execute("DELETE FROM fts WHERE rowid=?", (fid,))
                for old in self.chain(fid):
                    self.db.execute("DELETE FROM facts WHERE id=?", (old,))
                self.last_forget["forgotten"] = True
        if left:
            names = "; ".join(f"fact #{f}, owner {o}" for f, o in left)
            self.last_forget["kept"] = [dict(fact_id=f, owner=o) for f, o in left]
            self.last_forget["warning"] = f"not deleted: {names}. " + (
                "Use the fact_id and force to delete it." if target or len(left) > 1 else "Use force to delete it.")
        return bool(target)

    # --- read ---
    def chain(self, fid: int) -> list[int]:
        """This fact and the fact_ids that it replaced (the update history), newest first. A write with force can replace
        more than one fact."""
        out = [fid]
        for f in out:                        # the list grows in the loop
            out += [r[0] for r in self.db.execute("SELECT id FROM facts WHERE replaced_by=? ORDER BY id DESC", (f,))]
        return out

    def _fact(self, fid: int) -> dict:
        k, v, t, u, o = self.db.execute("SELECT key, value, text, updated, owner FROM facts WHERE id=?", (fid,)).fetchone()
        return dict(fact_id=fid, key=k, value=v, text=t, updated=u, owner=o)

    def _same_slot(self, fid: int) -> list[tuple[int, str]]:
        """The live facts of other owners for the same slot as this fact: a common alias, or the same short key.
        (fact_id, owner), the fact with the most common aliases first, then the newest."""
        if len(self._owners()) < 2:
            return []
        out = self.db.execute(
            "SELECT b.fact_id, b.owner FROM aliases a JOIN aliases b ON b.alias = a.alias AND b.owner != a.owner "
            "JOIN facts f ON f.id = b.fact_id WHERE a.fact_id=? GROUP BY b.fact_id ORDER BY count(*) DESC, f.updated DESC",
            (fid,)).fetchall()
        key, owner = self.db.execute("SELECT key, owner FROM facts WHERE id=?", (fid,)).fetchone()
        if not alias_ok(norm_key(key)):
            # a short key ("birthday") can be missing from the alias table. The limit of _same_short_key is also here:
            # if both facts have longer aliases and none agrees, they can be different attributes.
            long = self._long_aliases(fid)
            out += [(f, o) for f, k, o in self.db.execute(
                "SELECT id, key, owner FROM facts WHERE dead=0 AND owner!=? ORDER BY updated DESC", (owner,)).fetchall()
                if full_key(k) == full_key(key) and (f, o) not in out and not (long and self._long_aliases(f))]
        return out

    def _long_aliases(self, fid: int) -> bool:
        return any(alias_ok(r[0]) for r in self.db.execute("SELECT alias FROM aliases WHERE fact_id=?", (fid,)))

    def _hit(self, path: str, ids: list[int], slot: list[int], **info) -> dict:
        """The result of a read. slot: the facts of different owners for one slot."""
        facts = [self._fact(f) for f in ids]
        res = dict(status="hit", path=path, candidates=facts, **info)
        if len({f["value"] for f in facts if f["fact_id"] in slot}) > 1:
            res["conflict"] = [f["fact_id"] for f in facts if f["fact_id"] in slot]
        return res

    def get(self, query: str, keys: list[str] | None = None, top_k: int = 3) -> dict:
        t0 = time.perf_counter()
        for k in [norm_key(x) for x in (keys or [])] + [norm_key(query)]:
            if not k:
                continue
            rows = self.db.execute("SELECT a.fact_id, a.owner FROM aliases a JOIN facts f ON f.id = a.fact_id "
                                   "WHERE a.alias=? ORDER BY f.updated DESC", (k,)).fetchall()
            if rows:
                slot = {o: f for f, o in rows}
                for f, o in self._same_slot(rows[0][0]):
                    slot.setdefault(o, f)            # the same slot, but the other owner does not have this alias
                self.last = dict(path="alias", ms=(time.perf_counter() - t0) * 1e3)
                return self._hit("alias", list(slot.values()), list(slot.values()))
        n = self.db.execute("SELECT count(*) FROM facts WHERE dead=0").fetchone()[0]
        if n == 0:
            return dict(status="abstain", path="empty", candidates=[])
        # gate 1: drop stop words and words in more than df_frac of the facts (each owner can have a copy of one fact)
        min_df = len(self._owners())
        qw = [w for w in dict.fromkeys(words(query + " " + " ".join(keys or []))) if w not in STOP]
        kept = []
        for w in qw:
            df = self.db.execute("SELECT count(*) FROM fts WHERE fts MATCH ?", (f'"{w}"',)).fetchone()[0]
            if df and df <= max(min_df, self.df_frac * n):
                kept.append(w)
        sparse = []
        if kept:
            sparse = [r[0] for r in self.db.execute(
                "SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT 50", (" OR ".join(f'"{w}"' for w in kept),))]
        ids, vecs = [], []
        for fid, vb in self.db.execute("SELECT id, vec FROM facts WHERE dead=0"):
            ids.append(fid); vecs.append(np.frombuffer(vb, dtype=np.float32))
        qv = self._embed([" ".join([query] + list(keys or []))])[0]
        cos = np.stack(vecs) @ qv
        order = np.argsort(-cos)[:50]
        dense = [ids[i] for i in order]
        cmap = {ids[i]: float(cos[i]) for i in range(len(ids))}
        rrf: dict[int, float] = {}
        for lst in (dense, sparse):
            for r, fid in enumerate(lst):
                rrf[fid] = rrf.get(fid, 0.0) + 1.0 / (self.rrf_k + r + 1)
        fused = sorted(rrf, key=lambda f: -rrf[f])
        # facts of different owners for the same slot are one fact here, not two that compete. One fact for each owner:
        # the best one. If an owner has two near facts, that is still a doubt, and gate 3 sees it.
        slot = {}
        for f, o in self._same_slot(fused[0]):
            if f in rrf and (o not in slot or cmap[f] > cmap[slot[o]]):
                slot[o] = f
        slot = [f for f in fused if f == fused[0] or f in slot.values()]
        c1 = max(cmap[f] for f in slot)
        rest = [f for f in fused if f not in slot]
        c2 = max([cmap[f] for f in rest] or [self.c0])
        ms = (time.perf_counter() - t0) * 1e3
        info = dict(c1=round(c1, 3), c2=round(c2, 3), kept=kept, ms=round(ms, 2))
        if c1 < self.tau:
            self.last = dict(path="gate2", **info)
            return dict(status="abstain", path="gate2", candidates=[], **info)
        if (c1 - self.c0) < self.margin * max(c2 - self.c0, 1e-6):
            self.last = dict(path="gate3", **info)
            return dict(status="abstain", path="gate3", candidates=[], **info)
        self.last = dict(path="fallback", **info)
        return self._hit("fallback", slot + rest[:max(0, top_k - len(slot))], slot, **info)

    def dump(self) -> str:
        return json.dumps([self._fact(r[0]) for r in self.db.execute("SELECT id FROM facts WHERE dead=0")], indent=1)


NUMERIC = re.compile(r"\b\d{3,}\b")


def spans(text: str, window: int = 15, max_words: int = 40) -> list[str]:
    """Write-side splitter for raw text. Sentences with a 3+ digit number are candidates. A sentence longer than
    max_words is cut to the words within `window` of each number (near windows join), so that a fact inside a long
    run of other text gets a short span of its own."""
    out = []
    for s in re.split(r"(?<=[.!?])\s+", text):
        if not NUMERIC.search(s):
            continue
        w = s.split()
        if len(w) <= max_words:
            out.append(s.strip())
            continue
        idx = [i for i, x in enumerate(w) if NUMERIC.search(x)]
        lo, hi = None, None
        for i in idx:
            a, b = max(0, i - window), min(len(w), i + window + 1)
            if lo is not None and a <= hi:
                hi = b
                continue
            if lo is not None:
                out.append(" ".join(w[lo:hi]))
            lo, hi = a, b
        out.append(" ".join(w[lo:hi]))
    return out
