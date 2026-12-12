# Delivery Failure Coordination

[![Demo tests](https://github.com/7-Vishal-7/delivery-failure-ai-hackathon/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/7-Vishal-7/delivery-failure-ai-hackathon/actions/workflows/ci.yml)

A local operations demo for tracking failed retail deliveries from case intake to reattempt, resolution, and closure. It uses Python, Streamlit, and SQLite. A local Ollama model is optional.

The original repository supplied the [business requirements](docs/BRD.md), [functional requirements](docs/FRD.md), [story decomposition](docs/SSD.md), [module specifications](docs/specs), and [sample CSVs](database/sample_data). The runnable application, tests, CI, and implementation documentation in this pull request are AI-assisted follow-on work.

## Run locally

Use Python 3.12 or 3.13. From the repository root, install the requirements in a virtual environment and start Streamlit.

```sh
python -m pip install -r agent/requirements.txt
python -m streamlit run agent/streamlit_app.py
```

Open the loopback address that Streamlit prints. The first run imports ten related cases from the three CSVs. The importer keeps their order relationships, statuses, and failure classifications. It substitutes synthetic names, addresses, contact fields, and operational details. Changes persist in `delivery.sqlite3`. Set `DELIVERY_DB` to use a separate database file. To seed from the command line, run `python -m backend.main --db delivery.sqlite3`.

1. Select the Analyst demo role and open a case from the dashboard or create a synthetic case.
2. Verify the address and customer confirmation, enter courier remarks, and save the five checklist items. Review active exceptions before scheduling.
3. Assign a reattempt date and owner, complete or cancel the reattempt, or resolve the case. Create follow-up tasks and record their resolutions independently.
4. Generate a summary or message, review it, and save the edited copy to create audit entries. The app produces drafts for manual review and handoff.

## Optional local model

Templates work offline by default. To enable rewriting, run Ollama locally with cloud features disabled (`OLLAMA_NO_CLOUD=1`), download a local model that fits your hardware, and set `DELIVERY_OLLAMA_MODEL` to its exact name before starting Streamlit. The app uses the loopback [Ollama generate endpoint](https://docs.ollama.com/api/generate) and falls back to templates when the model is unavailable. Scheduling decisions use the case rules. Review every draft before saving.

## Tests and scope

```sh
python -m unittest discover -s tests -v
```

The automated checks use synthetic data, temporary databases, Streamlit's test runner, and a mocked model transport. See the [architecture](docs/Architecture.md), [requirements traceability](docs/RTM.md), and [test cases](docs/TestCases.md).

Run this demo on loopback with synthetic data. The role selector demonstrates backend authorization rules with selectable demo identities. The enterprise requirements for identity management, session expiry, TLS, encryption at rest, and production load testing remain open. No live courier or customer messaging service is connected.
