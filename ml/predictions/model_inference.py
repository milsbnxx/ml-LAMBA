#!/usr/bin/env python3

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import joblib


ML_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ML_ROOT.parent
DEFAULT_ARTIFACT = ML_ROOT / "training" / "artifacts" / "maintenance_risk_model.joblib"
DEFAULT_REQUEST = ML_ROOT / "predictions" / "example_predict_request.json"
DEFAULT_OUTPUT = ML_ROOT / "predictions" / "example_model_predictions.json"

if str(ML_ROOT) not in sys.path:
    sys.path.insert(0, str(ML_ROOT))

from predictions.schemas import (  # noqa: E402
    PredictionRequestSchema,
    PredictionResponseSchema,
)
from predictions.explanations import (  # noqa: E402
    build_prediction_explanation,
    recommendation_for,
)
from predictions.feature_builder import build_feature_row  # noqa: E402
from training.inference_maintenance_model import predict_row  # noqa: E402


def _dump_model(model: Any) -> dict:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()


def load_request(path: Path) -> PredictionRequestSchema:
    with open(path, "r", encoding="utf-8") as request_file:
        return PredictionRequestSchema(**json.load(request_file))


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as output_file:
        json.dump(payload, output_file, indent=2, default=str)
        output_file.write("\n")


def predict_response(artifact: dict, request: PredictionRequestSchema) -> PredictionResponseSchema:
    row = build_feature_row(request)
    result = predict_row(artifact, row)

    probability_by_risk = result.get("probability_by_risk_level", {})
    probability = probability_by_risk.get(result["risk_level"], result["risk_score"] / 100)
    part_name = "Vehicle overall"
    part_category = "general"
    remaining_km = result["remaining_km"]
    recommendation = recommendation_for(
        result["risk_level"],
        part_name,
        part_category=part_category,
    )
    explanation_details = build_prediction_explanation(
        model_version=artifact["model_version"],
        model_name=artifact["selected_model"],
        part_name=part_name,
        part_category=part_category,
        risk_level=result["risk_level"],
        risk_score=result["risk_score"],
        remaining_km=remaining_km,
        probability=float(probability),
        recommendation=recommendation,
        feature_row=row,
    )
    predictions = [{
        "part_category": part_category,
        "part_name": part_name,
        "risk_level": result["risk_level"],
        "risk_score": result["risk_score"],
        "remaining_km": remaining_km,
        "remaining_days": None,
        "predicted_next_mileage": request.vehicle.mileage_km + remaining_km,
        "predicted_next_date": None,
        "probability": round(float(probability), 4),
        "recommendation": recommendation,
        "explanation": explanation_details["explanation_text"],
        "explanation_details": explanation_details,
    }]

    return PredictionResponseSchema(
        vehicle_id=request.vehicle.id,
        model_version=artifact["model_version"],
        predictions=predictions,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate backend-compatible model prediction response.")
    parser.add_argument("--artifact", default=DEFAULT_ARTIFACT, type=Path)
    parser.add_argument("--request", default=DEFAULT_REQUEST, type=Path)
    parser.add_argument("--output", default=DEFAULT_OUTPUT, type=Path)
    args = parser.parse_args()

    artifact = joblib.load(args.artifact)
    request = load_request(args.request)
    response = predict_response(artifact, request)
    write_json(args.output, _dump_model(response))

    print(f"output={args.output}")


if __name__ == "__main__":
    main()
