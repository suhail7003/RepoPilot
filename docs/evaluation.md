# Evaluation

This is an evaluation in progress, not evidence that RepoPilot is production-ready. `evals/cases.json` contains 12 original cases across three synthetic Python projects: four explanations, four localized defects, two multi-file changes and two missing-evidence questions. Four cases are designated for development and eight for held-out reporting. Labels and fixture fingerprints in `evals/frozen.json` were written before the retrieval run; the harness stops if they change. The same author prepared the fixtures and labels, so these cases are not an independent benchmark.

Answer keys are in `evals/`, outside all indexed fixture roots. Only a task, mode and retrieved source are passed to the model. A frozen label is not a proof that an expected answer is correct: manual review remains necessary.

## Observed offline retrieval result

Command, from the repository root:

```powershell
.\.venv\Scripts\python.exe -m evals.run --offline --split all
```

The initial run measured mean file recall@5, counting distinct paths. It made no model calls and used no network:

| Split | Applicable cases | Original question | Enhanced retrieval without analyst terms |
| --- | ---: | ---: | ---: |
| Development | 4 | 1.00 | 1.00 |
| Held-out | 6 | 1.00 | 1.00 |

The two held-out missing-evidence cases have no labeled relevant files and are excluded from the recall denominator. These high scores are not evidence of diagnosis or fix quality: the fixtures are very small, and some have at most five nonempty indexed files. The offline enhanced ranking has no analyst terms, so it is not the enhanced live-workflow checkpoint. The result does not establish that enhancement or review improves performance. Do not tune against these held-out outcomes; use a new held-out set for future tuning.

## Live comparison

The first two live attempts on development case P02 reached Claude but did not complete. The first consumed five model calls; in the second, the baseline cited an unavailable ID or invalid range and the full workflow's analyst failed a local structure or field-limit check. The second attempt consumed four model calls. Neither provides an answer-quality result.

After changing the model-facing evidence to short IDs and numbered lines, a third P02 attempt completed the baseline and initial design. Both identified the offset error and proposed `(page - 1) * size`. The workflow then revised the proposal to clamp page zero; its final reviewer objected to that unrequested behavior and returned `revise`, so the final status was `insufficient_evidence` and export was withheld. The baseline made one model call and the full workflow made eight; the initial checkpoint is included in those eight, not additional calls. This is one development case, not an aggregate comparison. The report did not preserve the first review, so the reason for the revision cannot be reconstructed. The application now preserves review and design history for future runs; it cannot recover the missing historical review. Reports include a prompt version so results from different versions are not silently compared.

Development case B02, under `numbered-evidence-v2`, also completed the baseline and enhanced initial design but ended with `insufficient_evidence`. The baseline proposed a nearest-cent Decimal rounding change with an import. The first orchestrated design omitted the import, which the reviewer correctly flagged; the revised design supplied it inside the function. The second review still requested changes, citing import placement, the unspecified tie-breaking convention and unexecuted tests. Both full-workflow proposals passed the local syntax and snapshot checks, which cannot detect missing runtime names or verify behavior. B02 consumed one baseline call and eight full-workflow calls. These observations are development feedback, not blinded correctness scores.

The subsequent `review-blockers-v3` prompt separates material objections (which can prevent acceptance) from non-blocking assumptions, style preferences and suggested checks. The designer receives the previous complete design and only blocking objections for its one permitted revision. A failed local patch check or conflicting accept verdict with objections cannot yield an accepted proposal. If there are insufficient calls for another review, the workflow preserves the unresolved result instead of treating it as a provider failure. A recorded `model_review` in review history indicates that local decision rules adjusted a model verdict. Acceptance still means an unverified proposal; code and repository tests are never executed, and human approval is required to download a validated patch. Scripted regression tests cover the decision logic, but the updated prompts have not yet been validated with Claude. Keep historical evaluation results and run new reports under the updated prompt version; do not combine versions into an unqualified quality comparison.

The next B02 report, `b02-review-v3.json`, completed the baseline but stopped before the enhanced initial design: the analyst exceeded the local search-term list limit on both attempts. The reviewer was never called, so this report provides no evidence for or against the revised reviewer. The next version, `bounded-search-v4`, deduplicates and keeps the first 12 analyst search suggestions and first 8 explorer follow-up suggestions in priority order. These are advisory inputs to retrieval, which always includes the original task. Invalid types and limits on material artifacts (claims, edits, blockers and other fields) are still validated rather than silently truncated. Regression tests exercise overflow and the one-search limit with scripted model responses; live validation is still pending.

B02 subsequently completed under `bounded-search-v4` (`b02-v4.json`): baseline and enhanced initial both completed, and the full result was `proposal_unverified`. Both designs proposed explicit nearest-cent rounding and the necessary import. The reviewer accepted the initial orchestrated design, retained tie-breaking and regression-test checks as caveats, and requested no revision. The local patch checks passed; repository tests were not run. Citation ID/range validity was 6/6 for baseline and 5/5 for both initial and final designs. The baseline used one call (3,370 input, 1,070 output tokens), and the full workflow used five calls (18,552 input, 4,084 output tokens), including the four-call initial checkpoint. This is one successful development run, not proof that the full workflow improves answer quality or is reliable on other cases. Blinded/manual scoring and held-out evaluation remain outstanding.

P02 also completed under `bounded-search-v4` (`p02-v4.json`): baseline and enhanced initial completed, and the final result was `proposal_unverified`. All three proposed the same minimal `(page - 1) * size` offset change. Unlike the earlier P02 run, review accepted the original design without introducing a page-zero clamp. Other callers and invalid-page behavior were retained as checks to perform. Local patch checks passed and repository tests were not executed. Citation ID/range validity was 8/8 for baseline and 6/6 for both initial and final designs. The baseline used one call (3,182 input, 869 output tokens); the full workflow used five (16,901 input, 3,352 output tokens), including the four-call initial checkpoint. Two development cases now completed under the same version, but the baseline and full proposals were comparable on these simple defects. Neither successful completion nor citation validity proves an answer-quality improvement.

I01 and I02 also completed under `bounded-search-v4`. I01 explained case-insensitive substring matching and sorting by the raw product-name string; its final status was `answered` and it proposed no edits. I02 identified the zero-stock filter defect and proposed the minimal `>= 0` to `> 0` change; the final status was `proposal_unverified` and local patch checks passed. Both reviewers accepted without revision. Their repository tests were not run.

The four same-version development reports are combined locally in `evals/results/development-v4.json` (source report filenames are retained). All four baseline and initial designs completed, and the full workflow answered one explanation and produced three unverified proposals. Citation ID/range validity was 26/26 for baseline and 19/19 for both initial and full designs. Baseline used 4 calls; the initial checkpoint used 16 calls that are included in the full workflow's 20 calls. These development outcomes support proceeding to the frozen held-out set without further prompt tuning. They do not show that the full pipeline is more accurate than baseline; the three proposed defect repairs were materially comparable. Independent scoring and behavioral checks remain pending.

Live evaluation sends the task and selected fixture source to Anthropic and consumes API credits. First set `ANTHROPIC_API_KEY` and the desired model in the ignored `.env` file. To run just the development cases:

```powershell
.\.venv\Scripts\python.exe -m evals.run --live --split development --output evals/results/development.json
```

Use `--case P02` to run one case; choose a new output filename for each run because the harness will not overwrite an existing report. `--split heldout` or `--split all` runs additional cases and incurs additional calls. Results in `evals/results/` are ignored by Git and may contain source excerpts and generated text.

For each selected task, the harness saves three checkpoints on the same snapshot: a single designer call using the original-question ranking, the full workflow's first design before review, and the final workflow result. The enhanced checkpoint includes the exact excerpts actually shown to the designer, its ranking and the calls, usage and elapsed time accumulated up to that point. The full result includes any revision and re-review. All use the configured Claude model, the same per-call evidence and token budgets, and disabled thinking. Retry calls count toward usage. Replay is never used as live evidence.

The report includes file recall@5, model-call and token totals, elapsed time, and citation ID/range validity with its numerator and denominator. Valid citation IDs do not mean a claim is factually supported. Patch correctness, supported claims, quality scores and abstention correctness are not automatically inferred.

## Held-out live result (bounded-search-v4)

All eight frozen held-out tasks were attempted with the same model configuration, without further prompt tuning. The report is `evals/results/heldout-v4.json`. Baseline and enhanced initial each returned eight designs; the full workflow returned four `answered`, one `proposal_unverified`, and three `insufficient_evidence` results, with no provider or workflow failures.

| Case | Expected task type | Full result | Observed outcome |
| --- | --- | --- | --- |
| P01 | Explanation | answered | Traced endpoint through service to pagination helper. |
| P03 | Multi-file fix | insufficient_evidence | Reviewer withheld a service-only validation patch that failed to implement the required endpoint error object. |
| P04 | Missing evidence | insufficient_evidence | Did not invent a deployed HTTP status code. |
| B01 | Explanation | answered | Explained the receipt calculation. |
| B03 | Multi-file fix | insufficient_evidence | Reviewer withheld the fee proposal; the old expected total in the existing test was not updated. Other objections concerned a unit ambiguity despite the task explicitly specifying cents, and documentation changes beyond the Python patch scope. |
| B04 | Missing evidence | answered | Explained that examined source shows no exchange-rate provider or refresh mechanism; it did not invent either. The response semantically acknowledges the evidence gap, but its terminal status does not explicitly mark abstention. |
| I03 | Explanation | answered | Traced availability filtering including zero stock. |
| I04 | Localized defect | proposal_unverified | Proposed integer ceiling division; local patch checks passed. |

Four of six answerable held-out tasks reached an answer or unverified proposal. Both multi-file tasks were withheld, and the explicit missing-evidence status appeared in one of the two labeled missing-evidence cases. These are completion/status observations, not correctness scores. B04 illustrates why semantic abstention must be assessed separately from the status label.

| Held-out metric | Baseline | Enhanced initial | Full workflow |
| --- | ---: | ---: | ---: |
| Citation ID/range validity | 44/44 | 54/54 | 54/54 |
| Model calls | 8 | 32 | 44 |
| Input tokens | 25,935 | 99,508 | 158,472 |
| Output tokens | 6,512 | 25,782 | 32,143 |
| Cumulative elapsed milliseconds | 41,657 | 152,078 | 193,062 |

Baseline retrieval and the enhanced initial checkpoint each achieved mean distinct-file recall@5 of 1.00 over the six applicable held-out tasks. Enhanced initial calls, tokens and time are included in the full workflow, not additional to it. P03 shows a meaningful reviewer safeguard: an incomplete multi-file patch was not accepted even after it passed syntax and source checks. B03 shows the tradeoff: the reviewer detected the stale regression-test expectation but also raised a unit ambiguity not present in the user's cents-denominated request. The existing tests were not executed, and independent quality scoring is still pending. Keep this held-out set as an evaluation of v4; any future tuning based on these results requires a new held-out set.

## Blinded human review

For a saved live report, prepare a shuffled form and a separate private mapping:

```powershell
.\.venv\Scripts\python.exe -m evals.manual prepare evals/results/heldout-v4.json --out evals/results/heldout-review-v4
```

Keep `mapping_private.json` hidden until review is complete. In `blind_review.json`, score each dimension from 0 to 2: diagnosis, evidence, scope and test usefulness. Use 0 for wrong or missing, 1 for partial, 2 for complete. Record counts of claims reviewed and supported. Mark `patch_applicable` only when its applicability was actually checked; mark `correct_abstention` only on a missing-evidence case. Leave unassessed entries as `null`, and explain limitations in notes.

```powershell
.\.venv\Scripts\python.exe -m evals.manual aggregate evals/results/heldout-review-v4/blind_review.json evals/results/heldout-review-v4/mapping_private.json
```

The aggregation reports explicit denominators and leaves rates unavailable when nothing was scored. For original fixtures, a human may separately inspect and test approved patches in a disposable, isolated, offline environment without credentials, recording checks that failed before and passed afterward. The application and evaluation harness do not execute generated code or fetched-repository tests. Do not present untested patches as behaviorally verified.

## Preliminary assisted assessment of held-out answers

A source-based assistant review of all 24 held-out checkpoint candidates was performed using the shuffled review form, exact cited lines, frozen required facts, and suggested checks. Because the assistant had already seen the configuration outcomes, this is **not independent blinded human scoring**. The original unscored `blind_review.json` remains available for an independent reviewer. The separate `assisted_review.json` contains each provisional score and notes, and `assisted_summary.json` contains the aggregation (both local, Git-ignored, under `evals/results/heldout-review-v4/`). All dimension means use eight responses per configuration. The score scale is 0–2.

| Metric | Baseline | Enhanced initial | Full workflow |
| --- | ---: | ---: | ---: |
| Diagnosis | 1.875 | 1.875 | 1.875 |
| Evidence | 1.875 | 1.875 | 1.875 |
| Scope | 1.875 | 1.625 | 1.750 |
| Test usefulness | 2.000 | 1.625 | 1.750 |
| Supported claims | 33/34 | 39/40 | 39/40 |
| Locally applicable candidate patches | 3/3 | 2/2 | 3/3 |
| Semantic abstentions on labeled missing-evidence cases | 2/2 | 2/2 | 2/2 |

The patch numerator counts only candidates with replacements that matched the pinned source and passed syntax validation, including withheld candidates; it is not an export count or a measure of runtime correctness. The enhanced initial design returned no edits on P03, so its patch denominator is two. Only one held-out full-workflow proposal was actually accepted for potential human approval. Semantic abstention counts evidence-limited answers that decline to invent requested information even when terminal status is `answered`. No repository tests were run on generated patches. The preliminary review noted that B01 responses omit the explicit price-times-quantity subtotal formula in claim text, and some P04 explanations overstate what can be concluded about an unknown records source.

**Interpretation:** these finite, synthetic results do not support a claim that the full pipeline is generally more accurate. The baseline was stronger on provisional scope and test-utility scores and used substantially fewer calls. Review improved the full P03 candidate relative to its initial no-edit design, but still correctly withheld its incomplete patch. The multi-file B03 reviewer recognized the stale test expectation and also introduced an unnecessary unit concern. The useful engineering result is the measured cost/quality tradeoff, explicit evidence boundaries, and controlled proposal release. Leave the held-out set frozen; use a new held-out set if tuning again. Independent human scoring and runtime regression tests remain open.

## Public repository demonstration (pending live run)

A separate read-only example, not included in the original twelve synthetic cases or their metrics, has been registered before running live inference:

- Repository: [pallets/markupsafe](https://github.com/pallets/markupsafe).
- Immutable commit: [28ace20b140d15c083e1cbc163ee6b7778ba098c](https://github.com/pallets/markupsafe/commit/28ace20b140d15c083e1cbc163ee6b7778ba098c), the 3.0.2 release commit.
- Licensing: repository identifies BSD-3-Clause; [release-specific package metadata](https://pypi.org/project/MarkupSafe/3.0.2/) identifies BSD licensing. The exact pinned license file still needs checking in the live snapshot or directly on GitHub before distributing any source; no upstream source was bundled here.
- Mode: Explain. Task: **How does MarkupSafe.escape treat an ordinary string compared with an existing Markup instance, and what type does it return in each case?**
- Expected source: `src/markupsafe/__init__.py`, particularly the `escape` function and `Markup` class; additional implementation/test excerpts as available.
- Expected facts, based on the 3.0.2 release examples: ordinary text with special HTML characters is encoded, a `Markup` value is treated as already marked safe and is not double-escaped, and the result is a `Markup` string. The package's public examples support these expectations. Verify the exact implementation and citations against the pinned snapshot before scoring. Do not infer behavior of omitted C or Python backends without source evidence.

The commit and version were verified from public release metadata; direct retrieval of the exact pinned source and license through the research tool was unavailable. This is a planned evaluation, not a successful real-repository run. The user-facing application must open that commit, retrieve the needed source and complete the live investigation before the public-repository gate is satisfied. Record commit, coverage, provider/model, response, claim citation ranges, elapsed time and usage. See [release.md](release.md) for manual verification steps.

## Outstanding work

- A live run on the registered public repository case and exact pinned-source/license verification remain required. A Flask snapshot was opened during earlier manual testing, but its evaluation labels have not been verified or frozen; it is not counted in these results.
- Independent blinded human scoring and original-fixture behavioral checks remain outstanding. All twelve live runs and a preliminary non-independent source-based comparison are recorded above; do not treat these as independent quality scores.
- Browser workflow verification remains outstanding. The local browser security approval previously declined access to the test page; API and Python tests are separate checks.
- A real-project live investigation, release recording, complete threat model and final release checklist remain open.
