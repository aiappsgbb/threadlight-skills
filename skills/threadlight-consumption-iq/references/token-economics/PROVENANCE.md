# Provenance

- **Status:** threadlight-owned. Threadlight maintains this copy; it is not synchronised with the source.
- **Source:** `aiappsgbb/awesome-gbb` commit [`88d66161acbb6628f2716e56f352ed1a59213ac4`](https://github.com/aiappsgbb/awesome-gbb/tree/88d66161acbb6628f2716e56f352ed1a59213ac4/skills/token-economics), path `skills/token-economics/SKILL.md`, source version 1.2.2. This is later than the catalog commit checked in `skills/_shared/skill-dependencies.json` (`custom_catalog.later_ports`).
- **Why ported:** Threadlight needs the token levers behind cost per correctly completed business task (diet, deferred tool loading, cache-friendly prefixes, reasoning and output budgets, compaction, service tiers, model router fee economics) for its two runtimes. The official `azure@azure-skills` plugin at the pinned tag does not ship them; the evidence is recorded in `skills/_shared/skill-dependencies.json`.
- **Changes at port:** reduced to a Threadlight reference (no skill frontmatter, README.md with a Threadlight-owned banner); measurement scripts (`measure_tool_search.py`, `measure_router.py`) and demo case files were **not** ported, because they make paid live calls and `threadlight-router-bench` `workload` already measures router arms; added the runtime applicability table for the MAF and Copilot SDK hosted agents from official docs (2026-12-10); router figures re-pointed to `threadlight-router-bench/scripts/prices.py`; sibling-skill references rewritten to Threadlight skills.

## Licence of the source

MIT License

Copyright (c) 2026 AI Global Black Belts — Microsoft

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
