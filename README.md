# Maati | Village relocation management

Field officers record relocation progress for families, homes and community facilities. Supervisors use the dashboard to review evidence and ask questions about progress. This repository contains the Flask and MongoDB API for the Flutter field app and React dashboard.

## From field visit to review

1. [Village](routes/village.py) and [family](routes/family.py) records link households to relocation options and plots. [Building definitions](routes/admin/community.py) specify the construction stages for each building type.
2. [Field verification](routes/app/plotsVerification.py) checks that earlier stages are complete. It records the stage, evidence and audit log in one MongoDB transaction. House updates target the selected home within a plot.
3. [Evidence checks](utils/verificationPipeline.py) compare the submitted coordinates with the site (within 50 metres), check the capture time (under 24 hours old, in IST) and ask Gemini to classify the first supported photo against the configured stages. Missing evidence or an unavailable classifier prompts review. The existing `fraudScore` field counts failed checks from 0 to 3. It is not a probability or a finding of fraud.

## Analytics assistant

Shrey Omer and Chetan collaborated on the agent loop. The project began with the relocation workflow during September 2025 to January 2026. The verification and analytics extensions followed in March and April 2026.

An officer might ask “How many active plots are there by building type?” The [ReAct-style loop](routes/ai_agent/executor.py) gives Gemini a reporting schema. The model can request a count or aggregation, inspect the returned observation and ask a follow-up before producing an answer.

- [Reporting reads](routes/ai_agent/query.py) expose selected fields from [11 logical collections](routes/ai_agent/schema.py). Family reports use the same physical collection as the dashboard. Reads have a five-second MongoDB limit and return up to 500 rows. The model sees a bounded preview.
- Each question allows up to four batches of five independent reads and one final answer turn. Common prompts run through the same path as other questions.
- The [protocol](routes/ai_agent/protocol.py) validates text, tables, bar charts and pie charts. Sessions retain the rendered answer and query diagnostics. Raw result rows are excluded from new traces.
- The model can still choose an incorrect query. Check operational decisions against the source records.

## Offline evidence

| Check | Result | What was exercised |
| --- | ---: | --- |
| [Reporting benchmark](benchmarks/reporting.py) | 100/100 cases, 125 reads | 25 synthetic villages, 325 families and 350 plots. Each village has a count, two-step table, plot distribution and relocation-option chart. |
| [Evidence boundary check](benchmarks/evidence.py) | 60/60 combinations | Four distances (0, 49, 51, 125 m), five capture times (now, 23:59:59 old, 24 hours old, future, invalid) and three scripted photo responses (match, mismatch, unknown). |

The reporting benchmark checks the observations against expected counts before returning a scripted response. It exercises the real parser, query builder and orchestration with mongomock and no network. The evidence check substitutes stage predictions for the photo service. Neither measures live model accuracy, response time or fraud detection.

### Reproduce locally

Use a Python virtual environment from the repository root. The tests and reporting benchmark do not require cloud credentials.

```sh
python -m pip install -r requirements.txt
python -m pip install ruff mongomock==4.3.0
ruff check .
python -m unittest discover -s tests
python -m benchmarks.reporting
python -m benchmarks.evidence
```

### Run the API

Use an isolated TLS-enabled MongoDB replica set or a transaction-capable development cluster. Use synthetic records. Do not connect local fixtures to an operational database.

- Set `MONGO_URI`, `DB_NAME`, `JWT_SECRET` and the expiry settings in [config.py](config.py).
- Configure `AWS_DEFAULT_REGION`, `BUCKET_NAME` and an AWS identity with access to development uploads. The document route uses `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`. Photo checks accept JPEG or PNG under the configured bucket's `uploads/` prefix.
- Set `GEMINI_API` and `GEMINI_MODEL` for live analytics and image review. Confirm permission to share data and any provider costs before enabling them. Configure the SMTP settings for email workflows. Keep all credentials outside Git.
- Run `python -m flask --app backend run`. The [chat API](routes/ai_agent/routes.py) accepts an authenticated `POST /ai/chat` with a `prompt` and an optional `chat_id`.
