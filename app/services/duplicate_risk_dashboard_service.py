from datetime import datetime, timezone
from itertools import combinations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.payment_allocation import PaymentAllocation
from app.repositories.payment_allocation_repository import (
    get_first_invoice_extractions_by_ids,
    get_payment_allocations_page,
)
from app.schemas.prediction_schema import (
    DuplicateCheckModelResult,
    DuplicateCheckPair,
    DuplicateCheckPayment,
    DuplicateCheckResponse,
)
from app.services.duplicate_payment_prediction_service import (
    PROBABILITY_WARNING,
    predict_duplicate_payment,
)
from app.services.payment_allocation_service import validate_payment_allocation
from app.services.payment_service import _reviewed_field
from app.services.production_pair_feature_adapter import _resolved_value


def get_dashboard_candidates(
    db: Session, max_pairs: int,
) -> list[tuple[PaymentAllocation, DuplicateCheckPayment]]:
    candidates = []
    payment_ids: set[int] = set()
    cursor = None
    scanned = 0
    max_scanned = 2 * max_pairs + 2
    while True:
        rows = get_payment_allocations_page(
            db, after_id=cursor, limit=min(100, max_scanned - scanned + 1),
        )
        if not rows:
            return candidates
        if scanned + len(rows) > max_scanned:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "DUPLICATE_CHECK_CANDIDATE_SCAN_LIMIT_EXCEEDED",
                    "message": "Duplicate check candidate scan limit exceeded.",
                    "max_candidate_rows": max_scanned,
                },
            )
        scanned += len(rows)
        extractions = get_first_invoice_extractions_by_ids(
            db, [allocation.invoiceId for allocation in rows],
        )
        for allocation in rows:
            extraction = extractions.get(allocation.invoiceId)
            currency = (
                _reviewed_field(extraction, "currency")
                if extraction is not None and extraction.isReviewed else None
            )
            if not validate_payment_allocation(
                allocation, invoice_currency=currency,
            )["eligible"]:
                continue
            payment = allocation.payment
            if payment.id in payment_ids:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "DUPLICATE_CHECK_INCONSISTENT_ALLOCATIONS",
                        "message": "A payment has multiple eligible allocations.",
                        "payment_id": payment.id,
                    },
                )
            payment_ids.add(payment.id)
            count = len(candidates) + 1
            required_pairs = count * (count - 1) // 2
            if required_pairs > max_pairs:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "DUPLICATE_CHECK_LIMIT_EXCEEDED",
                        "message": "The requested duplicate check exceeds the configured evaluation limit.",
                        "minimum_eligible_payments": count,
                        "minimum_required_pairs": required_pairs,
                        "max_pairs": max_pairs,
                    },
                )
            candidates.append((
                allocation,
                DuplicateCheckPayment(
                    payment_id=payment.id,
                    allocation_id=allocation.id,
                    invoice_id=allocation.invoiceId,
                    invoice_number=_resolved_value(extraction, "invoiceNumber")
                    if extraction is not None else None,
                    vendor_name=_resolved_value(extraction, "vendorName")
                    if extraction is not None else None,
                    amount=payment.amount,
                    currency=payment.currency,
                    payment_date=payment.paymentDate,
                ),
            ))
        cursor = rows[-1].id


def evaluate_duplicate_risk(db: Session, max_pairs: int) -> DuplicateCheckResponse:
    candidates = get_dashboard_candidates(db, max_pairs)
    pairs: list[DuplicateCheckPair] = []
    evaluated = 0
    for (first, first_metadata), (second, second_metadata) in combinations(candidates, 2):
        prediction = predict_duplicate_payment(db, first.id, second.id)
        evaluated += 1
        logistic = prediction["logistic_regression"]
        forest = prediction["random_forest"]
        if logistic["label"] == "Duplicate" or forest["label"] == "Duplicate":
            pairs.append(DuplicateCheckPair(
                first=first_metadata,
                second=second_metadata,
                logistic_regression=DuplicateCheckModelResult.model_validate(logistic),
                random_forest=DuplicateCheckModelResult.model_validate(forest),
                missing_feature_inputs=prediction["missing_feature_inputs"],
            ))
    return DuplicateCheckResponse(
        evaluated_at=datetime.now(timezone.utc),
        complete=True,
        eligible_payments=len(candidates),
        evaluated_payment_pairs=evaluated,
        potential_duplicate_pairs=len(pairs),
        probability_warning=PROBABILITY_WARNING,
        pairs=pairs,
    )
