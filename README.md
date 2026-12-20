# RepoPilot

RepoPilot provides read-only snapshots, a searchable line-numbered viewer, and an experimental four-role investigation workflow. Python source is split into symbols in a separate parser process; SQLite FTS ranks excerpts against the original question, and an enhanced ranking adds symbol and possible caller/import matches. These relationships are approximate. GitHub snapshots are bounded and may omit relevant files; secret scanning is best effort. Unsupported languages are omitted. The application does not modify or execute repository code.

[Evaluation results](docs/evaluation.md) include 12 completed synthetic live evaluation runs (4 development, 8 held-out), one explanation and three accepted patch candidates on development tasks, and four answers, one unverified proposal and three withheld results on held-out tasks. The preliminary source-based review does not establish improved accuracy over the baseline. RepoPilot remains a local prototype; [security boundaries](docs/security.md) and the [release checklist](docs/release.md) describe the outstanding checks.

```mermaid
flowchart TD
    A[Task] --> B[Pinned snapshot]
    B --> C[Evidence retrieval]
    C --> D[Agent review]
    D --> E[Human patch decision]
```

## Quick start: already installed

In PowerShell, from the project root:

```powershell
cd "D:\PROJECTS HDD\Resume\RepoPilot"
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Keep the terminal open while using the app; press `Ctrl+C` to stop it. The server serves the built React interface when `web/client/dist` exists. If it is missing, build the frontend as described below.

## Try the offline flow

1. Select **New investigation** and leave **Use offline pagination sample** checked.
2. Set **Provider** to **Replay — scripted sample** and **Mode** to **Propose fix**. Leave the sample pagination question in place.
3. Click **Run investigation**. Once it finishes, read the findings in **Overview** and open a citation to inspect it in **Source**.
4. Open the **Patch** tab or select **Review proposed patch**. Review the displayed changes and note that repository tests have not run.
5. Choose **Reject** to confirm download is disabled, or **Approve download** to enable downloading the displayed patch. The app does not apply it. A decision cannot be changed, so start a new investigation to try the other option.
6. Use **Activity** to inspect progress, or reopen a saved investigation from the sidebar in the same browser session.

Replay is a scripted demonstration, runs without Claude credits, and supports the offline sample only. For an explanation without a patch, choose **Explain** instead.

## Try a live public repository

1. Configure `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` in the ignored `.env` file, as described below.
2. Select **New investigation**, uncheck **Use offline pagination sample**, and enter a public repository as `owner/repo`. A branch or commit is optional.
3. Describe the question, select **Claude API**, choose **Explain** or **Propose fix**, and click **Run investigation**.
4. Check the snapshot coverage and inspect the citations in **Source**. For fix mode, review the **Patch** tab if a proposal is available. Some investigations may return insufficient evidence instead of a patch.

Live investigations send the task, file inventory and selected source excerpts to Anthropic and may incur API charges. The live public-repository and browser approval/download flows are still awaiting end-to-end verification.

## Setup (Windows PowerShell)

Run from this directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. The sample works without network once dependencies are installed. Stop with Ctrl+C. An optional `GITHUB_TOKEN` environment variable can increase GitHub's rate limit; use a public-read-only token and never commit it. No token is needed for the sample.

The server includes a basic offline-capable viewer. To build the React client, install Node.js and run `npm ci` followed by `npm run build` in `web/client`, then restart the server. The server serves the built client when available, otherwise it serves the basic viewer. The Playwright tests in `web/client` have been updated for the redesigned interface but require browser verification. After building, run `npx playwright install chromium` and `npm run test:e2e` from `web/client`; they use scripted Replay and start a temporary local server.

## Investigations

Choose **Replay** to run a scripted demonstration on the offline sample. Replay is not live inference and does not demonstrate model quality.

For a live run, open the `.env` file in the project root and put your key after `ANTHROPIC_API_KEY=`. The default model is Claude Haiku 5.5 (`claude-haiku-5-5`). The `.env` file is ignored by Git; never share or commit it. If needed, copy `.env.example` to `.env` to recreate it. Environment variables with the same names take precedence over the file. Then start the server:

```powershell
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Choose **Claude API** in the viewer. The task, inventory and selected source excerpts are sent to Anthropic and API charges may apply. The workflow uses separate analyst, explorer, designer and reviewer calls; verifies citations against excerpts shown to each role; allows at most one follow-up search and revision; limits calls to eight; counts input tokens with Anthropic's token-counting endpoint; caps input at 6,144 tokens and output at 1,536 tokens per call; and defaults to a 120-second run deadline. Thinking is disabled to reserve the output budget for the response. No shell, network or file tools are exposed to models. An unreachable model never silently switches to Replay.

The reviewer separates material blockers from non-blocking assumptions, style suggestions and checks to perform before use. A revision receives the previous complete proposal and material objections. A failed local patch check or unresolved blocking issue prevents proposal acceptance; suggested tests are not executed.

In **Propose fix** mode, an accepted suggestion is checked against cited source ranges, syntax-checked, and converted to a server-generated diff. Review the exact diff, risks and pinned base before choosing **Approve download** or **Reject**. Approval enables only the displayed patch download; the app never applies it. Validation does not prove the change works: repository tests are never run. Approval is bound to the session and the exact patch, and a decision cannot be changed. Replay's patch is scripted for the sample. Live Claude inference was evaluated on the synthetic fixtures; a complete live public-repository and browser approval/download walkthrough remains unverified.

The patch is generated against the pinned source and preserves its line endings. Git configuration can still convert line endings when applying a patch; check your checkout and Git settings before applying it. The download is only available in the session that approved it.

Run tests with `.\.venv\Scripts\python.exe -m pytest tests`. The sample contains a deliberate defect. Its answer key lives in `evals/`, outside the sample snapshot.

The app is an early local-only prototype. Paths are ranked heuristically, with ten slots reserved for related modules or tests; relevant source can still be missed. Runs, retrieved source, events and decisions are stored in `.repopilot/data.db` (ignored by Git). Delete a finished run in the app to remove its source and proposal. A single worker handles a bounded queue; after a server restart, queued and active runs are marked interrupted. Cancellation stops future work and discards an in-flight model response when it arrives, but cannot immediately stop an HTTP request already sent to the provider. The browser session must be retained to reopen a run. Parsing has a timeout; on systems supporting Python's `resource` module it also has CPU and memory limits. Windows does not currently apply those additional process limits. The Claude model ID is configured explicitly; a provider model digest is not available here. See the build plan for remaining gates and milestones.

## Remove the project's Python packages

Stop the server and any processes using the virtual environment, then run in PowerShell:

```powershell
Remove-Item -LiteralPath 'D:\PROJECTS HDD\Resume\RepoPilot\.venv' -Recurse -Force
```

This deletes the isolated environment and the packages installed in it, while keeping the project source, your Python installation, and packages installed elsewhere. Recreate it using the setup instructions above.

To remove the frontend packages as well, run:

```powershell
Remove-Item -LiteralPath 'D:\PROJECTS HDD\Resume\RepoPilot\web\client\node_modules' -Recurse -Force
```

This keeps Node.js, the frontend source, and the package lockfile. The separately downloaded Playwright browser cache is managed by Playwright and is not removed by these commands.
