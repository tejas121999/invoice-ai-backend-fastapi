from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DuplicatePaymentPredictionRequest(BaseModel):
    first_allocation_id: int = Field(gt=0)
    second_allocation_id: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_distinct_allocations(self):
        if self.first_allocation_id == self.second_allocation_id:
            raise ValueError("Allocation IDs must be different")
        return self


class DuplicatePaymentFeatures(BaseModel):
    vendorSimilarity: float
    invoiceNumberSimilarity: float
    exactAmountMatch: bool
    amountDifference: Decimal | None
    amountSimilarity: float | None
    dateDifferenceDays: int | None
    currencyMatch: bool
    paymentTermsSimilarity: float | None
    paidAmountMatch: bool | None
    paidAmountSimilarity: float | None
    paymentReferenceSimilarity: float | None
    samePaymentRun: bool | None
    partialPaymentRatio: float | None


class DuplicatePaymentModelMetadata(BaseModel):
    artifact_name: str
    feature_count: int
    feature_names: list[str]
    feature_contract_valid: bool
    classes: list[int | str]


class DuplicatePaymentModelResult(BaseModel):
    model_name: str
    predicted_class: int | str
    label: str
    class_probability_estimates: dict[str, float]
    probability_warning: str
    model_metadata: DuplicatePaymentModelMetadata


class DuplicatePaymentPredictionResponse(BaseModel):
    first_allocation_id: int
    second_allocation_id: int
    features: DuplicatePaymentFeatures
    missing_feature_inputs: dict[str, list[str]]
    logistic_regression: DuplicatePaymentModelResult
    random_forest: DuplicatePaymentModelResult

    model_config = ConfigDict(arbitrary_types_allowed=True)


class DuplicateCheckPayment(BaseModel):
    payment_id: int
    allocation_id: int
    invoice_id: int
    invoice_number: str | None
    vendor_name: str | None
    amount: Decimal
    currency: str
    payment_date: date


class DuplicateCheckModelResult(BaseModel):
    predicted_class: int | str
    label: str
    class_probability_estimates: dict[str, float]


class DuplicateCheckPair(BaseModel):
    first: DuplicateCheckPayment
    second: DuplicateCheckPayment
    logistic_regression: DuplicateCheckModelResult
    random_forest: DuplicateCheckModelResult
    missing_feature_inputs: dict[str, list[str]]


class DuplicateCheckResponse(BaseModel):
    evaluated_at: datetime
    complete: bool
    eligible_payments: int
    evaluated_payment_pairs: int
    potential_duplicate_pairs: int
    probability_warning: str
    pairs: list[DuplicateCheckPair]
