# Demo and maintenance-training dataset sources

`build_demo_dataset.py` rebuilds the three CSV files in `ml/demo_data` from
the external sources listed in the assignment.

## Sources used automatically

- NHTSA vPIC API: model validation and partial VIN decoding.
- NHTSA complaints API: reported defects and failure descriptions.
- NHTSA recalls API: recall campaigns, components, dates, and remedies.
- CarAPI v2: year/make/model/trim, body, engine, fuel, and transmission data.
- Kaggle `chavindudulaj/vehicle-maintenance-data`: synthetic maintenance,
  mileage, fuel, and component-condition records.

The Kaggle source is synthetic by its own description. Events marked
`(derived)` are deterministic training events created from its fields because
the source does not contain individual trip and refuel rows.

The maintenance training files are therefore multi-source rather than purely
Kaggle-derived. Real-world NHTSA complaint records supply failure/repair
signals and failure mileage where it can be parsed from the complaint
description. NHTSA recall campaigns supply service events and affected
components. CarAPI and NHTSA vPIC supply vehicle identity/specification
features. Kaggle still supplies the synthetic maintenance label, odometer,
service history, and component-condition baseline.

`ml/training/build_baseline_training_data.py` joins these normalized demo
tables and produces both an independent vehicle-level training dataset and a
vehicle-part analytical view:

```text
ml/training/baseline/baseline_training_dataset.csv  (90 vehicles)
ml/training/baseline/train.csv                      (72 vehicles)
ml/training/baseline/validation.csv                 (18 vehicles)
ml/training/baseline/expanded_training_dataset.csv  (360 rows)
ml/training/baseline/expanded_train.csv             (288 rows)
ml/training/baseline/expanded_validation.csv        (72 rows)
```

The split is grouped by vehicle, preventing parts from one vehicle from
appearing in both training and validation. The training script accepts the
expanded split files by default to preserve the public input contract, then
collapses correlated part rows to 72 independent training vehicles and 18
validation vehicles. The vehicle-level `feature_schema.json` is used because
the exported model predicts overall vehicle risk, not per-part risk.

## Risk target and balance

`risk_level` is derived at training time:

- `low`: the source maintenance label says no immediate maintenance is needed;
- `medium`: maintenance is needed and history quality is average or good;
- `high`: maintenance is needed and history quality is poor or unknown.

This definition replaces the former additive threshold, which produced only
two high-risk training vehicles. The independent vehicle-level training split
has 27 high, 27 medium, and 18 low vehicles (37.5%, 37.5%, and 25.0%).
Training fails fast if a class is absent or exceeds 60% of either split.

Maintenance history quality and its ordinal score are used to derive the
baseline target, so they are explicitly excluded from model inputs. Features
that are constant in the training split are also removed automatically.

Prediction `risk_score` is expected risk severity on a 0–100 scale, calculated
from all class probabilities with low=0, medium=50, and high=100.
`probability_by_risk_level` retains class probabilities; the probability of
the selected class is returned separately as prediction confidence.

These data are suitable for a baseline and integration testing, not a
production safety model. The effective sample size is 90 vehicles.

## Model-readiness limitations

- The maintenance and risk targets still originate from the synthetic Kaggle
  source; NHTSA aggregates are auxiliary inputs, not labels.
- Expanded files contain four correlated part rows per vehicle. The default
  trainer collapses them before fitting and reports both raw and effective row
  counts.
- The current model predicts overall vehicle risk. It must not be presented as
  a separate learned prediction for each part.
- A production retrain requires independently observed future outcomes,
  preferably sequential MOT results, plus a vehicle-grouped temporal test set.
- Current validation contains only 18 vehicles. Metrics are baseline
  diagnostics and are not production performance claims.

## Provenance by output field

| Input source | Data used by training |
| --- | --- |
| Kaggle `chavindudulaj/vehicle-maintenance-data` | Synthetic maintenance label, mileage, service count/history, fuel efficiency, component state |
| NHTSA complaints API | Real complaint/failure text, failure mileage, affected component, repair event |
| NHTSA complaints bulk archive | Make/model/year complaint counts, severe-event rate, component diversity, median failure mileage |
| NHTSA recalls API | Real recall campaign, component, remedy/service event |
| NHTSA vPIC API | Make/model validation and partial-VIN decoding |
| CarAPI v2 | Trim, body, engine, fuel, and transmission attributes |

Source names and external record identifiers are retained in
`vehicles.csv`, `vehicle_events.csv`, and `parts.csv`. Generated training
features can be rebuilt from those normalized tables with:

```bash
python3 ml/training/build_baseline_training_data.py
```

## Open NHTSA complaint aggregates

The current feature dataset also uses the public
`COMPLAINTS_RECEIVED_2025-2026.zip` archive. It requires no account or API
key. Raw downloads are ignored by Git.

Rebuild the tracked make/model/year aggregates after downloading the archive:

```bash
python3 ml/data_sources/build_nhtsa_model_features.py \
  ml/data_sources/raw/nhtsa/nhtsa_complaints_2025_2026.zip
python3 ml/training/build_baseline_training_data.py
```

The generated `ml/demo_data/nhtsa_model_risk_features.csv` contains 6,710
make/model/year groups from passenger-vehicle complaints. It supplies four
training features: complaint count, severe-complaint rate, distinct component
count, and median reported failure mileage. A severe complaint is one that
mentions a crash, fire, injury, death, or towing.

Complaint counts are exposure-biased: popular vehicles and owners who report
issues are overrepresented. These aggregates are auxiliary features, not
ground-truth maintenance labels or evidence that a specific vehicle will
fail. In the current 18-vehicle validation set they did not improve macro-F1,
so their value must be reassessed on a larger independent dataset.

VIN values returned by the complaints API are privacy-safe partial VINs, not
complete 17-character identifiers. vPIC supports decoding partial VINs.

## Run

The builder uses only the Python standard library:

```bash
python3 ml/data_sources/build_demo_dataset.py
```

The default build collects 90 vehicles across 30 make/model combinations and
three nearby model years. It creates 450 events plus 360 part records. For a
smaller debugging run, use `--vehicle-limit` with a value from 10 to 90:

```bash
python3 ml/data_sources/build_demo_dataset.py --vehicle-limit 10
```

It produces:

```text
ml/demo_data/vehicles.csv
ml/demo_data/vehicle_events.csv
ml/demo_data/parts.csv
```

## Optional DVSA MOT history

DVSA does not provide anonymous access. Its API requires a registered client
ID, client secret, token URL, scope, API key, and full UK VINs. To replace the
Kaggle service baseline with a real MOT event, create a CSV:

```csv
vehicle_id,vin
1,FULL_17_CHARACTER_VIN
```

Then set the credentials issued by DVSA and run:

```bash
export DVSA_CLIENT_ID='...'
export DVSA_CLIENT_SECRET='...'
export DVSA_TOKEN_URL='...'
export DVSA_API_KEY='...'
export DVSA_SCOPE='https://tapi.dvsa.gov.uk/.default'
python3 ml/data_sources/build_demo_dataset.py --dvsa-vins path/to/dvsa_vins.csv
```

Do not commit DVSA credentials or VIN files containing private data.

## DVSA bulk MOT training pipeline

Register for the DVSA MOT History API, then export the credentials from the
approval email:

```bash
export DVSA_CLIENT_ID='...'
export DVSA_CLIENT_SECRET='...'
export DVSA_TOKEN_URL='...'
export DVSA_API_KEY='...'
export DVSA_SCOPE='https://tapi.dvsa.gov.uk/.default'
```

Start with the latest daily delta. A delta is much smaller than the complete
bulk snapshot but still contains complete MOT history for each changed
vehicle:

```bash
python3 ml/data_sources/download_dvsa_bulk.py --kind delta
```

The command prints the downloaded archive path. Build a leakage-safe sample
from it:

```bash
python3 ml/data_sources/build_dvsa_mot_dataset.py \
  ml/data_sources/raw/dvsa/DOWNLOADED_ARCHIVE.zip \
  --max-vehicles 50000
```

Generated files:

```text
ml/training/mot/train.csv
ml/training/mot/validation.csv
ml/training/mot/test.csv
ml/training/mot/feature_schema.json
```

Each row uses one MOT test as the observation and the following MOT test as
the label. A failed next test or a major/dangerous defect is `high`; a
minor/advisory defect is `medium`; a clean pass is `low`. The next odometer
reading supplies the supervised `remaining_km` target. Vehicle identifiers
are SHA-256 pseudonyms, raw registration marks are not written to the output,
and all rows for a vehicle stay in exactly one split.

Train the existing baseline families on the MOT dataset:

```bash
python3 ml/training/train_maintenance_baselines.py \
  --train-csv ml/training/mot/train.csv \
  --validation-csv ml/training/mot/validation.csv \
  --feature-schema ml/training/mot/feature_schema.json
```

Once the delta pipeline has been checked locally, request the full snapshot
explicitly:

```bash
python3 ml/data_sources/download_dvsa_bulk.py --kind bulk
```

The full archive can be tens of gigabytes. Raw DVSA archives are ignored by
Git and must not be committed.
