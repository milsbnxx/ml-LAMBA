import logging
from pathlib import Path

import joblib
from fastapi import FastAPI, HTTPException

from predictions.explanations import build_prediction_explanation, recommendation_for
from predictions.feature_builder import (
    NHTSA_FEATURE_LOOKUP,
    build_feature_row,
    validate_artifact_feature_contract,
)
from predictions.schemas import PredictionRequestSchema, PredictionResponseSchema
from training.inference_maintenance_model import predict_row

logger = logging.getLogger("lamba-ml")

ARTIFACT_PATH = Path(__file__).parent / "training" / "artifacts" / "maintenance_risk_model.joblib"

app = FastAPI(title="LAMBA ML Service")

_model_artifact = None


def _load_model():
    global _model_artifact
    if ARTIFACT_PATH.exists():
        try:
            _model_artifact = joblib.load(ARTIFACT_PATH)
            validate_artifact_feature_contract(_model_artifact)
            logger.info("loaded model artifact: %s", _model_artifact.get("model_version"))
        except Exception:
            logger.exception("failed to load model artifact, will use fallback")
            _model_artifact = None
    else:
        logger.warning("model artifact not found at %s, will use fallback", ARTIFACT_PATH)


@app.on_event("startup")
def startup():
    _load_model()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model_loaded": _model_artifact is not None,
        "model_version": _model_artifact.get("model_version") if _model_artifact else None,
        "nhtsa_feature_groups": len(NHTSA_FEATURE_LOOKUP),
    }


def _model_predict(request: PredictionRequestSchema) -> dict:
    row = build_feature_row(request)
    result = predict_row(_model_artifact, row)

    prob_map = result.get("probability_by_risk_level", {})
    probability = prob_map.get(result["risk_level"], result["risk_score"] / 100)

    part_name = "Vehicle overall"
    part_category = "general"
    recommendation = recommendation_for(
        result["risk_level"],
        part_name,
        part_category=part_category,
    )
    explanation_details = build_prediction_explanation(
        model_version=_model_artifact["model_version"],
        model_name=_model_artifact["selected_model"],
        part_name=part_name,
        part_category=part_category,
        risk_level=result["risk_level"],
        risk_score=result["risk_score"],
        remaining_km=result["remaining_km"],
        probability=float(probability),
        recommendation=recommendation,
        feature_row=row,
    )
    predictions = [{
        "part_category": part_category,
        "part_name": part_name,
        "risk_level": result["risk_level"],
        "risk_score": result["risk_score"],
        "remaining_km": result["remaining_km"],
        "remaining_days": None,
        "predicted_next_mileage": request.vehicle.mileage_km + result["remaining_km"],
        "predicted_next_date": None,
        "probability": round(float(probability), 4),
        "recommendation": recommendation,
        "explanation": explanation_details["explanation_text"],
        "explanation_details": explanation_details,
    }]

    return {
        "vehicle_id": request.vehicle.id,
        "model_version": _model_artifact["model_version"],
        "predictions": predictions,
    }

@app.post("/predict", response_model=PredictionResponseSchema)
def predict(request: PredictionRequestSchema):
    if _model_artifact is None:
        raise HTTPException(status_code=503, detail="ML model is not ready")
    try:
        return _model_predict(request)
    except Exception as error:
        logger.exception("model prediction failed")
        raise HTTPException(status_code=503, detail="ML prediction failed") from error
