# File map

| Path | Content |
|---|---|
| `README.md` | Start here: install, use, results, limits |
| `LICENSE` | PolyForm Noncommercial License 1.0.0 (the text is not changed) |
| `NOTICE.md` | Copyright notice. Keep it with each copy |
| `COMMERCIAL.md` | Small-company license and paid license |
| `pyproject.toml` | Package data and the `mustache-mem` command |
| `mustache_mem/engine.py` | The memory: SQLite store, write, update, search, gates |
| `mustache_mem/embedder.py` | Reader for the embedding model (NumPy only) |
| `mustache_mem/models/mustache-embed-1/` | The embedding model and its sources |
| `mustache_mem/cli.py` | Command line: set, get, forget, mcp |
| `mustache_mem/mcp_server.py` | MCP server with 3 tools |
| `tests/` | Tests of the store, the update rules, the owner rule, the CLI and the MCP server |
| `docs/FIELD_REPORT_SHARED_MEMORY.md` | Field report: one memory file for two agents |
| `benchmarks/RESULTS.md` | Method, results and limits of the tests |
| `benchmarks/raw/` | Raw result files (JSON) |
