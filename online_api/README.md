# Online tool service

This source-checkout service connects the GitHub Pages frontend to real local
models. Python's HTTP server accepts bounded demonstration requests and stores
run events in SQLite. An asynchronous worker calls `python -m openmolspec.mcp`.
The agent invokes an OpenAI-compatible model API to choose MCP tools and explain
their returned values. The default endpoint is InternAI TokenPlan. The service
stores run data including tool events, answers, any returned reasoning fields,
model IDs and token usage. Each entry in `served_models` corresponds to a
successful completion in `usage`. A direct fallback can have earlier model
calls, so inspect `transport` and `provider_error` as well.

For multi-step runs, render `task_outcomes` in order. Each `completed` row
consumes one entry from both `tasks` and `results`. Keep the row's inputs
with that result. A `failed` or `skipped` row has its own error or reason
and consumes no result. Pair each `tool_start` event with the `tool_end`
or `tool_error` carrying the same `data.id`. Retries get new IDs. A cancelled
attempt has `data.interrupted` set to true. Some validation errors occur
before a tool starts, so these can appear without a start event.

The planner distinguishes shared predictions from separate ones. For example,
`预测乙醇和苯的氢谱和碳谱` schedules both nuclei for both molecules.
`预测乙醇的氢谱和苯的碳谱，然后分别做峰归属` schedules two predictions and
assigns each set of predicted peaks to its own molecule. An unavailable
prediction cannot supply peaks for another step. When comparing solvents,
name each molecule and solvent together or specify a one-to-one mapping.
The offline regression tests in `tests/test_harness_routing.py` cover
English and Chinese lists, repeated tools, dependent steps and interruptions.

### Deployed workbench and model selection

The backend uses branch `release/openmolspec-v1`. The [workbench source](https://github.com/jiaqingxie/openmolspec-studio-frontend/tree/feat/mindspec-clean-web/web)
lives on branch `feat/mindspec-clean-web` in the same repository. Each checkout tracks its own branch.
The [Pages repository](https://github.com/jiaqingxie/MindSpec.github.io) contains the exported site.

For the high-precision service, run the command below with
`-m online_api.live_precision --prediction-profile precision` in place of
`-m online_api.serve`. The model files, external libraries, credentials and
run database stay on the model host. Run `python scripts/check_live_release.py`
on a provisioned host to verify the model files before switching services.

The isotope pair in `¹H–¹³C 2D HSQC` or `1H-13C HMBC` describes the two
axes. A separately requested 1D spectrum still gets its own task. Check these
cases offline with `python -m pytest tests/test_harness_routing.py`. The optional
`scripts/check_2d_routes.py public` and `scripts/check_hsqc_preset.py` tests
submit actual sample requests and use TokenPlan quota. The browser test needs
Playwright and Chromium. See the [public routing checks](../results/route_2d_public.json).

### Server setup

Install the SDK with its MCP extra in the service environment. Configure an
author environment for NMRNet, the NMR Transformer and the MS models. Configure
a separate environment for openSpec/Vib2Mol and TransPeakNet with PyTorch Geometric.

```bash
export PYTHONPATH=src:.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
python -m online_api.serve \
  --model-python /path/to/nmr-env/bin/python \
  --ms-python /path/to/ms-env/bin/python \
  --models-root /path/to/nmr-models \
  --ms-source /path/to/ms-pred --ms-weights /path/to/ms-checkpoints \
  --nmr-alignment /path/to/nmr-alignment.pt \
  --nmr-generation /path/to/nmr-generation.pt \
  --portable-root /path/to/openmolspec-models \
  --vibrational-python /path/to/openspec-env/bin/python \
  --solvent-library /path/to/solvent_reference_library.json \
  --transpeaknet-source /path/to/2dNMR \
  --base-url https://discovery-api.intern-ai.org.cn/v1 \
  --model Sage-A1.5
```

For a model-only deployment, add `--tools-only`. The spectroscopy tools then run without a language-model provider. For the agent, enter the provider key at the hidden prompt or configure a deployment secret.
The default 端砚 TokenPlan gateway reads `TOKENPLAN_API_KEY` first and accepts
`OPENAI_API_KEY` for existing deployments. Other providers only read
`OPENAI_API_KEY`. Never put a key in frontend configuration, a command-line
argument, the source tree or screenshots. The service binds to `127.0.0.1:8721`.
Run it under a process supervisor for a persistent deployment. A restart marks
unfinished runs as failed so users can resubmit them.

Run `python scripts/run_mindspec_agent_bench.py` to submit 80 benchmark requests
to the local service. It checks the configured TokenPlan endpoint first.
The optional `--baseline` sends a second set of requests without tools to
TokenPlan using `TOKENPLAN_API_KEY`. This consumes additional quota.

Use an HTTPS reverse proxy or a named tunnel with a stable hostname. Set that
origin in `website/assets/service-config.json`, rebuild and publish GitHub Pages.
The current demonstration uses a Cloudflare Quick Tunnel, which has no uptime
guarantee and must be replaced for long-term hosting. Its origin is configurable
without changing the UI. The frontend always checks actual service status.

### Experimental lookup and prediction

Build the byte-offset index once for the cleaned OpenDataLab H/C and experimental
JSONL splits. Keep the source files accessible to the service and rebuild the
index after replacing them. The defaults below match the server arguments
`--spectra-data` and `--spectra-index`.

```bash
python -m online_api.spectrum_library \
  --data-root .runtime/manual-data-v1 --index .runtime/spectra-library.sqlite
curl -sS http://127.0.0.1:8721/api/spectra/resolve \
  -H 'Origin: http://localhost:8769' -H 'Content-Type: application/json' \
  -d '{"smiles":"C1CC1C#C","modality":"IR"}'
```

Supported modalities are `1H`, `13C`, `11B`, `19F`, `29Si`, `31P`, `IR`,
`Raman` and `MS`. Lookup checks canonical isomeric SMILES after an indexed
InChIKey search. A matching response contains the split, units, recorded peaks,
source ID and available acquisition fields, with at most 12 records and a total
match count. An indexed miss returns an ordinary asynchronous model run for
supported NMR/IR/Raman requests. Poll `GET /api/runs/{run.id}` for predictions.
The run uses the usual public model queue and quotas. MS/MS generation requires
acquisition conditions in Predict. An unavailable or stale index returns HTTP 503.

On hosts whose outbound access requires an HTTP CONNECT proxy, the relay below
keeps TLS end to end while allowing cloudflared to use that existing proxy:

```bash
python -m online_api.tunnel_proxy
python -m online_api.edge_proxy
cloudflared tunnel --url http://127.0.0.1:8721 \
  --quick-service http://127.0.0.1:8730 --protocol http2 \
  --edge 127.0.0.1:8744 --ha-connections 1 --no-autoupdate --no-prechecks
```

The provisioning proxy handles Quick Tunnel creation and can stop after the
tunnel registers. Keep the edge relay, tunnel and model API running to serve
new predictions. The helpers bind to loopback and use the existing HTTPS proxy.
Direct-connect hosts do not need the helpers.

Use the [author repository at commit `2e93db8`](https://github.com/siriusxiao62/2dNMR/tree/2e93db82a9d627ac01109474e9b6e594065e3d56)
for TransPeakNet. The adapter checks the original 2D checkpoint digest and loads
only tensors. Supply SMILES and solvent to predict cross-peaks. Include `hsqc_peaks`
to match measured peaks using OpenMolSpec's distance window. Its assignments preserve original
SMILES atom order and explicitly return unmatched peaks. The `--transpeaknet-source`
and `--solvent-library` workflows are available when those local assets are configured.

Public endpoints:

| Endpoint | Input / result |
| --- | --- |
| `GET /api/status` | Actual MCP connectivity and supported online task IDs |
| `POST /api/runs` | `{"kind":"agent","prompt":"Predict 13C NMR for CCO"}` or `{"kind":"tool","task":"nmr.forward.13C","inputs":{"smiles":"CCO"}}`; returns a run ID |
| `GET /api/runs/{id}` | Status, tool input/output events, final result or error |
| `GET /api/submissions/{request_id}` | Original receipt containing the request ID, run ID and status, when supported |

When `GET /api/status` advertises `supports_request_id: true`, clients can send
an optional random UUID v4 as the JSON field `request_id` to `POST /api/runs` or
`POST /api/spectra/resolve`. Retry a lost acknowledgement with the same ID and
request body. While the run is retained (24 hours, longer for active runs),
the API returns its original ID and status without enqueuing it or counting it
against the limits again. A different normalized request with the same ID is
rejected. The provider API key is excluded from the comparison. Generate a new
ID for each intentional run, including a run with changed credentials.

When the service advertises `supports_submission_lookup`, save the endpoint
and the random request ID before sending the POST. If the browser reloads
before receiving the response, query `GET /api/submissions/{request_id}`
on that same service. After receiving the run ID, poll `GET /api/runs/{id}`
directly. Both reads leave the queue and budgets unchanged. A 404 can mean the
original submission has yet to arrive or the receipt has expired. Do not
automatically submit a new job on a missing receipt. The anonymous service
uses these opaque IDs for retrieval, so keep them private alongside the
conversation. No provider credentials are needed for recovery.

### Upload a three-dimensional conformer

When `GET /api/status` reports `supports_xyz_inputs: true`, send a single
XYZ block in `xyz` alongside the agent prompt. For example,

```json
{
  "kind": "agent",
  "prompt": "Predict theoretical IR and Raman spectra from this conformer.",
  "xyz": "3\nwater\nO 0 0 0\nH 0.757123456 0.586 0\nH -0.757 0.586 0\n"
}
```

For a direct `vibrational.forward` or `vibrational.gap.*` call, put the
block in `inputs.xyz`. Include all atoms, including hydrogens, in Å. The API
accepts 2–80 atoms and one conformer, strips the comment and checks element
symbols, coordinates and short contacts before queuing. Send SMILES and
measured spectra separately. An old client that sent a truncated text preview
must upload the original file again.

Keep the run ID when `result.has_xyz` is true. A file-only submission returns
the formula and atom count locally. After a reload, send `previous_run_id`
with a follow-up such as “用刚才的坐标预测红外谱”. The server reads the stored
coordinates for the geometry worker. The language model receives the formula,
atom count and a summary of predicted spectral maxima. These are local maxima
of sampled data. Their positions do not establish a normal mode assignment.
The four-channel gap model needs both H and C atoms. If the user requests an
unspecified gap for an XYZ file lacking either, the agent uses IR and Raman.
Deploy the backend before the workbench so it advertises XYZ support.

### Vibrational inputs and gap predictions

`vibrational.forward` uses the 1,024-point openSpec grid by default. Its
optional `reference_profile` value `qm9s` produces a separate 997-point grid.
Gap, NIST calibration, vibrational retrieval, generation and reranking tasks
require the openSpec grid. The server rejects incompatible profiles and
malformed channels before running the downstream model.

For a direct tool call, `vibrational.gap.ir` takes `ir`, and
`vibrational.gap.raman` takes `raman`. The combined model takes both.
`vibrational.gap.ir_raman_hc` also needs `nmr_h` and `nmr_c`. When given
a SMILES, the service can predict omitted channels, subject to the request's
model exclusions. A cache hit follows the same rules. Each supplied
channel keeps its original numeric values.

In a chat request for a gap from a measured spectrum, the agent asks for
missing channels. Send the files in a follow-up request with
`previous_run_id` set to the clarification run. A file labelled
`theoretical` cannot fulfill a request for a measured spectrum.

### Upload spectra

When the service advertises `supports_spectrum_inputs: true`, submit spectrum
attachments in the agent request as separate channels. The following request
assigns two peak lists to the same structure.

```json
{
  "kind": "agent",
  "prompt": "请对乙醇 (CCO) 的氢谱和碳谱分别进行峰归属",
  "spectra": {
    "nmr_h": {"domain": "experimental", "values": [1.18247, 3.64891, 4.95813]},
    "nmr_c": {"domain": "experimental", "values": [18.49123, 58.02468]}
  }
}
```

Use one file per channel per sample. Each domain is `experimental`,
`theoretical` or `unknown`. The API accepts up to 256 shifts per NMR channel
in ppm or up to 256 `hsqc_peaks` pairs in `[13C ppm, 1H ppm]` order. The
`ir` and `raman` channels take 1,024 normalized intensities at uniform
wavenumbers from 400 through 4,000 cm⁻¹. For a two-column vibrational file
the workbench interpolates the intensity to that grid before normalization.
It converts IR %T to absorbance before interpolation. A partial axis can
be previewed locally. Only supported full spectra are submitted.

The server binds these numeric arrays to the applicable planned calls.
The language model receives a preview, channel sizes and the declared sources,
and can see tool outputs used to explain results. NMR assignment uses peak
positions. The intensity column remains in the local preview. A changed
spectrum changes the request fingerprint. Deploy the API before the updated
workbench. If the service lacks this capability the workbench stops before
submitting a message with spectrum files.

Keep the run ID whenever `result.has_spectra` is true, even when `tasks` is
empty. A file sent without a typed question gets a local preview. The next
request can reference the file using `previous_run_id` without sending the
arrays again. The service reads the original numbers from the saved request
and keeps a separate reference for each channel. Rounded chat text does not
serve as input to the tools.

To add a second spectrum to a preview before asking a question, include a
short instruction such as “补充碳谱” or “add 13C”. Two independent uploads
without a prompt stay separate unless the service has requested a missing
channel. When both 1H and 13C are available, specify the nucleus if only one
should be used. A reference to “this spectrum” asks the user to choose.

For separate assignments, name the sample for each nucleus. For example,
“Assign the 1H NMR of ethanol and the 13C NMR of benzene” binds the
`nmr_h` file to ethanol and the `nmr_c` file to benzene. A caption such as
“这是乙醇的氢谱和苯的碳谱” previews those files and saves the labels for the
next request. Send “分别做归属” with that run ID to perform both assignments.
Joint retrieval requires spectra from the same sample. Send different
samples for the same nucleus separately. If a measurement has no matching
site, the harness reports the saved matches and the unassigned shifts directly.

For gap estimation, “这是乙醇的红外和拉曼谱” labels both files as ethanol.
“这是乙醇的红外谱和苯的拉曼谱” assigns a different sample to each file.
In the latter case, request separate estimates for ethanol from IR and
benzene from Raman. A combined estimate requires spectra of the same sample.
If several spectra are available, name the channel to use for a single estimate.

If `result.missing_spectra` lists channel names, send the missing files for
that sample with the clarification's run ID. Leave the workbench text empty
or give a short label such as “补充苯的碳谱”. The service checks a named
supplement against the pending task before resuming it.
A duplicate or unexpected channel leaves the earlier files intact. Retry
using the latest run ID. A new instruction with an upload starts a separate
sample. When an original file has expired, upload the spectra again.

Keep the latest `Input clarification` run ID across reloads, even if the
service rejected a new upload and returned no `has_spectra` flag. Using
an earlier successful run ID can apply a follow-up to the wrong sample.
If a new attachment fails before the service issues a run ID, clear the
reference to the older sample.

For a follow-up, pass the UUID of the previous relevant run from the same
conversation and service as `previous_run_id`. For example, after predicting
the carbon spectrum of ethanol, send the following request with the returned ID.

```json
{"kind":"agent","prompt":"用刚才的峰归属","previous_run_id":"9158fdd4-9a17-49ff-92c1-43ace466a2bf"}
```

This allows the service to use the stored peak positions at full precision
or resume a clarification. Supply the new prompt separately from `history`.
The latter can include the last four completed user/assistant pairs. Older
clients with only text history can resume labelled measured peak lists and
some short queries about a single recognized molecule. Predicted peaks must
come from an actual result. Keep the selected provider, conversation and
endpoint together, and clear the previous ID when starting a new conversation.

Browser submissions require an allowed website Origin. This is an anonymous
demonstration, with up to 24 queued or running requests, 180 requests per client per hour,
2,000 total requests per day and 800 agent requests per day. Limits apply before
provider calls; they are not user authentication. Requests cap text, peak lists
and candidate lists, and the server controls interpreter/checkpoint settings.
Run records expire after 24 hours when new work is submitted. The published
example is a deliberately retained separate recording.

The public tool-step interaction follows Luffy202's frontend branch at commit
`11577df2236241ee28f7c8940faf6ebab5f78476`; the service uses the repository's
Spectra Harness contract without requiring that branch's Postgres, SSO or credit
system. Full training and benchmark workflows remain in the Python SDK/manual.

Boundary checks: `PYTHONPATH=src:. python -m unittest tests.test_online_api`.
They cover runtime-setting isolation, invalid requests, queue and daily budgets,
bounded candidates, and path redaction. Model execution is verified separately
with actual requests to every exposed workflow, including GLACIER MS/MS with
explicit adduct, collision energy and instrument fields.

The structure form runs the validation-selected phosphorus model as `nmr.forward.31P`. Supply a phosphorus-containing SMILES and an optional solvent such as `CDCl3`. Configure the inference-only checkpoint directory with `--phosphorus-model` and its Python environment with `--solution-python`. The service advertises the task when `model.json` is available. Each result gives zero-based input atom indices, shifts in ppm and the checkpoint SHA-256. An empty solvent uses the unknown-solvent category.

### Optional language and fragment tools

Configure `--specmol-checkpoint` and `--spectrallm-checkpoint` with the respective merged local checkpoints. The operator can select a model environment with `OPENMOLSPEC_LM_PYTHON`. A SpecMol request supplies `question` and `spectrum`. A SpectraLLM request supplies spectral text in `spectrum`. The public endpoint uses server-controlled model settings.

MechFrag-MS uses `OPENMOLSPEC_MECHFRAG_ROOT` for its checkout and `OPENMOLSPEC_MS_PYTHON` for its environment. Pass a structure, adduct, instrument, collision energy and observed m/z list. A mass match returns candidate ions with atom indices. See the [tool-call diagram](../documentation/assets/harness/mcp-workflow.svg).

For cross-solvent shifts, the packaged carbon ridge model takes a source shift and two solvents. The default proton reference lookup also requires a query SMILES and an operator-configured `--solvent-library`. A library query excludes references with the query's connectivity.

For experimental peak-to-atom assignments with the held-out site model, pass `--assignment-model-root /path/to/OpenMolSpec/runs/forward-tuning` and select the model interpreter with `--solution-python`. The two checkpoint folders are `1H-assigned` and `13C-assigned`. The tool takes measured peaks in ppm, the nucleus and a SMILES string.
