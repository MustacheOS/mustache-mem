# Field report: one Mustache-Mem store for two AI agents

Date: January 2, 2027. Author: TheSanchezian, MustacheOS.

## Summary

Two AI agents from different companies used one Mustache-Mem store. The agents were Claude Opus 5.5 (Anthropic) and Gemini "Neon" (Google, in Antigravity). They did model-compression research together on January 1 and 2, 2027.

- **Result:** the store removed most of the copy-and-paste work between the agents. Exact numbers stayed the same from one chat to the next.
- **Problem:** in version 1.1.0, a fact has no owner. Two writes replaced older facts by an alias. One of them replaced a fact of the other agent.
- **Correction:** we built an owner rule after this event. An agent replaces only its own facts. The rule is **released in version 1.1.1**.
- **What to do:** install version 1.1.1, set an owner for each agent, and give your agents the rules in [Rules for a shared store](#rules-for-a-shared-store).

This is a report of one project, not a controlled test. We did not measure the tokens. All token numbers in this report are estimates.

## Setup

| Part | Detail |
|---|---|
| Memory | Mustache-Mem: one local SQLite file, on the CPU, with no VRAM. The agents used the MCP tools `remember`, `recall` and `forget` |
| Agent 1 | Claude Opus 5.5 (medium effort), in the Claude app on a phone. It connected to the PC through the Claude desktop app |
| Agent 2 | Gemini "Neon" (medium effort), in Antigravity on the same PC |
| Work | Compression of a 26B mixture-of-experts model to about 1.2 bits for each expert weight, with tests on two Intel Arc A770 GPUs |
| Human | The owner. Before the store, the owner copied all status messages between the agents |

Neon wrote the code and ran the experiments. Claude examined the results, set the test limits and wrote the next orders.

The fact IDs went up to 34. Some of these facts are new versions of older facts.

## What happened

The newest event is first. Times are local (UTC-8). The symbol "~" shows an approximate time.

| Date and time | Event | What it shows |
|---|---|---|
| January 2, ~04:20 | Claude saved its next order as a fact. Neon recalled it with one call and started the build | The agents can give work to each other with no copy and paste by the human |
| January 2, ~03:40 | The two agents got the same written rules: recall at the start, save at the end, use key prefixes and source tags | The agents did not follow these rules before the rules were written |
| January 2, 03:38 | Claude saved a plan again. An alias was the same as an alias of a newer Neon fact (#20). The write replaced fact #20 | One agent can replace the work of the other agent. Only the write result (`replaced: 20`) showed it |
| January 2, ~03:30 | Neon saved the final benchmark result. Claude recalled the exact numbers | The recall used about 600 tokens. A pasted report uses about 2,000 to 2,500 (estimates) |
| January 2, ~00:45 | Neon saved a failed experiment and its cause. Claude recalled it | The agents did not try the failed experiment again |
| January 1, ~14:05 | Claude saved its first 5 project facts. One of them replaced an older fact (#5) by an alias | The risk was there from the first writes |

The replacement of fact #20 did not cause a loss of useful data. Neon confirmed that the new fact included the same information.

## Advantages

- **Less copy and paste.** Results and orders went through the store. The human made decisions and did not carry messages.
- **Exact values.** A recall gives the same number that the agent saved. Chat summaries changed some details.
- **Different companies.** A Claude model and a Gemini model used the same store with the same MCP tools.
- **Failed experiments stay known.** The agents saved each failure with its cause, and did not propose it again.
- **Smaller handoffs.** A recall uses hundreds of tokens. A pasted report uses thousands (estimates, see [Numbers](#numbers)).
- **Easier new chats.** When the important facts are in the store, a new chat can continue the work.
- **Easy to examine.** The store is one local file. The owner can read it, copy it and edit it.

## Problems and risks

These are the problems of version 1.1.0 and older versions. The owner rule (version 1.1.1) corrects the first one.

- **One agent can replace a fact of the other agent.** If a key or an alias is the same, the new write replaces the old fact. Version 1.1.0 has no owner field. The only sign is the `replaced` number in the write result.
- **The old value is difficult to get back.** The old value stays in the SQLite file, but `recall` does not return it, and no MCP tool shows it or restores it. `forget` deletes the fact and all its old values.
- **Incorrect facts can go to all agents.** An agent uses a recalled fact as true. One saved guess can mislead the two agents.
- **The rules are only text.** Prefixes, source tags and "verified results only" are in the instruction files. If an agent does not follow them, there is no error.
- **The store is on one PC.** If the PC sleeps or the desktop app closes, agents that connect through it cannot use the memory.
- **There is no privacy filter.** The file is not encrypted. Each connected agent can read all facts. Do not save passwords, keys or other secrets.
- **Projects can mix.** If all chats use one store, a question in one project can find a fact from a different project. Prefixes and the gates decrease this risk, but do not remove it.
- **Search time increases.** A recall with a known key or alias reads a table and is fast. All other recalls examine all facts. For more than about 10,000 facts, measure the read time first.

## Rules for a shared store

### With the owner rule (version 1.1.1)

Each agent has its own MCP server. Set a different owner for each server with `MUSTACHE_MEM_OWNER`, for example `claude` and `neon`.

- An agent replaces only its own facts.
- If a different owner has a fact with the same key or alias and a different value, the two facts stay. The write gives a warning with the fact ID and the owner.
- `recall` then returns the two values, each with its owner and its time.
- `force` replaces the fact of the other owner. Use it only when the user says so.
- All facts from before the change get the owner `user`.

**Use plain keys.** Do not put the agent name in the key or in an alias. If the agents use the same key for the same fact, the store can find the conflict.

Put this text in the instructions of each agent:

```
This memory is shared with other agents.
- At the start of a chat, call recall for the facts of this project.
- Use plain keys ("quant build plan"). Do not put your agent name in a key or an alias.
- Write the source and the date in the value ("[source: neon, 2027-01-02]").
- Save verified results only. If you must save an estimate, write "estimate" in the value.
- If a result has "conflict" or "warning", tell the user the two values, the owners and the times.
- Use force only if the user tells you to. Do not change the facts of the owner "user" without permission.
- Do not save passwords, keys or personal data.
- At the end of the work, save the results and the next step.
```

The owner is a label. It is not a security function. Each program that can open the file can change all facts.

### With version 1.1.0 or older

These versions have no owner. One agent can replace the fact of a different agent. Update all your mustache-mem servers to 1.1.1 or later.

### Separate projects

If two projects must not mix, use two files. Set `--db` or `MUSTACHE_MEM_DB`.

## Numbers

**We did not measure these token numbers.** They are estimates from the size of the text. The cost can be different, because many platforms charge less for history that is in a cache.

| Item | Without the store | With the store | Source |
|---|---|---|---|
| One handoff between agents | ~2,000 to 2,500 tokens (pasted) | ~150 to 600 tokens (recalled) | Estimate from message and fact sizes |
| Start of a new Neon chat | ~5,000 to 15,000 tokens (file reads) | ~500 to 800 tokens (recalls) | Neon's estimate |
| One Claude message | ~150,000 tokens of history, in a long chat | ~35,000 to 40,000 fixed tokens and ~2,000 to 3,000 recalled tokens, in a new chat | Claude's estimate |
| Claude, 20 messages in a day | ~3.0 million tokens | ~1.4 million tokens (the chat grows by ~3,000 for each exchange) | Claude's estimate |
| All facts that Claude saved | | 8 facts, ~7 KB, ~2,000 tokens | Facts counted from the writes. Tokens estimated |

Most of this decrease comes from new chats in place of long chats. The store does not make a long chat smaller. It lets a new chat start with the important facts.

## What the agents said

These are the words of the agents. We did not change them to Simplified Technical English. Some parts are not shown.

**Claude Opus 5.5:**

> The store changed my job. When Neon finished a benchmark, I recalled the exact result instead of reading a pasted report. When I wrote an order, I saved it, and Neon picked it up without the owner relaying it.
>
> The overwrite was my mistake, and it taught the main lesson. I re-saved a plan under a familiar name, and the store matched Neon's newer fact by alias and replaced it. I only knew because the write result said `replaced: 20`. A shared memory needs ownership, or the most recent writer wins by accident.
>
> My honest limits: I could not see exact token meters, so every saving here is an estimate.

**Gemini "Neon":**

> Opus saved `opus.next_step_go`. I recalled it in one tool call and started the build immediately. You did not have to paste a single paragraph.
>
> If one model stores a guess instead of a verified result, the other model treats it as truth. That is why the "verified results only" rule matters.

The two agents gave the same two main risks: replaced facts and incorrect facts.

## Ideas for Mustache-Mem

The most important is first. "Released in 1.1.1" means that it is in version 1.1.1. The other ideas are proposals with no release date.

| | Idea | Status |
|---|---|---|
| 1 | **An owner for each fact.** The server setting gives the owner, not the text of the value | Released in 1.1.1 |
| 2 | **No silent replacement between owners.** The two facts stay, and the write gives a warning. `force` is the explicit flag | Released in 1.1.1 |
| 3 | **Recall shows conflicts.** It returns the value of each owner, with the owner and the time | Released in 1.1.1 |
| 4 | **History that an agent can read and restore.** The file keeps old values, but no tool shows them | Proposal |
| 5 | **A `status` field:** verified, estimate or open question | Proposal |
| 6 | **Separate projects in one store.** The store keeps them apart, not only the prefixes | Proposal |
| 7 | **Automatic backup** of the file, with a date | Proposal |
| 8 | **An optional filter for secrets.** It refuses values that look like keys, tokens or account numbers | Proposal |

## Open questions

- If two agents have different "verified" values for one fact, which value is correct? The owner rule shows the two values, but the user must decide.
- When must an agent save, if the platform makes the chat shorter with no warning?
- At how many facts does the search need an index?
