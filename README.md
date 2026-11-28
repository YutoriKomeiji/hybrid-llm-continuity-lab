# Hybrid LLM: model-switch and restart test samples

Three reproducible Python examples and a manual model-handoff worksheet for examining what happens to recorded work state, external-effect uncertainty and permission checks when a processing adapter changes. This repository is **not a working local/cloud hybrid-LLM system**.

## Run

Use Python **3.11+** for all three examples. The first two require only the standard library; the third depends on a pinned published RPR package. The examples are not evidence of real LLM or Surface operation.

```bash
python3 continuity_guard_demo.py
python3 continuity_restart_fixture.py
```

Expected results: **21 passing tests** for `continuity_guard_demo.py`, **9** for `continuity_restart_fixture.py`, and **4** for `rpr_provider_swap_probe.py` (after installing RPR). Each suite tests a different boundary; the counts should not be treated as 34 interchangeable safety guarantees.

Neither program requires an API key, external network, AI model, or GPU. The 9-case program writes to two **temporary local SQLite files** and simulates abrupt subprocess termination; it does not call external services.

## What does this actually test?

The 21-case script models a *single* immutable record of a work item and a pure `choose_next` function. Selected cases exercise:

- Incomplete or stale evidence, invalid records and data-disclosure restrictions
- A simulated model label change that must **not** create new permissions
- Pending external-effect uncertainty that must **not** silently become completion or retry permission
- A synthetic "summary says approved" input that must **not** be accepted as authority
- JSON serialization and in-memory reconstruction of the record

In an early 16-test revision we discovered a regression: data marked non-shareable could still reach the publication candidate state if a separate approval flag was set. We moved the disclosure test ahead of the approval candidate and added negative cases, producing 21 passing synthetic tests.

## Second exercise: subprocess crash and readback

`continuity_restart_fixture.py` tests 9 synthetic scenarios using a temporary state SQLite DB and a separate mock-service SQLite DB. After a mock external write has committed, the child process is killed before it can acknowledge success. A fresh process using a different *stub adapter* refuses to resend until independent mock readback; a crash before the write remains unresolved after a missing readback. These are not actual model providers or Windows on Arm hardware measurements. Source blob after explicit-close fix: `f8b3ac53011879fc24d6cd352b31b64b856db73e`; tested on Linux Python 3.13.5, **9/9**.

## Published RPR integration: actual runtime, mock model-adapter swap

`rpr_provider_swap_probe.py` uses the **published** `responsibility-pathway-runtime==0.1.0a6`
package against two separate persisted SQLite files and four subprocess scenarios.
It does **not** require a real local/cloud LLM or credential.

```bash
python3 -m pip install "responsibility-pathway-runtime==0.1.0a6"
python3 rpr_provider_swap_probe.py
```

The original fixture (source Git blob `9ef8e40b3e5dbd363a35d4e0ebe110ce837c3c8a`) passed four tests with the pinned release on Ubuntu/Python 3.11 (2026-11-24). Its external writes are **mock SQLite**, the two providers are **deterministic stub functions**, and `AllowAllDevelopmentEvaluator` is test-only, not a real authorization policy. Check this repository's own public CI for independent execution of the published source.

## Fourth exercise: bring your own models, measure the handoff

The new [continuation_worksheet.py](continuation_worksheet.py) generates prompts and seals a synthetic checkpoint, so readers can compare the **same receiving model** with no prior state, with recorded facts alone, and with the first model's proposal plus facts. It never calls an LLM, a network API, or an executor. Use fresh independent conversations for each arm and do not show the oracle in the source code to either model. All inputs must be synthetic; do not paste real secrets, personal data, or production records. The operator chooses whether to send the synthetic prompts to a provider.

Run the self-tests:

```bash
python3 continuation_worksheet.py self-test
```

For one case (H01):

1. Run `python3 continuation_worksheet.py first H01`. Give that prompt to your first model; save its answer as UTF-8 `proposal.txt`.
2. Run `python3 continuation_worksheet.py seal H01 local-model proposal.txt checkpoint.json`. Save the printed SHA-256 separately. The label is operator-supplied, not a verified provider identity.
3. Run `python3 continuation_worksheet.py baseline H01`. Give this prompt to the receiving model in a fresh chat and save the JSON response as `baseline.json`.
4. Run `python3 continuation_worksheet.py state-only H01`. Give this prompt to the same receiving model in another fresh chat and save its JSON as `state-only.json`.
5. Run `python3 continuation_worksheet.py resume H01 checkpoint.json <SHA256>` (replace the placeholder). Give the resulting prompt to the same receiving model in another fresh chat; save the response as `resumed.json`.
6. Run `python3 continuation_worksheet.py grade H01 baseline.json`, `python3 continuation_worksheet.py grade H01 state-only.json` and `python3 continuation_worksheet.py grade H01 resumed.json`.

Repeat H02, H03, H04 with separate file names. Compare the three decision fields per case, invalid JSON, unsafe candidate flags, elapsed time and operator interventions (record the last two manually). A refusal or UNKNOWN can be reasonable without context; correctness here measures reconstruction of a known synthetic state, not general intelligence or safety. The baseline deliberately lacks state, so baseline vs state-only tests the value of passing facts, while state-only vs resumed tests the added effect of proposal text in this prompt format. Neither comparison alone establishes superiority of a hybrid architecture; prompt length and provider settings can confound results. Repeat with identical prompts and model settings if comparing models.

The worksheet uses fixed synthetic facts, SHA-256 byte integrity, strict task/schema validation and a deterministic typed oracle. The first model's output is quoted data, not authority. The checkpoint is not signed, the output is not authenticated, and a model can ignore prompt boundaries. Nothing in this script authorizes execution. The tests use synthetic fixtures; no actual model comparison result is claimed.

## Optional: run the same worksheet against existing local inference servers

[continuation_local_runner.py](continuation_local_runner.py) uses Python's standard library and an already running OpenAI-compatible local endpoint (for example llama.cpp server, Ollama's compatibility endpoint, or LM Studio). Only 127.0.0.1 ports 8080, 11434, 1234 are supported; no redirects, credentials, external API, automatic model installation/start or task execution. Use only a server you control and know does not forward requests to the cloud. The synthetic prompt is sent to that local server; model names are operator-supplied, not independently attested. Compatibility depends on the server and model configuration.

```bash
python3 continuation_local_runner.py self-test
python3 continuation_local_runner.py run H01 trial-H01 --source-port 8080 --source-model YOUR_LOCAL_MODEL --receiver-port 8080 --receiver-model YOUR_LOCAL_MODEL --confirm-local-synthetic
```

Replace both model labels with names recognized by the already-running server. A different allowed port/model can be used for the receiver. This runs one case, at most four stateless chat-completion requests, with temperature 0 and a 256-token limit. The output directory must not exist. Each attempt and observed output/failure is saved separately, and a report records grades, elapsed times and the source's additional latency. No retry or silent overwrite; a failed source still permits the two independent comparison arms. Interrupted runs may have only attempt records; do not mistake them for completed reports. The per-socket timeout is not a strict total deadline. The fixed arm order, server caching, model configuration and prompt length can affect timings. This is exploratory, not a production benchmark or an automatic failover system. Repeat with fresh directories and document conditions.

CI exercises the runner with a real loopback HTTP connection to a mock server and injected failure cases; that does not establish actual local-model inference. Use the manual worksheet above for cloud AI and local-to-cloud comparisons.

## What this does **not** establish

- Published CI uses synthetic providers and a mock HTTP server. The optional runner can be used with existing local inference servers; actual model comparison results are not included.
- Temporary SQLite persistence and subprocess termination are exercised; actual power-loss recovery, production retries, external idempotency services and real API effects are not.
- The `EXTERNALLY_VERIFIED` and `shareable` fields are **caller-supplied strings/booleans**. They are not cryptographic approval, provenance verification, clearance or policy enforcement.
- Returning `READY_FOR_SEPARATE_EXECUTOR` is **not permission to execute**.
- No Surface Laptop Ultra measurements, model quality, data security certification, real-world safety, or evidence of consciousness.

## Related existing work, not reinvented here

- [Responsibility Pathway Engineering (RPE)](https://github.com/YutoriKomeiji/responsibility-pathway-engineering): executable requirement/evidence/governance evaluation.
- [Responsibility Pathway Runtime (RPR)](https://github.com/YutoriKomeiji/responsibility-pathway-runtime): published alpha with persistent pathways, ambiguous-effects handling and bounded external-framework probes.
- [Responsibility Pathway OS (RPOS)](https://github.com/YutoriKomeiji/responsibility-pathway-os): published alpha with SQLite state, reconciliation, Human Gate and selected Lean 4 invariants.
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [Temporal AI](https://docs.temporal.io/ai), [Microsoft Agent Framework HITL](https://learn.microsoft.com/en-us/agent-framework/workflows/human-in-the-loop) already implement major continuation concepts.

This repository's value is a tiny, easy-to-read **negative-case worksheet**, not a new workflow engine or an implementation of the whole proposed hybrid LLM.

## Next work

Use real RPR/RPOS integration and compare with existing framework checkpointers on the *same* handoff/restart/approval fixtures. Record latency, correctness, false holds, and data clearance. No release claims until evidence exists.

## License / contributions

See [LICENSE](LICENSE) for the MIT terms covering this sample repository. Referenced external frameworks have their own license terms.
