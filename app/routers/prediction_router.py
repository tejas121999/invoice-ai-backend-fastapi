from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.prediction_schema import (
    DuplicatePaymentPredictionRequest,
    DuplicatePaymentPredictionResponse,
)
from app.services.duplicate_payment_prediction_service import (
    predict_duplicate_payment,
)


router = APIRouter(tags=["Predictions"])


@router.post(
    "/api/predictions/duplicate-payment",
    response_model=DuplicatePaymentPredictionResponse,
)
def predict_duplicate_payment_endpoint(
    payload: DuplicatePaymentPredictionRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> DuplicatePaymentPredictionResponse:
    return predict_duplicate_payment(
        db,
        payload.first_allocation_id,
        payload.second_allocation_id,
    )
