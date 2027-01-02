# RagLeap Core Roadmap

This roadmap tracks the honest, current state of RagLeap Core and its libraries (it began as the open-core extraction) — what exists, what's in progress, and what's planned.

## Phase 1 — Foundation ✅ Complete

- [x] Public repository created
- [x] README, LICENSE, initial project structure
- [x] CONTRIBUTING.md
- [x] CODE_OF_CONDUCT.md
- [x] Issue and PR templates

## Phase 2 — Core Extraction ✅ Complete

RagLeap's production RAG engine originally lived inside a larger private Django application. This phase extracted a clean, standalone version and verified it works end-to-end, including on a genuinely fresh clone.

- [x] Identify and consolidate the core retrieval/orchestration logic (removed duplicate/legacy implementations)
- [x] Remove dependencies on private billing, multi-tenancy, and licensing code
- [x] Rewrite as a standalone module with its own minimal configuration
- [x] Vector storage and retrieval via PostgreSQL + pgvector
- [x] FastAPI web layer (`/upload`, `/chat` endpoints)
- [x] Full app Docker container (app + db via `docker compose up --build`)
- [x] Fresh-clone test — verified working from a clean `git clone` with no manual patches
- [x] Document ingestion beyond plain `.txt` (PDF, DOCX) — verified on fresh clone

## Phase 3 — Standalone Deployment Polish ✅ Complete

- [x] Working `docker compose up --build` with no external dependencies
- [x] Bring-your-own-API-key support for generation across 20 providers (OpenAI, Anthropic, Mistral, Groq, and more; updated 2026-11-14: this said 19) — Gemini and Groq verified live end-to-end; embeddings remain Gemini-only by design (dimension constraints)
- [x] Input validation and improved error handling (file size limits, empty-input guards, question length limits, DB rollback/cleanup on ingestion failure)
- [x] Final Quickstart accuracy pass
- [x] Troubleshooting documentation for common Docker networking issues

## Phase 4 — Channels, Knowledge Graph & Integrations ✅ Complete

- [x] WhatsApp channel adapter (Twilio + Gupshup), single-tenant
- [x] Telegram channel adapter
- [x] Discord channel adapter
- [x] Voice channel — Twilio Media Streams, WebSocket server, real-time STT/TTS
- [x] Knowledge Graph (Neo4j) — entity extraction and graph-boosted retrieval alongside vector search
- [x] Language detection across all channels (~55 languages via langdetect)
- [x] Database/CRM/API integrations: MySQL, PostgreSQL, MongoDB, REST API, Salesforce, HubSpot, Shopify, Google Sheets, Stripe
- [x] Hybrid search (dense + sparse via Reciprocal Rank Fusion)
- [x] Streaming responses
- [x] Provider fallback chain
- [x] Real token usage reporting + context-size budget trimming
- [ ] Web chat widget (planned, not built; updated 2026-11-14: this was marked done, but the README says it is not built yet)
- [x] AI Employees runtime — single-tenant, BYOK role-based agents: 46 default roles (updated 2026-11-14: this said 9), business profile (owner-filled + auto-learned), pgvector-backed learned memory (`core/employees/`). Wired into `core/chat.py` and the `/chat`/`/chat/stream` API routes via #133.
- [x] n8n workflow automation — single-tenant webhook triggers (`core/workflows.py`), wired into whatsapp/telegram/discord channel adapters. Voice channel not yet wired (different protocol shape). See #141.

## Phase 5 — Community (in progress)

- [ ] Public launch (Hacker News / Product Hunt)
- [x] Open contributions with labeled good-first-issues — 8+ issues labeled (help wanted / good first issue across #24-29, #134, #135), with a real external contributor actively working #134
- [ ] Community Discord
- [ ] Plugin/extension system for custom document loaders or AI providers
## Phase 6 — `ragleap-rag` hardening (in progress)

`ragleap-rag` (the standalone PyPI library, `packages/ragleap-rag/`) went from v0.6.3 to v0.15.0 across this and prior sessions (updated 2026-11-14: this said v0.12.2): Cost-First RAG, embedding provider expansion, structured/JSON output, query rewriting (contextual/HyDE/multi-query), removal of all hardcoded model defaults, and six vector backends (pgvector, FAISS, Pinecone, Weaviate, Qdrant, Milvus). This phase covers what's left before a confident v1.0.

- [x] `SECURITY.md` — vulnerability disclosure process (refreshed in v0.13.1, #1276)
- [ ] Dependency SBOM (`cyclonedx-bom` output) for supply-chain transparency
- [ ] CodeQL + Dependabot enabled in CI, with status badges in the README
- [ ] Real, measured benchmarks (ingestion throughput, query latency, cost per query) — run against real infrastructure and published as actually-measured numbers, not projected/estimated ones. No benchmark ships until it's been run for real; this project's whole differentiator is verified claims over marketing claims, and that standard applies here too.
- [ ] Migration guide from LangChain/LlamaIndex — real, runnable code comparisons, not just a features table
- [ ] Live verification of `PineconeBackend`, `WeaviateBackend`, `QdrantBackend`, `MilvusBackend` against real accounts (currently code-complete, verified against each SDK's actual installed source, but not run against a live service - see `packages/ragleap-rag/CHANGELOG.md` for the honest status of each)
- [ ] Embedding provider live verification: `mistral`, `together`, `cohere`, `voyage` are code-complete but not live-tested against real accounts (only `gemini`/`openai`/`ollama` are)

**Explicitly not planned for `ragleap-rag` itself**, consistent with its scope as a focused RAG library rather than a general orchestration framework: agent/tool-calling frameworks, multi-step orchestration, channel integrations (WhatsApp/Telegram/Discord/Voice - these already exist and work today in this repo's `channels/` directory, just not bundled into the `ragleap-rag` package specifically), and anything requiring a fundamentally different testing/release cadence than a retrieval library. If any of these get built as genuinely separate packages in the future, they'll be scoped and evaluated on their own merits when there's real capacity to build and verify them properly - not speculatively listed here as commitments.


## Phase 7 — `ragleap-graph` hardening (in progress)

`ragleap-graph` (the standalone PyPI library, `packages/ragleap-graph/`) went from v0.1.0 to v0.11.0 across this and prior sessions (updated 2026-11-14: this said v0.9.0): LLM-based entity/relation extraction, entity deduplication, hybrid vector+graph retrieval, per-document contribution tracking (idempotent re-upserts), lineage lookup (`find_lineage()`), per-user data isolation (`user_id=`, with a `backfill_user_id_defaults()` migration for pre-upgrade installs), Postgres-backed audit logging, schema migrations, cross-chunk relation extraction, and ontology cross-validation. 108 tests, 92 passing without live credentials, 16 skipped (counted at v0.9.0; updated 2026-11-14: not re-counted for v0.11.0).

- [x] Core graph indexing, regex + LLM entity extraction, co-occurrence graphs
- [x] Typed relation extraction (`RELATES_AS` edges), hybrid `GraphRetriever`
- [x] Entity type support and enforcement (`entity_types=`)
- [x] Per-document idempotency for `CONTAINS`/`CO_OCCURS_WITH`/`RELATES_AS` (fixed real weight-doubling and stale-edge bugs)
- [x] `find_lineage()` — per-document contribution lookup, previously unreachable via any public method
- [x] `user_id=` for per-user data isolation across `upsert_document()` and all read methods, plus `backfill_user_id_defaults()` migration
- [x] Audit logging (Postgres-backed, `database_url=`, writes+reads) — shipped v0.6.6, [#151](https://github.com/ragleap/ragleap-core/issues/151) closed (found already implemented during a documentation-claims audit, the issue description had drifted stale)
- [x] Ontology cross-validation between relation types and entity types — shipped v0.9.0, see [#152](https://github.com/ragleap/ragleap-core/issues/152)
- [ ] Eval framework (graph-RAG vs vector-RAG accuracy) — new engineering, still needs domain-expert-authored labeled test cases, see [#153](https://github.com/ragleap/ragleap-core/issues/153)
- [x] Cross-chunk relation extraction — shipped v0.8.0, see [#154](https://github.com/ragleap/ragleap-core/issues/154)
- [x] Deterministic community detection (Louvain), opt-in in retrieval — shipped v0.10.0
- [x] Opt-in temporal relation edges, plus a tenant-isolation fix in three queries — shipped v0.11.0

Also open: rotating a previously-exposed `GEMINI_API_KEY` ([#155](https://github.com/ragleap/ragleap-core/issues/155)), deciding how the now-shipped `ragleap-voice` package should relate to the existing `channels/voice/` code ([#156](https://github.com/ragleap/ragleap-core/issues/156), [decision proposal](docs/voice-layer-boundary.md)), and confirming the `/simple/` PyPI proxy serves real package data ([#157](https://github.com/ragleap/ragleap-core/issues/157)).

## Phase 8 — Ecosystem expansion (planned)

The longer-term package roadmap beyond `ragleap-rag` and `ragleap-graph`. Some packages in this phase have shipped (marked [x] below); the rest have not — statuses below are honest planning labels, not commitments with dates. The canonical, most-current version of this list lives in the [wiki Roadmap](https://github.com/ragleap/ragleap-core/wiki/Roadmap); this section mirrors it for repo-local visibility.

- [x] `ragleap-vectorstores` — SHIPPED v0.7.1. Pluggable vector backends beyond what already ships inside `ragleap-rag` core (6 backends today) — Chroma, LanceDB, Redis (RediSearch/Redis Stack), Upstash Vector, and OpenSearch
- [x] `ragleap-tools` — SHIPPED (v0.7.0, 2026-11-29; adapters for the providers' current tool formats and `strict_schema()` since v0.7.0, `GovernedToolkit` and `Toolkit.prepare`/`run` since v0.6.0, 2026-11-21, `@tool` and `Toolkit` since v0.5.0). A `@tool` decorator and a safe-dispatch `Toolkit`, a `GovernedToolkit` with per-tenant tool allowlists, rate limits and approval hooks (the host establishes the tenant scope; nothing is authenticated), stateless tools, sandboxed file ops, document search, web and GitHub search, and image description, all BYOK, with a response-size cap and a hard total deadline on every network provider (code execution, HTTP fetch and business-system connectors deliberately deferred to their own security-focused design passes); v0.7.0 adds `Tool.to_openai_responses_schema`, `to_gemini_tool_schema`, a keyword-only `strict` on `to_openai_schema` and `to_anthropic_schema`, Anthropic `input_examples` and `strict_schema()` (separate transforms for the OpenAI and Anthropic strict modes; unsupported keywords are refused), with the older adapters' default output unchanged (318 cases compared), 617 tests (616 and 1 skipped without ragleap-security) and 60 of 60 deliberate breaks caught; not verified: that OpenAI, Gemini or Anthropic accept the new shapes or the `strict_schema` output in a live request (no provider was contacted), use in a real host application
- [x] `ragleap-integrations` — SHIPPED v0.5.1: MCP client over Streamable HTTP (owner-configured allowlist) and, since 0.4.0, a UTCP client for `http` manuals (connect_utcp: exact allowlist and approved origins; 0.5.0 adds owner-listed static query parameters (allowed_query) and one accepted auth shape; tested against fakes and a local TLS server; discovery live-checked on 2026-11-07 against Unified.to's public manual, where 0.4.0 could offer none of the 20 tools tried because they declare auth, and again on 2026-11-12 with the published 0.5.0 wheel and no token, where all 20 tried were skipped only because no token is configured; no tool call verified against a real UTCP server; no other auth blocks, OAuth or multi-tenant hub yet), with multi-tenant use for MCP since 0.3.0 (McpHub: per-tenant tokens, allowlists, approval, rate limits and audit; live-checked on a mock auth server, 2026-10-26 and 2026-10-27), connect() and approval and audit governance (live-checked on 2026-10-25 against Google Cloud's Pub/Sub MCP endpoint: connect(), annotation parsing and the approval flags; the approve hook and the call events are tested against fake servers only); 0.5.1 is a security patch of the public-address check (not tested on a real NAT64 network). Curated native connectors and channel integrations are NOT built yet; connectors need a read-only audit and a design pass first
- [x] `ragleap-agents` — SHIPPED (v0.8.2, 2026-12-28; agent fingerprint since v0.8.1; fixed-plan mode since v0.8.0; skills since v0.7.0, 2026-12-01; tenant scope since v0.5.1, 2026-11-14; sub-agents since v0.5.0, 2026-10-21): a small act-observe agent loop over `ragleap-tools` Tool objects with human-in-the-loop approval gates, and a delegate tool for sub-agents (depth 1, a budget, no outbound actions by default); since 0.5.1, runs and approvals can be tied to a tenant scope, which fixes a cross-tenant approval gap found in 0.5.0; v0.6.0 adds opt-in nested approvals: an approval a sub-agent needs appears at the top-level run, and a rejection lists what a child had already done (those effects are not undone); 289 tests, 64 of 64 deliberate breaks caught; not verified: a real model provider, Windows and macOS; v0.7.0 adds optional skills (Agent Skills format): a catalog is trusted only if signed with your key, unsigned skills are fenced advice that taint the run, and a skill can only narrow tools and never approves anything; 458 tests; not verified: skills with a real model, Windows and macOS; v0.8.2 (PyPI, 2026-12-28) adds `AgentChangedError`, a subclass of `ResumeError`, when `resume()` refuses a run because the agent changed; 557 tests and 290 of 290 deliberate breaks caught; v0.8.1 (PyPI, 2026-12-21) adds an agent fingerprint: a run that paused for approval can only be resumed by an agent with the same configuration. A run paused by 0.8.0 or older is not checked, and a swapped model or changed tool code is not detected; 556 tests and 289 of 289 deliberate breaks caught; v0.8.0 (PyPI, 2026-12-05) adds an optional fixed-plan mode, `Policy(mode="plan")`: the model writes the whole plan before it has seen any tool result; the plan is checked as a whole (at most `max_steps` steps with a hard cap of 8, every tool exists and its arguments fit the schema, no repeated step, at most 8 KiB; one bad step refuses the whole plan and nothing runs); arguments are literal (a step cannot use another step's result); the plan can be approved once (`plan_approval=True`); the taint rule and per-tool approvals still apply to each step, a failed step stops the run, and there is no re-planning. Off by default, so 0.7.0 behaviour is unchanged. 517 tests; 63 deliberate breaks of the plan code were caught, and the 64 older and 125 skills ones again (VPS, Python 3.10.12); after publishing, the PyPI files matched the tag, the 517 tests passed against the installed wheel, and an attack check on the published wheel refused a plan with an unknown tool as a whole, kept an injected tool result from running a send, ran nothing while a plan awaited approval, gave another tenant the same error as an unknown run, and refused a plan edited while waiting for approval. not verified: plan mode with a real model (a real model may write poor plans), Windows and macOS. does not defend: prompt injection in the request itself; wrong or harmful literal arguments (approval shows them, a person has to read them). (updated 2026-12-05) (updated 2026-12-01) (updated 2026-11-24) (updated 2026-11-14: this line was unchecked and marked "(AFTER)")
- [x] `ragleap-flows` — SHIPPED (v0.2.2, 2026-12-30; in v0.2.2 a changed agent is recognised by `AgentChangedError` instead of the error text (needs `ragleap-agents` 0.8.2 or later), and `deadline_seconds` must now be finite (use `None` for no deadline), 290 tests and 189 of 189 deliberate breaks caught; v0.2.1, 2026-12-25; changed-agent refusal keeps the flow paused since v0.2.1; v0.2.0, 2026-12-07; AgentStep since v0.2.0; v0.1.1, 2026-11-26; first release v0.1.0, 2026-11-25): multi-tenant flows as plain JSON data (no code, no eval, no string interpolation) with `tool`, `approval` and `branch` steps and pause and resume. Every run belongs to a `ragleap_security.Scope`; a wrong scope, an unknown run id and a damaged saved state give the same `ResumeError("unknown run")`; run ids are 128-bit random tokens; resume uses an atomic claim; a taint rule forces approval for `outbound` steps after `external` steps; the audit log holds no text and fails closed. Hard limits: 100 steps, 256 KiB flow file, 64 KiB input and step output, 1 MiB state, 300 s deadline checked between steps. Tool steps run through a `ragleap-tools` `Toolkit` or a `dispatch(scope, name, arguments)` function such as a `GovernedToolkit` call. 160 tests (VPS Python 3.10.12; sandbox 3.12 and 3.10); 72 of 72 deliberate breaks caught; after publishing 0.1.1, the PyPI files matched the tag, the 160 tests passed against the installed wheel, and a tenant that tried to resume another tenant's paused run got `unknown run` (memory and SQLite stores) without any tool running. Not verified: a real model or tool provider, Windows and macOS, network file systems, any independent security review. Does not defend: who the caller is (the host passes the scope), tools that read another tenant's data by themselves, the identity of the approver, steps that are marked `external` dishonestly, a crash while a run is executing (not recovered), saved state is not encrypted, and one shared store file shows every tenant. Not in 0.1.x: `AgentStep`, a visual editor, parallel branches. Update 2026-11-26: 0.1.1 adds 7 tests and a README section for governed dispatch with the real `GovernedToolkit` from ragleap-tools 0.6.0 (the run's exact scope reaches the dispatcher; a tenant's allowlist, the owner's approval hook and a per-tenant rate limit apply to flow tool steps); no code change. Update 2026-12-07: 0.2.0 (PyPI, 2026-12-07) adds the `agent` step type (design #1698): a step runs a `ragleap-agents` `Agent` for the run's exact scope. The instruction is literal text and data travels separately, marked untrusted; nothing is cut silently (a task longer than the agent's `text_cap` fails, data is at most 16 KiB); taint travels through the agent, so later `outbound` steps need approval; a branch may read an agent's answer only if the step declares `choices` and the answer matches one exactly; an agent that needs approval pauses the flow in its own approval shape (tool, taint-forced, plan and nested approvals); another tenant's agent, an unknown agent and a failing lookup look the same, and a flow state that points at another tenant's agent run gets `unknown run` without that run being resumed; the audit log has names and counts only. Needs `ragleap-agents>=0.8.0`; flows without agent steps are unchanged. 264 tests (VPS Python 3.10.12; sandbox 3.12 and 3.10); 176 of 176 deliberate breaks caught; after publishing, the PyPI files matched the tag, the 264 tests passed against the installed wheel, and an attack check on the published wheel refused a task taken from data, a branch on free agent text and an oversize task, accepted only exact `choices`, gave another tenant `unknown run` for a paused flow and for a flow state edited to point at their agent run (that run stayed waiting), and forced approval for a tainted flow's outbound agent tool. Not verified: agent steps with a real model (whether real models answer `choices` exactly), Windows and macOS. Does not defend: a steered agent can still write a wrong answer or choose a wrong choice (taint forces approval before an outbound action, it does not make an answer right); a tool result that is not marked `external`; an agent whose tools or policy changed while a run was paused (from ragleap-agents 0.8.1 the agent itself refuses such a resume, and from ragleap-flows 0.2.1 the flow then stays paused and says so); the worst-case run time is the flow deadline plus one agent deadline. Not in 0.2.0: parallel branches, the debate pattern, loops, re-running a failed agent step. Update 2026-12-25: 0.2.1 (PyPI, 2026-12-25; design #2228) keeps a flow paused when ragleap-agents 0.8.1 refuses a resume because the agent changed: the flow run is put back as it was paused, the owner gets ResumeError("the agent changed since the run was paused") (another tenant, an unknown run and a damaged state still get unknown run), and restoring the old agent lets the same run resume; before, the flow was closed and the caller got unknown run. Needs ragleap-agents>=0.8.1. 278 tests (VPS Python 3.10.12; sandbox 3.12 and 3.10; lowest dependency versions); 191 of 191 deliberate breaks caught; after publishing, the PyPI files matched the tag and the 278 tests passed against the installed wheel. Not verified: a real model provider, Windows and macOS. Does not defend: the case is recognised by the exact text of the agents error (a test pins it); a crash between the claim and the restore leaves the run running; a swapped model or changed tool code.
- [x] `ragleap-trace` — SHIPPED (v0.1.0): the tracing part of the old `ragleap-observability` item. Dependency-free spans and exporters, plus an adapter for ragleap-rag's hooks that records only allow-listed counts, never query or answer text or file names (tested against a real RagLeap with Postgres; no retention or rotation yet; not independently audited)
- [ ] Hallucination detection and a full LLM-as-judge evaluation framework (DECISION NEEDED; name to be decided, because `ragleap-observability` is taken by the shipped infrastructure package) — new engineering, not extraction, since nothing like the eval-framework half exists internally today
- [ ] `ragleap-ops` (ONGOING) — Docker/K8s templates, Helm charts, CI/CD, IaC; grows alongside every phase above rather than shipping as one release
- [ ] UDP support in the DevOps libraries (PLANNED, not started; needed only when a UDP service is added, and none exists today): `ragleap-ansible`'s opt-in firewall opens TCP ports only (`ragleap_base_firewall_allow_tcp`, `ufw allow N/tcp`), and the `ragleap-ops` NetworkPolicies cover TCP ingress only (Postgres 5432, Neo4j 7687 and 7474) with no egress rules. Planned order: a UDP port option in the Ansible firewall role, UDP-aware NetworkPolicy ports, and a check that DNS (UDP and TCP 53) stays allowed if an egress policy is ever added. Each step needs its own break proofs before it counts as done. Nothing here is built or verified yet
- [ ] Platform support in the DevOps libraries (PLANNED; the current state, tested or not, is in [docs/platform-support.md](docs/platform-support.md)): Debian support in `ragleap-ansible` (the roles already use `apt`, so the work is mostly tests), then the RHEL family (`dnf` and `firewalld` tasks, tested on Rocky Linux and AlmaLinux 9 as RHEL-compatible stand-ins, plus Fedora and Amazon Linux 2023), and a supported k3s version in the Velero drill. Real-host proof beyond GitHub-hosted Ubuntu runners needs infrastructure that does not exist yet. Each step needs its own break proofs before it counts as done. Nothing here is built or verified yet
- [ ] Example pipelines for other CI systems (PLANNED, not started): tested example pipelines for Jenkins and GitLab CI that run the DevOps libraries, next to the GitHub Actions workflows used today. The plan is to run the Jenkins examples in a Jenkins container in CI so they are proven and not only documented. Deploying or managing Jenkins itself is out of scope. Nothing here is built or verified yet
- [ ] `ragleap-studio` (LATER) — visual low-code builder UI
- [x] `ragleap-memory` — SHIPPED (v0.5.0, 2026-12-27, alpha; 0.4.0 on 2026-12-13; 0.3.1 on 2026-11-12; first release v0.1.0, 2026-10-24). Durable, tenant-scoped long-term memory in one SQLite file: FTS5 keyword search, typed entries with trust labels (new entries default to untrusted), supersede, forget, export, erase (removes the text from the file), optional audit log. Needs `ragleap-security`. Version 0.5.0 adds a review queue, so what an agent proposes becomes memory only after a person approves it, and two agent tools (`memory_search`, `memory_propose`; install with `ragleap-memory[tools]`) (design #2393). Version 0.4.0 adds consolidation (`consolidate`, `restore`): groups of old entries of one scope become one summary entry, written by a summarizer function that you provide (no provider code in the library). A dry run is the default, a per-tenant daily token cap is counted before the call, a summary never has more trust than its sources, entries with an expiry date are left out, and `forget` does not reach a summary. Version 0.3.1 adds encrypted export and import of a memory file (a key, a key ring or a passphrase, through `ragleap-security`; it protects the file, not the database). Version 0.3.0 adds optional vector and hybrid search over vectors from your own embedder function (no provider code in the library). Version 0.2.0 added a token budget on search (`max_tokens`), usage counters and per-tenant quotas, `ShardedStore` (one file per tenant) and download/upload of a memory as a file. Not verified: speed beyond one benchmark run on one machine, Windows and macOS, big-endian machines, any real embedding provider, any real summarizer, several processes writing one file, retrieval quality (no benchmark yet), multilingual precision. Consolidation shipped in 0.4.0 (design #1766); a dedicated `ragleap-agents` adapter is not built (issue #900); the 0.5.0 tools work with `ragleap-agents`.
- [x] `ragleap-security` — SHIPPED (v0.4.0, 2026-11-27, alpha; first release v0.1.0, 2026-10-23). Small, auditable security primitives: immutable tenant scopes, a hash-chained audit log (tamper-evident, not tamper-proof), secrets that do not print themselves plus a heuristic redactor, hard input limits, key rotation with optional AES-256-GCM encryption, rate limits, and file-integrity checks. Standard library only (encryption needs the optional cryptography extra). Version 0.3.0 adds an optional `net` module for outbound HTTP (GET and HEAD only; per-tenant host allowlist that denies by default; public-address checks on every lookup and redirect; size and time limits). Not verified: real internet traffic with a real certificate, IPv6-only networks, Windows and macOS. Version 0.4.0 adds an optional `canary` module: tripwire tokens bound to a tenant scope that detect and trace a leak (they never prevent copying); a scan reports own hits and foreign hits without revealing the other tenant, and lookalikes are rejected by a MAC. Not verified: a real model provider. No independent security review yet; more modules are planned (issue #899).
- [x] `ragleap-optimizer` — SHIPPED (v0.1.1, 2026-11-16, alpha; first release v0.1.0, 2026-11-05). A measure-first layer that reduces the token use of LLM requests: a per-step report of what changed and whether information was lost; exact repeated-context removal, minifying, a stable prefix, bounded tool-output trimming (lossy, and it says so); a scope-keyed exact cache with fair per-tenant eviction and size limits (0.1.1); retries and fallback; and an evaluation harness that compares quality before and after. No token-saving figure has been measured. Planned (issue #1164): a rule router and cascades, compression and a semantic cache (off by default), framework adapters. No independent security review yet.
- [x] `ragleap-voice` — SHIPPED (v0.3.6, 2026-11-08, pre-alpha; first release v0.0.1). Local-first speech tooling: a model manifest with lock files and verified downloads, `transcribe()` and `synthesize()` with a Whisper large-v3 engine and an Indic Parler-TTS engine. Every model is unverified and none is a default; real phone audio is not measured. It is separate from the Twilio-based voice channel in this repo.
- [x] `ragleap-physical` — SHIPPED (v0.0.5, 2026-11-08, pre-alpha, simulation only). A bridge between AI agents and open-source simulators: the AI proposes, a named person approves the exact change, and the limits are checked again before it is applied. Nothing controls real hardware, and it is not a safety certification.
- [ ] `ragleap-phone` — PLANNED: phone calls without Twilio ([#814](https://github.com/ragleap/ragleap-core/issues/814)). Only the adapter interfaces (`Adapter`, `Call`, `Capabilities`, `Event`) are merged on main, with no backend, no calls and no release.
- [ ] `ragleap-intelligence` (VISION / EARLY DISCUSSION ONLY) — see below

### Vision: AI Employee Twins (concept, not yet designed or built)

**The idea, in the terms it was proposed:** a Twin is tied to the *role*, not the *person*. It doesn't replace an employee — it makes them faster by holding project context, workflow knowledge, and role-specific expertise that would otherwise live only in one person's head. When someone leaves, the Twin doesn't leave with them — it becomes the trainer for whoever takes over the role, so continuity doesn't depend on a handover meeting that may or may not happen well. The stated boundary conditions, carried over unchanged from earlier discussion: **office-systems-only** (no personal-device access), **consent-based**, and **company-owned data**.

**Honest status: this is a concept, not a design.** Nothing here is scoped, nothing is built, and nothing has a version target. Before any code exists, the real open questions need real answers — not marketing language:

- **Consent mechanics** — who consents (the employee? the employer on their behalf?), to what specifically, and how is it revoked if someone changes their mind mid-employment?
- **What "role-tied" means technically** — does the Twin's learned knowledge cleanly separate from anything personal to the individual who was in the role, or does that separation turn out to be harder than it sounds once real usage data is involved?
- **Retention when a role changes hands** — what carries forward automatically vs. what requires an explicit handover step; what happens to a Twin's accumulated context if a role is eliminated entirely.
- **"Office systems only" as an actual technical boundary** — what specifically does this include and exclude, and how is that boundary enforced in code rather than just stated as a policy.
- **Labor-law and workplace-monitoring implications**, which vary by jurisdiction and are genuinely outside the scope of an engineering decision alone.

This section exists so the vision is written down honestly — ambitious, but explicitly unscoped — rather than either hidden or overclaimed. Anyone interested in helping shape the actual design (not just the code) is welcome to open a Discussion; the scoping pass above needs to happen before any implementation work starts.

## Vision: Vertical AI Employees (healthcare, financial, legal)

Contributors have asked about domain-specific AI Employee roles —
things like a healthcare intake assistant, a financial advisory agent,
or a legal intake bot — with real auto-triggering behavior through the
Autonomous Loop (see Phase B above), not just Q&A.

This is a genuinely different risk category from something like a
Slack connector: a wrong auto-triggered action in these domains
carries real regulatory, financial, or legal-liability weight. So this
is being sequenced deliberately:

1. Land a structural, code-level guardrail first (`SENSITIVE_DOMAIN_ROLES`
   in `core/employees/defaults.py`) — any role type marked sensitive-domain
   has its Autonomous Loop mode locked to `semi` or `off`, regardless of
   what the workspace's general autonomy settings say.
2. Write the open compliance-boundary questions down honestly (below),
   rather than pretending they're already answered.
3. Validate the overall pattern on one lower-stakes example role (support
   or scheduling suggested) before opening healthcare/financial/legal
   templates to contributors.
4. Only then invite wide contribution on actual vertical role templates.

**Update:** `SENSITIVE_DOMAIN_ROLES` is no longer an empty set — 7 roles
(legal_intake, healthcare_intake, insurance_agent, compliance_officer,
veterinary_intake, tax_preparation_intake, immigration_intake) have
since shipped with the structural guardrail from step 1 above (forced
`semi`/`off` autonomy mode) and per-role compliance memory seeds. This
section's text below predates that and is kept as-is rather than quietly
edited, because whether the open questions below were actually worked
through before these roles shipped is not confirmed anywhere in this
repo's history as of this update - flagging that honestly rather than
either claiming they were resolved or pretending the roles don't exist.

Open questions that need real, confirmed answers - status of each as of
this update: unconfirmed, not "already handled":

- **Data handling boundaries** — how do we validate that a role's data
  access actually stays within a defined boundary (e.g. a healthcare
  intake role only touching intake-relevant fields), rather than just
  trusting the system prompt to behave?
- **Regulatory scope** — which jurisdictions' rules (HIPAA-like, financial
  advisory licensing, legal-practice rules) apply, and how does a
  self-hosted, contributor-built role avoid inadvertently practicing a
  regulated profession?
- **Escalation and human-in-the-loop guarantees** — beyond the Autonomous
  Loop's existing approval protocol, what additional guarantees does a
  sensitive-domain role need before an action executes?
- **Liability and disclosure** — what should a self-hosted operator be
  told about the risk they're taking on by enabling one of these roles?

This section exists so the vision is written down honestly — real
interest, real risk, explicitly unscoped until the guardrail and the
questions above are actually addressed. Anyone interested in helping
shape this is welcome to open a Discussion.

## Planned for RagLeap Core: hosted and multi-tenant operation (not built, no dates)

The project now plans one ragleap-core that also covers these, instead of a separate commercial product. None of it is built, and there are no dates. Note: this repo *does* include single-tenant WhatsApp/Telegram/Discord/Voice channel adapters (see Phase 4 above) — the items below are what is still missing on top of them, not duplicates of what's already open:

- Multi-tenant channel routing (this repo's channel adapters are single-tenant, one configuration per deployment)
- Multi-tenant AI Employees orchestration — per-workspace seeding at scale (single-tenant AI Employees runtime is open in this repo, see Phase 4)
- Manager AI (executive-assistant layer with cross-channel reach) — the assistant persona itself is a real candidate to open eventually, but it's entangled with locked features (analytics, team permissions, database connections) that were planned for the hosted product, which is now planned inside ragleap-core; needs its own scoping pass before any code starts, not committed to a timeline yet
- Persistent memory that spans sessions and channels as a hosted service (cross-channel routing and the hosted memory layer). The open-source `ragleap-memory` library is memory you run yourself; it does not route across channels
- Multi-tenant n8n workflow routing (per-workspace) and Voice channel coverage (single-tenant text-channel automation is open in this repo, see Phase 4)
- Multi-tenant billing and subscription management
- Observability & hallucination detection dashboard
- Managed hosting, support, and SLAs

Note (2026-10-24): `ragleap-security` and `ragleap-memory` give tenant scoping as an isolation guarantee inside a library you run yourself. Hosted multi-tenant operation (routing, billing, managed hosting, SLAs) is not built and has no date. The plan is to bring multi-tenant use and hosting into ragleap-core rather than keep a separate commercial product. Both libraries state their limits in `docs/threat-model.md`.

Update (2026-11-24): the SaaS product was officially retired on 2026-11-19. Multi-tenant support is now a core feature of the open-source libraries (tenant scopes, per-tenant limits and audit in `ragleap-security`, `ragleap-memory`, `ragleap-agents` and `ragleap-optimizer`), not something held back for a commercial product. The note of 2026-10-24 above is left as written. None of the hosted items listed in this section is built and none has a date.

---

This roadmap will be updated as work progresses. Contributions and feedback are welcome via [Issues](https://github.com/ragleap/ragleap-core/issues) and [Discussions](https://github.com/ragleap/ragleap-core/discussions).
