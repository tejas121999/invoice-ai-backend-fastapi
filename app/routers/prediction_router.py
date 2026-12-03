from collections.abc import Iterator

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import engine, get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.prediction_schema import (
    DuplicatePaymentPredictionRequest,
    DuplicatePaymentPredictionResponse,
    DuplicateCheckResponse,
)
from app.services.duplicate_payment_prediction_service import (
    predict_duplicate_payment,
)
from app.services.duplicate_risk_dashboard_service import evaluate_duplicate_risk


router = APIRouter(tags=["Predictions"])


def get_duplicate_check_db() -> Iterator[Session]:
    if engine.dialect.name != "postgresql":
        raise RuntimeError("Duplicate check requires a PostgreSQL read-only snapshot.")
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            with Session(bind=connection, autoflush=False) as db:
                yield db


@router.post(
    "/api/predictions/duplicate-payment/check",
    response_model=DuplicateCheckResponse,
)
def check_duplicate_payments(
    _: User = Depends(get_current_user),
    db: Session = Depends(get_duplicate_check_db),
) -> DuplicateCheckResponse:
    return evaluate_duplicate_risk(db, settings.DUPLICATE_CHECK_MAX_PAIRS)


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
