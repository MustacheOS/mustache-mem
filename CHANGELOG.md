# Changelog

## 1.1.1 (2027-01-02)

- **Update all your mustache-mem servers together.** The memory file changes one time, when version 1.1.1 opens it. All old facts get the owner `user`. After that, version 1.1.0 and older versions cannot write to the file. Stop all servers, install 1.1.1, then start them again. Make a copy of the file first if you want to go back.

- New: each fact has an owner. A write replaces a fact only if the owner is the same. If the owner is different, the two facts stay, and the result has `conflicts` and `warning` ("conflict with fact #20, owner neon"). Before, two agents with one memory file could replace the facts of each other, also if the keys had different prefixes and only one alias was the same.
- New: `force` for `set`, `remember` and `forget`. It replaces or deletes the fact of a different owner. The replaced facts stay in the history.
- New: if owners disagree, a read returns the fact of each owner, with its owner and its time. Gate 3 does not stop them. All other facts still go through gate 3.
- New: `MUSTACHE_MEM_OWNER` and `--owner` set the owner. The default is `user`. With one owner, the results of writes and searches are the same as in 1.1.0.
- `recall` and `get --json` show `owner` for each candidate. `recall` also shows `updated` (the time, UTC).
- `forget` with a `fact_id` that is not in the file now gives `not found`. Before, it gave `forgotten`.
- Two programs can write to one file at the same time. The second write waits for the first write. A database error does not stop the MCP server.
- The memory file changes one time, when you open it (schema 3). All old facts get the owner `user`. After that, version 1.1.0 and older versions cannot write to the file. Update all your mustache-mem servers together.
- Test with no main model (150 short keys, 1,800 questions with new words and 600 questions about facts that are not stored): with one owner, all 2,400 results are the same as in 1.1.0. When two owners each had a different value for every fact, the read gave the two values for 1,095 questions (one owner: 1,131 hits). There were no new false hits.
- Suite with a main model (1k to 32k, Gemma 4 26B INT4 and Qwen4-35B-Bitcos): we did not run the models again for this release. We ran the suite with the saved answers of the 1.1.0 run. All prompts to the model were the same as in 1.1.0, so all answers came from the saved answers, and all results are the same as in 1.1.0. The median read time was 0.45 ms and 0.55 ms (1.1.0: 0.38 ms and 0.47 ms).
- Field report: [docs/FIELD_REPORT_SHARED_MEMORY.md](docs/FIELD_REPORT_SHARED_MEMORY.md). Two agents used one file, and one agent replaced a fact of the other. The owner rule is the correction.
- New tests: `tests/test_owner.py`.

## 1.1.0 (2027-01-02)

- New embedding model: `mustache-embed-1`, made by MustacheOS. It replaces blink-8M. The model files are 9 MB (before: 31 MB).
- In our test of short personal facts (40 facts, 240 questions with new words, no main model), the new model finds 53 % of the facts and blink-8M finds 26 %, at the same 5 % of weak results. For topics that were not in the training, the new model finds 43 %. The test is small, and one author wrote it.
- For general document search, blink-8M is better (55 compared with 44, mean NDCG@10 of 7 small public tests). mustache-mem is for short facts.
- New default limits: `tau` is 0.34 (before 0.30) and `merge_cos` is 0.50 (before 0.55). If you set these values yourself, test them again.
- mustache-mem does not use the `model2vec` package now. It uses only `numpy`. If you use a different embedding model with `embed_model`, install `model2vec` yourself.
- A memory file from version 1.0.x gets new vectors one time, when you open it. The facts, aliases and history stay. After that, version 1.0.x cannot open the file.
- The MCP server gives the client a credit line: "My memory comes from Mustache-Mem made by {{MustacheOS}}." Set `MUSTACHE_MEM_CREDIT` to `0` to remove it.
- New tests: `tests/test_model_1_1.py`.
- Suite with a main model (1k to 32k, the 1.0.2 items): indirect questions 19 / 19 / 19 / 19 with Gemma 4 26B INT4 (1.0.2: 15 / 14 / 15 / 13) and 18 / 20 / 20 / 20 with Qwen4-35B-Bitcos-Ternary-Hybrid-Uncensored (1.0.2: 16 / 18 / 18 / 18). Updates stay at 20 of 20. False hits stay at 0, and there are no wrong values. Without the check by the main model, there are more false hits (3 to 7 of 20, before 1). See `benchmarks/RESULTS.md`.
- The full engine with its default limits, and no main model: 57 % of the facts found with 6.7 % weak results (1.0.2: 41 % / 7.5 %). The engine uses 23 MB of memory above NumPy (1.0.2: 101 MB). See `benchmarks/RESULTS.md`.
- New graph: `benchmarks/full_vs_mustache_mem.png` (VRAM, CPU RAM, tokens and model calls, full history compared with mustache-mem).
- The model files are not changed by Git on Windows (`.gitattributes`).

## 1.0.2 (2027-01-01)

- Correction: an update of a fact with a short key ("phone number", "birthday") now replaces the old value, also if the old fact has longer aliases and the new write has none. Before, the two values stayed, and an alias could return the old value. `how` is `key` for this update.
- Correction: a short value does not damage the key. Before, "notification sound" with the value "on" became "notificati sound", and the next update did not find it.
- Limit: if the old fact and the new write have the same short key and different longer aliases, the two facts stay, because they can be different facts. Use a key with the owner and the attribute ("Anna phone number").
- This version does not repair files that already have the two values. To repair a fact, use `forget` with each `fact_id`, then store the fact again.
- New tests: `tests/test_short_keys.py`.
- Benchmark suite again, 1k to 32k, with the 1.0.2 engine: 0 false hits with all 3 models. See "Version 1.0.2" in `benchmarks/RESULTS.md`.

## 1.0.1 (2026-12-31)

- The package includes the blink-8M embedding model (MIT License, from minishlab/blink-8M on Hugging Face). mustache-mem does not download a model on the first run, and it works with no network connection.
- If the model cannot be loaded, `set` and `get` show one line: "Couldn't download the blink-8M model from Hugging Face. Check your connection and run again." The exit code is 3. Before, `set` showed a long traceback. The MCP tools return the same text as a tool error.
- New tests: `tests/test_offline.py`.

## 1.0.0 (2026-12-31)

- First public release on PyPI and GitHub.
- SQLite memory file, CLI (`set`, `get`, `forget`), and an MCP server with 3 tools (`remember`, `recall`, `forget`).
- Hybrid read: exact key and alias lookup, then blink-8M dense search and FTS5 BM25, fused with RRF, with 3 gates.
- Strict update merge with tombstones. A replaced value is not read again.
- Benchmarks with Gemma 4 E2B, Gemma 4 26B MoE INT4 and Qwen4-35B-Bitcos-Ternary-Hybrid-Uncensored, 1k to 1M tokens. See `benchmarks/RESULTS.md`.
