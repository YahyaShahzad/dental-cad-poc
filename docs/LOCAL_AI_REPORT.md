# Local AI analysis reports

> **Status 2026-12-15:** removed from the runtime. Reports use the template writer only. The Ollama container, image, volume and `models/ollama` were deleted; the model files remain only in the final backup (`dental-cad_FINAL_POC_BACKUP/v1.0_2026-12-15/models/ollama`). The code, guardrails and tests below are unchanged.

The development stack at `http://127.0.0.1:15173` runs the existing report job and template writer by default. The report page can generate a fresh report for a case whose selected jaw has finished segmentation. Report jobs use the saved segmentation and analysis artifacts, with their tooth, scan and segmentation identifiers checked before reporting. The existing HTML export, JSON download and printable report remain available.

## Local provider

The optional provider uses Ollama as the isolated Docker service `ollama` on the internal `local` network: no published port, no internet route (checked: no route to the internet from the container), and the model store `models/ollama` mounted read-only. The worker cannot pull a model; the transport only accepts `127.0.0.1` or `ollama:11434`, bypasses proxies, rejects redirects and cloud tags.

Provisioned once on 2026-12-14 (approved): image `ollama/ollama@sha256:d7edb5650ebf7affccf385e66c64dd65c73bb4d49b8d56f9d1250f5873ffcc06` (Ollama 0.40.22) and `qwen2.5:3b` (Ollama id `357c53fb659c`, GGUF blob `sha256:5ee4f07c…caa6`, 1.93 GB, hash verified). Start the stack with the report add-on:

```powershell
$env:DENTAL_DEV_REPORT_MODEL = 'qwen2.5:3b'
docker compose --env-file .env.local-dev -f docker-compose.local-dev.yml -f docker-compose.local-frontend.yml -f docker-compose.local-report.yml -p dental-cad-local-dev up -d --no-build --pull never
```

Limits (16 GB laptop): `mem_limit 6g`, `cpus 6`, one loaded model, one request at a time, context 4096 tokens, at most 768 output tokens per call, 6 threads, model unloaded 2 min after the last call. Per call 180 s, whole report 1200 s; the analysis chain limit is 1800 s.

### Model licence

`qwen2.5:3b` is distributed under the **Qwen RESEARCH LICENSE AGREEMENT** (Alibaba Cloud, 2024-09-19; shown by `ollama show qwen2.5:3b --license`). It allows research and non-commercial use; commercial use needs a separate licence from Alibaba Cloud. This fits the research POC; any commercial use requires a different model (for example an Apache-2.0 Qwen2.5 size) or a licence.

## Narrative generation (prompt `report-narrative-1`)

`report/narrative.py` asks the model for one section at a time. The model sees the section purpose, required markers and, per fact, a label (digits removed), status, scope, warning codes and categorical values only: no numeric values, reasons, provenance, coordinates or patient data. Scope comparisons are given as verified relations (`{F48} is equal to {F57}`). The model writes prose in which every value is a marker such as `{F48}`. The renderer replaces each marker with the trusted value, unit, status and scope (`12.02 native scan units (low confidence; full tooth region) [F48]`) and appends the recorded reasons.

The validator rejects a paragraph set, sentence by sentence, for: digits, number words or units outside markers; markers outside the section; missing required markers; un-negated confidence claims (reliable, accurate, confirmed …); an unavailable value described as absent, zero or measured; flag words about measured facts; mismatched side, scope, metric or module (e.g. "distal" with a mesial fact); comparisons without two available values, across units or in the wrong direction; clinical conclusions or advice (diagnosis, treatment, fit, safe, recommend …); markup and links; "no issues" claims. A rejected section is retried once with the validator's messages, then uses template text for that section only. A call timeout falls back for that section; an unreachable runtime stops model use for the rest. Each section is labelled "local AI · fact-checked" or "template text" in the page, HTML and JSON (`sections[].source`), and `generation.metrics` records duration, calls, validation rate and fallback counts.

The plan-only writer (`LLMReportWriter`, `report-plan-2`) and the template writer are unchanged and remain available.

## Measured run, case 1003 (tooth 36, saved segmentation, no inference rerun)

| Run | AI sections | Template sections | Model calls | Valid | Duration | Peak memory (Ollama / worker) |
|---|---|---|---|---|---|---|
| 1 (values in prompt, 120 s calls) | 0 | 10 | 5 | 0 % | 325 s | 2.27 GiB / 267 MiB |
| 2 (current) | 6 | 4 | 15 | 40 % | 469 s | 2.53 GiB / 208 MiB |

Run 1: the model copied the tooth number from labels and values; the dimensions call timed out and stopped the rest. Run 2 AI sections: case overview, segmentation, dimensions, margin, contacts, summary; every number in them traces to a fact clause (automated check, 0 untraced). Template sections: insertion/undercut (invented "implant", sentence naming insertion cited undercut facts), reliability ("reliable", number word), technician review ("accurate", "fit"), limitations (copied "30" from the limitation text). CPU only, about 35 prompt tokens/s; 5–60 s per call. Rejections were correct by the rules; some are strict (for example "verify … to ensure they are accurate").

## Source facts and guardrails

The model receives the internal case number, target tooth, relevant structured values, units, statuses, measurement scopes and warning codes. The prompt excludes raw scans, centroid coordinates, patient identifiers, and caller-written provenance text. The exact provenance source and analyzer warning text remain in the report facts.

For the plan-only writer, the model chooses fact order, grouping, and approved transitions for ten sections. Its response is a structured plan containing references rather than measurement text. The validator requires every assigned reference in its own section. It rejects unknown or repeated references, unsupported transitions, missing findings, and arbitrary text or measurement fields. A deterministic renderer then writes the metric, numerical value, scope, unit, status, reason, and clickable fact reference from the same trusted record. An unavailable measurement is rendered as unavailable even when its source record has no numeric value. The job retries invalid plans once, then falls back to the full template if needed. Provider errors fall back immediately.

The dimensions artifact supplies explicit unit evidence. Older geometric analysis values are stored under legacy millimetre field names. With unconfirmed evidence the report describes them in native scan units, and with declared or verified evidence it applies the recorded scale to lengths and its square to areas. The original result artifacts remain unchanged.
