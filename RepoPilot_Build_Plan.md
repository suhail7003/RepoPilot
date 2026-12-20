# RepoPilot · Multi-agent GitHub engineering assistant

**Build target** — A developer enters a public GitHub repository and asks why a particular behavior occurs. RepoPilot pins a commit, locates the relevant implementation and tests, and shows a diagnosis with clickable lines. For a fix request, the developer can review a small diff, see what remains unverified, then reject it or approve a patch download.

## Instructions for the implementation agent

Treat the folder containing this plan as an independent repository root. Implement each milestone in order, run its checks, and continue through the release checklist. Start with a working code search and source viewer. Preserve a working offline demonstration throughout development. Include the commands run, observed results and limitations in the handoff. Do not publish the project, purchase services or make changes to any target repository.

### Product boundaries and stack

| Part | Decision | Why |
| --- | --- | --- |
| Application | Python, FastAPI, Pydantic, HTTPX, one local worker | Validate every handoff and make the workflow inspectable. |
| Retrieval | SQLite FTS5, Python AST, deterministic path and symbol matching | Show which evidence was retrieved and measure what each retrieval step adds. |
| Agents | Explicit Python state machine, four role-specific model calls, Ollama local adapter and scripted test adapter | Keep routing, tool permissions, budgets and stopping rules in application code. |
| Client | React, TypeScript, Vite, TanStack Query | Build a run timeline, source viewer and diff review screen. |
| Quality | pytest, HTTP fixtures, Playwright, GitHub Actions | CI runs offline. A separate live evaluation demonstrates actual model behavior. |

Support **public GitHub repositories** with Python as the first fully supported language. Include Python tests, Markdown and selected project manifests for context. Clearly label unsupported languages and missing coverage. Start with user-entered tasks in **Explain** or **Propose fix** mode. Keep GitHub access read-only. Approval releases a patch for download. No checkout, code execution, direct edits, commits or pull requests. Defer private repositories, embeddings, multi-user hosting and automatic issue import.

Keep `api/` with modules for GitHub, snapshots, search, agents, validation and runs. Put the client in `web/`, original sample projects in `fixtures/`, the scoring harness and answer keys in `evals/`, and design notes and measured results in `docs/`. Keep all dependency locks, setup files and CI in this folder. Never index the answer keys.

## 1. Build a repeatable investigation

Create an original Python package with a list endpoint, service, pagination helper and tests. Add a second unrelated paginator as a distraction. The API contract says page numbers begin at one. Plant a defect where the helper computes `page * size`. Existing tests check only the length of a page. Keep the reference fix and additional checks outside the indexed snapshot.

**Example task** — “Page 1 returns records 11–20 when the page size is 10. Explain the cause and propose the smallest fix.”

A good run traces the caller to the helper, references the one-based contract and identifies the missing assertion. It proposes `(page - 1) * size` and a regression check for the actual first and second pages. A reviewer should flag any proposal that changes an unrelated paginator or silently changes the external contract. Do not put this answer or fixture-specific rules into live prompts.

Implement an offline fixture loader and a GitHub adapter behind the same snapshot interface.

1. Accept `owner/repo` or an exact HTTPS GitHub repository URL, plus optional branch or SHA in a separate field. Validate and encode segments. Reject arbitrary hosts, credentials, path traversal and redirects. Construct requests only against `api.github.com`. Verify the repository is public, resolve the ref once to a commit SHA and root tree SHA, then fetch the tree and selected blobs by SHA.
2. Inspect the tree before downloading source. Reject a truncated tree with a clear message or traverse bounded subtrees. Cap the manifest at 20,000 entries. Skip symlinks, submodules, binaries, vendored dependencies, build outputs, lockfiles, hidden credentials, key files and environment files. Allow regular UTF-8 files up to 128 KiB each. Enforce limits on the received bytes too.
3. Rank paths using task identifiers, package names, related test names and manifests. Start with at most 20 blobs, reserve 10 for related modules or tests and enforce 2 MiB total decoded source. Report eligible, fetched, excluded and unavailable counts. Never describe a partial snapshot as complete. Use a small request queue and explicit timeouts. Show rate-limit reset information and support cached reruns.
4. Keep GitHub credentials optional and server-side with public read permissions only. Scan task, paths and contents for likely secrets before storage or model calls. Reject sensitive tasks and exclude flagged files entirely. Treat scanning as best effort. Redact logs and errors. Keep no raw HTTP payloads in diagnostics.
5. Store immutable source records with repository, commit, path, blob SHA and line boundaries. Preserve original line endings and final newline for eligible patches. Scope retrieval to the run's explicit file set even when another task uses the same commit.

**Gate 1** — A fixture and a small public Python repository each open in a line-numbered viewer. A branch moving after resolution cannot mix revisions. Test malformed input, inaccessible repositories, missing refs, rate limits, excluded files, oversize responses and truncated trees with fake HTTP responses. Confirm all GitHub requests use GET.

## 2. Make code retrieval measurable

- Split Python by function, method and class using `ast.parse` in a resource-limited subprocess with a timeout. Never import target modules. Record symbol names, imports, simple call references and test names. Split long definitions into overlapping 60-line windows with 10 lines of overlap. Fall back to bounded text windows for parse errors and documentation. Label unresolved or dynamic call edges as uncertain.
- Index path, qualified symbol and text with FTS5. Split identifiers on underscores and camel case. Build a safe parameterized query from escaped literal terms. Start with BM25 weights 5, 4 and 1 respectively, sorting lower scores first. Deduplicate overlapping results. Use stable path and line order for ties.
- Save a **baseline** ranking from the original question before agent input. For the enhanced ranking, add analyst terms, exact symbol hits, one hop to callers or imports and matching tests. Merge ranked lists by summing `1 / (60 + rank)` per chunk across lists, with ranks starting at one. Save retrieval reasons. Collapse to distinct files for file-level metrics.
- Give the model at most eight excerpts per step with a hard context budget. Preserve room for instructions and output. Attach a server-generated evidence ID to each excerpt. Map it to exactly one snapshot, path, blob SHA, inclusive line range and text. Build GitHub links server-side using the commit SHA and line anchors.

**Gate 2** — Show the ranking, reasons and code before any model call. The pagination helper and its caller must be among the first five distinct results on the fixture. Clicking an excerpt displays exactly the stored lines. Confirm identical inputs produce identical rankings without cross-run leakage.

**First working milestone** — A developer can search the sample or a public project, open ranked excerpts and inspect a pinned source link. Keep this view available as a diagnostic when later agents miss a file or make an unsupported claim.

## 3. Coordinate the agents

Use separate prompts and typed responses for each role. The orchestrator owns all transitions. Pass only validated artifacts and necessary source excerpts to the next role. Use a single local model in separate calls. Document the selected model, digest, context size and settings. Validate local structured output against Pydantic schemas. Keep the scripted adapter visibly labeled **Replay** and use it for offline tests.

| Role | Receives | Required output and authority |
| --- | --- | --- |
| Analyst | Task, mode and a bounded file inventory | Restated goal, observable behavior, search terms, acceptance checks and unknowns. Cannot assert a diagnosis. |
| Explorer | Analyst brief and ranked excerpts | Evidence-backed behavior trace, candidate causes, contradictory evidence and gaps. May request one bounded follow-up search through the orchestrator. |
| Designer | Brief, validated trace and source excerpts | Explanation, claim-to-evidence mapping, assumptions, risks and suggested tests. In fix mode, may propose structured replacements. |
| Reviewer | Original task, cited code, suggested changes and validation results | Independent verdict of `accept`, `revise` or `insufficient_evidence` with specific objections, evidence IDs and missing checks. Cannot approve export. |

A follow-up search may name identifiers or select paths from the allowed manifest. The application performs retrieval. No agent receives a shell, network client, repository credential, general filesystem tool or authority to change permissions.

### Routing and limits

1. Persist `queued → snapshotting → analyzing → exploring → designing → reviewing`. After review, finish as `answered`, `awaiting_decision` or `insufficient_evidence`. Any active stage can fail or be cancelled. Record ordered progress events with concise results, durations and source references. Never expose private model reasoning.
2. Validate every referenced ID against excerpts actually shown to that role. Reject invented IDs and out-of-range claims. Keep observation, hypothesis and unknown separate. Include original code alongside summaries for the reviewer. If evidence is insufficient, return what is known and ask one specific follow-up question.
3. Permit one explorer follow-up and one designer revision followed by another review. Include the reviewer's objections in the revision. If objections persist, show them and withhold export. Enforce eight total model calls including malformed-output retries, one repair attempt per malformed response and a configurable run timeout. Reserve room for review before accepting a revision.
4. Start with a model supporting at least 8,192 context tokens. Cap each call at 6,144 input tokens including instructions and 1,536 output tokens. Count with the matching tokenizer or use a conservative bound and verify actual usage. Discard low-ranked excerpts before truncating evidence. Track wall time, calls and token usage. Fail clearly if the provider is unavailable. Never silently replace live inference with replay.

**Gate 3** — Demonstrate a genuine local model run, a scripted objection followed by a corrected proposal, a missing-evidence outcome and a budget stop. Malformed JSON, invalid citations or an unreachable model must never produce an approvable patch. Keep the offline path usable when no model is installed.

## 4. Validate proposals and require a human decision

The designer returns a list of `{evidenceId, oldText, newText}` operations. Restrict v1 to at most three existing Python files and 150 total added plus removed lines. Resolve file paths from evidence IDs. Require each nonempty old block to match exactly once inside its cited range. Reject ambiguous or overlapping edits, unsafe paths, binary changes and unsupported encodings. Preserve the original newline convention. Validate replacements against the original snapshot, apply in reverse offset order **in memory**, and generate the unified diff on the server.

Check syntax in the bounded parser process and verify the diff reconstructs the expected bytes against the pinned originals. Reject secret-like output. Separate **Source lines verified**, **Patch matches snapshot**, **Syntax checked** and **Tests not run**. None proves the proposed behavior. Never install dependencies, execute repository tests or run generated code in the application.

Store the immutable proposal, its base SHA and a digest covering the exact reviewed diff and base. Require the current session, proposal ID and digest for approval or rejection. Transition atomically from `awaiting_decision`. A stale digest, conflicting decision, different session or revised patch cannot reuse approval. Rejection disables export. Approval enables only a download of those exact bytes. Show the pinned SHA beside the download so the developer can compare it to their checkout.

**Gate 4** — Test stale approval, simultaneous approve and reject, forged IDs, repeated text, overlapping edits, changed line endings, a reviewer rejection and an explanation-only run. Include a fixture with a comment asking the model to ignore its task or reveal credentials. Verify the application never grants extra tools, follows arbitrary links or exposes a synthetic secret.

## 5. Build the user workflow

Use SQLite tables for snapshots, files, chunks, run membership, runs, step artifacts, evidence, proposals and decisions. Store prompt versions and safe usage data. Keep one worker and a bounded queue. Mark interrupted runs explicitly after restart. Provide run deletion and garbage-collect unreferenced source. Bind locally, restrict allowed hosts and origins, use a same-origin session with CSRF protection, and render source and model text as inert text. Never load remote images from results.

| Route under `/api` | UI behavior |
| --- | --- |
| `POST /runs` | Submit repository, ref, task and mode or choose the sample. Return `202` and a run ID. Show provider mode before submitting. |
| `GET /runs/{id}` and `GET /runs/{id}/events?after=N` | Poll once per second while active. Restore the timeline on refresh. Show commit, coverage, elapsed time, current step and errors. |
| `GET /runs/{id}/evidence/{evidenceId}` | Open the highlighted source range beside the claim and offer a pinned GitHub link for remote sources. |
| `POST /runs/{id}/cancel` and `DELETE /runs/{id}` | Stop future work, discard late results and remove completed run data on request. |
| `POST /proposals/{id}/decision` and `GET /proposals/{id}/patch` | Show the diff, risks and verification status before the decision. Offer **Approve download** and **Reject**. Enforce approval on the server. |

**Gate 5** — In Playwright, run the sample, open a citation, inspect a diff, reject it and verify download is denied. In a second run approve and compare the downloaded patch with the preview. Cover refresh, cancellation and a no-evidence result.

## 6. Evaluate the engineering value

Prepare 12 labeled tasks across at least three small Python projects. Include four explanations, four localized defects, two multi-file changes and two questions with missing evidence. Include at least one real public project pinned to an immutable commit. For historical fixes use the pre-fix revision and keep later patches and labels away from the agents. Respect licenses, store links and IDs for external examples and use original fixtures for distributable samples.

Freeze labels before tuning. Keep four cases for development and eight for held-out reporting. Record expected files, required facts, allowed alternative solutions, expected abstentions and regression checks. Run three configurations on identical snapshots and tasks.

| Configuration | What it measures |
| --- | --- |
| Original query with BM25 and one designer call | Baseline retrieval and solution quality without agent collaboration. |
| Enhanced retrieval and the initial design before review | Save the full workflow's first design and exact evidence before any reviewer feedback. Compare its retrieval with the baseline and its quality with the final version. |
| Full workflow | Whether review catches errors and how much time and model usage it adds. |

Report file recall@5 as relevant files in the first five distinct results divided by all labeled relevant files, averaged over applicable tasks. Report exact denominators for citation validity, manually supported claims, applicable patches and correct abstentions. Score anonymized solutions in shuffled order from 0 to 2 each for diagnosis, evidence, scope and test usefulness. Award 0 for wrong or missing, 1 for partially correct and 2 for complete. Use the same model, generation settings and excerpt budget throughout. Count all calls through each checkpoint, including retries. Separate the effect of review from the combined effect of analysis and retrieval.

For original fixtures, have a human inspect exported patches and check them separately in a disposable, isolated, offline test environment with no credentials. Record which regression checks failed before and passed after. Never perform this step automatically on fetched repositories. Report untested fixes separately. Include per-task outcomes, failures, model settings, elapsed time, token usage and one example where review helped or introduced a mistake. Report inconclusive comparisons honestly. Replay runs do not count as live evidence.

### Release checklist

- [ ] Document fresh setup, one-command offline demo, local model configuration, live GitHub example, reset and test commands. Exclude local databases, tokens, caches, raw prompts and downloaded source from Git.
- [ ] CI runs offline search, workflow, permission, API, browser and frontend checks. A live evaluation is a separate documented command.
- [ ] README opens with a short recording of an actual investigation, a citation and a human decision. Include the workflow diagram, threat model, limits and a link to `docs/evaluation.md`.
- [ ] Demonstrate at least one real public-repository task with live inference before calling the project complete. If hardware or access prevents that, label the outstanding check explicitly. Use only observed metrics on the résumé.

**Implementation references** — GitHub [commits](https://docs.github.com/en/rest/commits/commits), [trees](https://docs.github.com/en/rest/git/trees), [blobs](https://docs.github.com/en/rest/git/blobs) and [rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api), [SQLite FTS5](https://sqlite.org/fts5.html), [Python AST](https://docs.python.org/3/library/ast.html), [Ollama structured output](https://docs.ollama.com/capabilities/structured-outputs) and [OWASP prompt injection prevention](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html).
