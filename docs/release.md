# Release readiness

RepoPilot is an experimental, loopback-only developer tool. This checklist distinguishes completed local/synthetic checks from independent and real-world checks. Do not describe outstanding checks as passed.

| Check | Status |
| --- | --- |
| Dependency locks and Windows setup/reset instructions | Documented |
| Offline sample, retrieval, permission checks, patch validation and run persistence | Covered by backend tests |
| React production build | Local build verified |
| Synthetic Claude evaluation on frozen 4/8 split | Completed (v4; results in [evaluation.md](evaluation.md)) |
| Source-based held-out rubric assessment | Preliminary assistant review; independent scoring pending |
| Runtime regression tests of original-fixture generated candidates | Pending; no target code executed |
| Playwright browser workflow | Scripted test available, actual local browser verification pending |
| GitHub Actions offline workflow | Defined; remote CI execution not confirmed |
| Live public repository investigation and source citation inspection | Pending user-run example below |
| Live human patch decision, download and short recording | Pending |
| Windows parser process memory/CPU limits | Unsupported; documented gap |

## Start the local app

From the RepoPilot root, after installing locked dependencies and building the frontend (see README):

```powershell
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. Never bind this prototype to a public interface. The user controls live API calls; each may incur usage charges.

## Manual public-repository check

1. Uncheck the offline sample option. Enter `pallets/markupsafe` as the public repository, and `28ace20b140d15c083e1cbc163ee6b7778ba098c` as the branch or commit.
2. Enter: `How does MarkupSafe.escape treat an ordinary string compared with an existing Markup instance, and what type does it return in each case?`
3. Open the snapshot (or start the run in the React viewer); ensure the reported commit matches the full SHA. Inspect coverage, locate the relevant Python source, and verify the upstream license. If relevant source is not fetched, report partial coverage instead of assuming the result is correct.
4. Configure Claude API and Explain mode, then run the investigation. Check the returned status, specific claims, and cited file/line ranges against the snapshot. Save the model, usage, elapsed time and result; avoid sharing credentials. The answer key is recorded in evaluation.md, separate from all indexed source.

## Human approval walkthrough (offline sample)

1. Select the offline pagination sample, Replay, and Propose fix. Start the run, open a citation, and inspect the exact pinned patch and its verification flags.
2. Reject the proposal. Confirm no patch download is available. Reload the page and check the stored decision remains rejected.
3. Start a second Replay run, inspect the diff, then approve only if it matches the shown proposal. Download and compare the patch to the displayed diff. Refresh and check the same-session record.
4. Try cancelling a run and deleting a finished run; ensure the app reports each action and that deleted run data is no longer available. Record any failures. Record or screenshot the successful run and decision for the README (do not capture browser secrets).

The scripted Playwright suite covers additional checks. A browser permission was previously declined for the local test page; remote/automated browser verification must remain pending unless the user explicitly authorizes it. The above walkthrough is for the user to perform manually.

## Reset local run history

Prefer deleting individual finished runs from the app. To reset **all** run history, stop the server first and rename the project-local `.repopilot` folder to a backup name (this also removes any live session history from the next launch). Restart to initialize a clean database. Keep the old folder only if you need it; it contains retrieved source and outputs. This does not remove `.env` or installed dependencies. Do not commit either folder or evaluation output files.

## Review before publishing

- Confirm the repository contains source, original fixtures, docs, and dependency locks only; no `.env`, tokens, local databases, model logs, dependency folders, or fetched source.
- Push the project only when you choose to; check CI on GitHub after publishing.
- Run the manual approval and public-repository checks above, and link a genuine screen recording rather than representing a scripted replay as actual AI output.
- Keep any later tuning against these held-out tasks separate from a fresh evaluation set.
- Present the measured comparison honestly: the costlier full workflow did not establish an accuracy advantage over the baseline. No claims of production readiness or security guarantees.
