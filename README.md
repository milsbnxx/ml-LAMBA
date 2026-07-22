# ml-LAMBA

ML service and experimentation workspace for LAMBA vehicle maintenance risk prediction.

The project contains a FastAPI inference service, baseline training pipeline, demo vehicle datasets, prediction explanation utilities, AI-assistant prompt assets, and research data builders for future model improvements.

## What It Does

- Serves vehicle maintenance risk predictions through `POST /predict`.
- Converts backend vehicle, event, and part payloads into the current online feature contract.
- Loads a persisted `joblib` model artifact from `ml/training/artifacts/maintenance_risk_model.joblib`.
- Returns risk level, score, remaining-kilometre estimate, recommendation text, and structured explanation details.
- Provides reproducible scripts for building demo datasets, training baseline models, evaluating metrics, and validating API contracts.

## Repository Layout

```text
ml/
  app.py                         FastAPI ML service
  requirements.txt               Python runtime dependencies
  Dockerfile                     Container entrypoint for the API
  demo_data/                     Tracked demo vehicles, events, parts, and NHTSA aggregates
  data_sources/                  Dataset builders and source documentation
  training/                      Baseline data, model training, artifacts, and inference smoke tests
  predictions/                   Request schemas, feature builder, inference wrapper, explanations, tests
  evaluation/                    Metrics and evaluation reports
  ai_assistant/                  Prompt templates, context schema, personality profiles, validation cases
  digital_twin/                  Digital twin payload schema and example
  insights/                      Sample frontend insight schema and generated examples
  docs/                          Model, dataset, prompting, and integration documentation
```

## Quick Start

Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r ml/requirements.txt
```

Run the API:

```bash
cd ml
uvicorn app:app --reload --host 0.0.0.0 --port 8000
```

Check service health:

```bash
curl http://localhost:8000/health
```

From the repository root, run a sample prediction:

```bash
curl -X POST http://localhost:8000/predict \
  -H "Content-Type: application/json" \
  --data @ml/predictions/example_predict_request.json
```

## Docker

Build and run the API container from the `ml` directory:

```bash
cd ml
docker build -t lamba-ml .
docker run --rm -p 8000:8000 lamba-ml
```

The service will be available at `http://localhost:8000`.

## Training

Rebuild the baseline training dataset:

```bash
python3 ml/training/build_baseline_training_data.py
```

Train and compare baseline models:

```bash
python3 ml/training/train_maintenance_baselines.py
```

The training script writes the selected serving artifact and metadata to:

```text
ml/training/artifacts/
```

Run artifact inference smoke test:

```bash
python3 ml/training/inference_maintenance_model.py
```

## Testing

Run the contract and unit tests by package:

```bash
PYTHONPATH=ml python3 -m unittest discover -s ml/predictions -p "test_*.py"
PYTHONPATH=ml python3 -m unittest discover -s ml/training -p "test_*.py"
PYTHONPATH=ml python3 -m unittest discover -s ml/data_sources -p "test_*.py"
```

These tests cover the online feature contract, prediction request shape, recommendation logic, DVSA MOT dataset builder behavior, and artifact destination guardrails.

## API Contract

Prediction endpoint:

```http
POST /predict
```

Input payload shape:

```text
request_id
vehicle
events[]
parts[]
```

The canonical example request is stored at:

```text
ml/predictions/example_predict_request.json
```

The response includes:

- `vehicle_id`
- `model_version`
- `predictions[]`
- `risk_level`
- `risk_score`
- `remaining_km`
- `probability`
- `recommendation`
- `explanation`
- `explanation_details`

## Data Sources

The demo and baseline data combine:

- Kaggle synthetic vehicle maintenance data
- NHTSA vPIC vehicle identity/specification data
- NHTSA complaints and recall data
- Optional DVSA MOT History inputs for research datasets
- Optional CarAPI fields for vehicle specification enrichment

See `ml/data_sources/README.md` for provenance, limitations, and rebuild instructions.

## Important Notes

- The current production-facing model predicts overall vehicle risk, not independent learned risk for each individual part.
- Demo training labels are baseline diagnostics and integration fixtures, not production safety guarantees.
- The artifact must match the online serving feature contract in `ml/predictions/feature_builder.py`.
- `ml/docs/model_deployment.md` documents known deployment gates, including persisted artifact/runtime compatibility checks.
- Do not commit private VIN files, DVSA credentials, API keys, or raw downloaded archives.

## Documentation

Useful project docs:

- `ml/docs/model_deployment.md`
- `ml/docs/baseline_training_dataset.md`
- `ml/docs/maintenance_risk_model_card.md`
- `ml/docs/prediction_endpoint_flow.md`
- `ml/docs/prediction_explanation_schema.md`
- `ml/docs/ai_assistant_prompting.md`
- `ml/docs/digital_twin_aggregation.md`
