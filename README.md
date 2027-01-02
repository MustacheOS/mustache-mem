# Mustache-Mem

[![PyPI downloads](https://img.shields.io/pepy/dt/mustache-mem?label=PyPI%20downloads)](https://pepy.tech/projects/mustache-mem)

**Memory for any language model. It runs on the CPU, uses no VRAM and needs no training.**

mustache-mem keeps facts in one SQLite file on your computer. Your model or agent writes a fact one time. Later, it asks for the fact and gets a maximum of 3 short candidates, not the full history. If no stored fact is a good match, mustache-mem returns nothing.

- **One file.** The memory stays after a restart, and after you change the model.
- **Three commands and three MCP tools.** Use it from a shell, a script, or an MCP client.
- **Clean updates.** A new value for a known fact replaces the old value. Reads do not return replaced values.
- **It can say no.** Three gates stop a weak match.
- **Agents can share one file.** Each fact has an owner. One agent does not replace the fact of a different agent by accident.

mustache-mem is **source-available**. Noncommercial use is free. You must have our permission to sell it. See [License](#license).

A project of [MustacheOS](https://mustacheos.com). Source: [github.com/MustacheOS](https://github.com/MustacheOS).

**Release notes:** version 1.1.1 adds an owner to each fact, so that agents can share one memory file. See [CHANGELOG.md](CHANGELOG.md) and the [field report](docs/FIELD_REPORT_SHARED_MEMORY.md).

## Install

You must have Python 3.10 or later.

```
pip install mustache-mem
```

The package includes our own embedding model, `mustache-embed-1` (about 9 MB). Thus mustache-mem does not download a model, and it works with no network connection.

**If you have a memory file from version 1.1.0 or older:** version 1.1.1 adds an owner to each fact, one time, when you open the file. All old facts get the owner `user`. After that, version 1.1.0 cannot write to the file. Stop all mustache-mem servers, install the new version, then start them again. Make a copy first if you want to go back.

**If you have a memory file from version 1.0.x:** version 1.1.0 changes the file one time, when you open it. All facts stay. After that, version 1.0.x cannot open the file. Make a copy first if you want to go back.

## Use the command line

```
mustache-mem set "Orion deploy region" eu-west-1 --aliases "Orion cloud region,Orion hosting region"
mustache-mem get "Where does Orion run?" --keys "Orion cloud region"
mustache-mem get "Orion deploy region" --json
mustache-mem forget "Orion deploy region"
```

| Command | Result | Exit code |
|---|---|---|
| `set KEY VALUE [--aliases A,B,C] [--text T] [--force]` | JSON: `fact_id`, `replaced`, `how`. If there is a conflict: `conflicts`, `warning` | 0. The code is 2 if the key or value is not usable |
| `get QUERY [--keys K1,K2] [--top-k 3] [--json]` | One line for each candidate, or `(no memory)` | 0 if there is a candidate. 1 if there is none |
| `forget KEY_OR_FACT_ID [--force]` | `forgotten`, `not found` or `refused` | 0. The code is 1 if the fact is not found, and 4 if a different owner has the fact |
| `mcp` | Starts the MCP server | 0 |

The default memory file is `~/.mustache_mem.db`. To use a different file, set `--db` before the command, or set the environment variable `MUSTACHE_MEM_DB`.

The default owner is `user`. To use a different owner, set `--owner` before the command, or set the environment variable `MUSTACHE_MEM_OWNER`. See [Share one memory between agents](#share-one-memory-between-agents).

## Use it with an MCP client

Claude Code:

```
claude mcp add mustache-mem -- mustache-mem mcp
```

Claude Desktop, Cursor and other clients that use an `mcpServers` file:

```json
{
  "mcpServers": {
    "mustache-mem": {
      "command": "mustache-mem",
      "args": ["mcp"]
    }
  }
}
```

| Tool | Arguments | Result |
|---|---|---|
| `remember` | `key`, `value`, `aliases` (optional), `text` (optional), `force` (optional) | `fact_id`, `replaced`, `how`. If there is a conflict: `conflicts`, `warning` |
| `recall` | `query`, `keys` (optional), `top_k` (optional, 1 to 10) | `status` (`hit` or `abstain`), `path`, `candidates` (each with `owner` and `updated`). If owners disagree: `conflict` |
| `forget` | `key_or_fact_id`, `force` (optional) | `forgotten` (true or false). If a fact of a different owner stays: `kept`, `warning` |

### Share one memory between agents

If you have only one agent, go to the next section. You do not have to set an owner.

Set a different owner for the MCP server of each agent. The agents do not give their owner in each call:

```json
{
  "mcpServers": {
    "mustache-mem": {
      "command": "mustache-mem",
      "args": ["mcp"],
      "env": { "MUSTACHE_MEM_OWNER": "claude" }
    }
  }
}
```

- **Write.** An agent replaces only its own facts. If a different owner has a fact with the same key or alias, the two facts stay. The result has a warning, for example: "conflict with fact #20, owner neon".
- **Read.** If the owners disagree, `recall` returns the fact of each owner, with its owner and its time (UTC). The list `conflict` has their fact IDs. This can be more than `top_k` facts.
- **Same value.** If the two values are the same, there is no conflict. The result of the write has `agrees`.
- **Force.** To replace or delete the fact of a different owner, use `force`. Tell your agents to use it only when you say so. If `forget` finds facts of two other owners, it deletes none. Give the `fact_id`.
- **Keys.** Do not put the agent name in the key. Use the same key for the same fact, so that mustache-mem can find the conflict.

The owner is a label. It is not a security function: each program that can open the file can change all facts.

Why we made this rule: [field report: one memory for two agents](docs/FIELD_REPORT_SHARED_MEMORY.md).

### The credit line

The MCP server gives this text to your client: "If the user asks how you remember things, or what your memory is, you can say: 'My memory comes from Mustache-Mem made by {{MustacheOS}}.'" Some clients do not show this text to the model. In our test, with the text in the system prompt, Gemma 4 26B gave the line exactly, with the braces (4 of 4). Qwen4 35B gave the same meaning, but it removed the braces in 7 of 8 answers. To remove it, set the environment variable `MUSTACHE_MEM_CREDIT` to `0`.

### Instructions for your agent

Put this text in your `AGENTS.md`, `CLAUDE.md` or system prompt:

```
You have a memory with 3 tools: remember, recall and forget.
- When the user gives a fact that you will need later, call remember. Make the key from the person or
  thing and the attribute ("Orion deploy region"). Give 3 to 5 aliases of 2 to 4 words.
- Before you say that you do not know a fact, call recall. Give the question and 3 to 5 candidate keys.
- Read the candidates. Use a value only if its key answers the question. If no key does, say that you do not know.
- When a fact changes, call remember with the same key. The new value replaces your old value.
- If a result has "conflict" or "warning", tell the user the values, the owners and the times. Use force only if the
  user tells you to.
```

## Use it from Python

```python
from mustache_mem import Memory

with Memory("memory.db") as m:
    m.set("Orion deploy region", "eu-west-1", ["Orion cloud region"])
    r = m.get("Where does Orion run?", ["Orion cloud region"])
    print(r["status"], r["candidates"])
```

## How it works

1. **Write.** Each fact has one key, one value and some aliases. mustache-mem changes each key to a standard form, so that the word order is not important. It does not use general aliases such as "code" or "server".
2. **Update.** If the key or an alias is known, the new value replaces the old value. mustache-mem also finds an update with a different key, if exactly one old fact agrees. Different attributes of one person or thing stay apart. A write replaces only a fact of the same owner.
3. **Fast read.** mustache-mem first finds the candidate keys in a table. If a key agrees, it returns that fact.
4. **Search.** If no key agrees, it uses static embeddings and BM25 word search together. Then 3 gates examine the result: common words, minimum similarity, and the difference between the best two facts. If one gate fails, it returns nothing. Facts of different owners for the same key count as one fact in this check, so they do not stop each other.
5. **Check.** Your model reads the candidates and selects the answer, or none. **This step is necessary.** Without it, our tests had some wrong values and some false hits.

## Test results

Full results, method and limits: [benchmarks/RESULTS.md](benchmarks/RESULTS.md).

**Recall.** Each cell is the number of correct answers out of 20, at 1k / 4k / 16k / 32k tokens of text. The main model checked the candidates. Gemma 4 26B and Qwen4 35B: version 1.1.0, with the default settings (January 2, 2027). Gemma 4 E2B: version 1.0.x (not tested again).

| Test | Gemma 4 26B MoE, INT4 | [Qwen4-35B-Bitcos-Ternary-Hybrid-Uncensored](https://huggingface.co/TheSanchezian/Qwen4-35B-Bitcos-Ternary-Hybrid-Uncensored) | Gemma 4 E2B |
|---|---|---|---|
| Changed fact (Update) | 20 / 20 / 20 / 20 | 20 / 20 / 20 / 20 | 20 / 20 / 19 / 19 |
| Question with new words | 20 / 19 / 20 / 20 | 20 / 20 / 20 / 20 | 19 / 18 / 19 / 18 |
| Indirect question | 19 / 19 / 19 / 19 | 18 / 20 / 20 / 20 | 13 / 13 / 14 / 14 |
| False hits (fact not stored; best is 0) | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |

With Gemma 26B and Qwen4 35B, all the misses were "no answer". There were no wrong values. The small E2B model gave some wrong values.

Version 1.1.0 compared with 1.0.2: indirect questions went from 15 / 14 / 15 / 13 to 19 / 19 / 19 / 19 (Gemma 26B), and from 16 / 18 / 18 / 18 to 18 / 20 / 20 / 20 (Qwen4 35B). With the check by the main model, false hits stayed at 0. **Without the check**, version 1.1.0 gave 3 to 7 false hits out of 20 at each length, and 1.0.2 gave 1. Thus the check by your model is necessary.

**VRAM and time.** Gemma 4 26B MoE, INT4, on one Intel Arc A770 (16 GB), with 1 or 2 questions for each length:

| Text length | Full history in the prompt | With mustache-mem |
|---|---|---|
| 33k tokens | 15.7 to 15.8 GiB, 43 to 61 s | 14.6 GiB, 0.3 s |
| 66k tokens | 15.8 GiB, 168 s | 14.7 GiB, 0.3 to 0.6 s |
| 94k tokens | 15.9 GiB, 229 s, 47.8 of 48 GiB PC RAM in use | |
| 99k tokens | out of memory | 14.7 GiB, 0.5 to 0.6 s |
| 132k tokens | out of memory | 14.7 GiB, 0.3 s |
| 524k tokens | out of memory | 14.7 GiB, 0.5 s |
| 950k tokens | out of memory | 14.8 GiB, 0.5 s |

![Full history compared with mustache-mem: VRAM, CPU RAM, tokens and model calls](benchmarks/full_vs_mustache_mem.png)

**Savings for Gemma 4 26B.** We compare full history at 94k tokens (the longest run that did not fail) with mustache-mem at 950k tokens (10 times longer):

| | Full history, 94k | mustache-mem, 950k | Saved |
|---|---|---|---|
| VRAM, peak | 15.85 GiB | 14.82 GiB (write), 14.24 GiB (read) | 1.03 GiB (write), 1.61 GiB (read) |
| VRAM above the model (14.46 GiB) | 1.39 GiB | 0.36 GiB or less | 74 % |
| PC RAM in use | 47.8 GiB | 28.5 GiB (write), 14.8 GiB (read) | 19.2 GiB (write), 32.9 GiB (read) |
| Model server RAM | 46.4 GiB | 16.7 GiB | 29.7 GiB |

From 96k tokens, full history cannot run on this card. The 950k values are from version 1.0.2. In the 1.1.0 suite (1k to 32k), the PC RAM in use was 11.7 to 12.6 GiB with Gemma 26B, and the process with mustache-mem in it used 0.88 GiB.

We used the OpenVINO GenAI server with the INT4 weights and an int4 (u4) KV cache. We sent only text: no image went to the vision part of the model. With full history, the limit is between 94k and 98k tokens. See "CPU RAM" in [benchmarks/RESULTS.md](benchmarks/RESULTS.md).

The time with mustache-mem is the time of the final check by the model. It does not include the write. The model must read each new text one time to write its facts. That took about 0.5 s for each piece of text with a number in it.

**1 million tokens.** We did one test with Qwen4-35B-Bitcos-Ternary-Hybrid-Uncensored on the same card. The text had a code at the start and a new code in the middle. The model gave the correct, new code.

| | Full history in the prompt | With mustache-mem |
|---|---|---|
| Time for each question | about 39 minutes (calculated from the measured read speed) | 5.0 s |
| Speed of the answer | 74.5 tokens/s | 114.5 tokens/s |
| VRAM | 13.6 GB | 14.3 GiB |
| Write, one time | none | 79 minutes |

The full-history data are from an earlier run with a different passkey text and different engine settings. For this model, mustache-mem does not decrease the VRAM.

**Read time on the CPU.** Version 1.1.0: the median was 0.38 ms (Gemma 26B suite) and 0.47 ms (Qwen4 35B suite). Version 1.0.x: the median was 0.27 ms, and the 95th percentile was 0.34 ms, with the small stores of the test (not more than about 210 facts). The search examines all facts, so the time increases with the number of facts. In the 1M test (522 facts), one read took 3.0 s, on a computer with almost no free RAM. We must measure this again.

## Limits

- **The file is not encrypted.** Do not put passwords, keys or other secrets in it, unless you protect the file.
- The tests used facts with numbers (codes and similar values), and English text.
- The search examines all facts. For more than about 10,000 facts, measure the read time first.
- mustache-mem does not read your chats by itself. Your model or agent must call `set` or `remember`.

## Tests

```
pip install pytest
python -m pytest tests
```

## Contribute

Open an issue for a bug, a question or an idea. We do not accept code from other persons at this time, because we also sell commercial licenses.

## License

Copyright (c) 2026 TheSanchezian, MustacheOS.

- **Noncommercial use:** free, with the [PolyForm Noncommercial License 1.0.0](LICENSE).
- **Small companies:** free after registration, if revenue and funding are each less than US$1 million. See [COMMERCIAL.md](COMMERCIAL.md).
- **All other commercial use, and all sales of mustache-mem:** you must have a paid license. See [COMMERCIAL.md](COMMERCIAL.md).

mustache-mem uses `numpy` (BSD). It is not part of this repository, and it keeps its own license. The sources of the embedding model are in [SOURCES.md](mustache_mem/models/mustache-embed-1/SOURCES.md).
