"""The processed record and the checks it must pass."""

from datetime import date
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from src.config import Source
from src.ingestion.errors import IngestionError

LOCK_IN_NOT_STATED = "not stated"



def reject_placeholder(text: str) -> str:
    """Treat "--", "N/A" and similar as missing. "Nil" is a real value."""
    if text.strip("- ").lower() in {"", "na", "n/a", "none", "null"}:
        raise ValueError("value is missing")
    return text


Text = Annotated[str, AfterValidator(reject_placeholder)]
PositiveNumber = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class RiskLevel(StrEnum):
    LOW = "Low"
    LOW_TO_MODERATE = "Low to Moderate"
    MODERATE = "Moderate"
    MODERATELY_HIGH = "Moderately High"
    HIGH = "High"
    VERY_HIGH = "Very High"


class Facts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Text
    sub_category: Text
    # Well above real expense ratios, but low enough to catch 73 for 0.73.
    expense_ratio_pct: float = Field(gt=0, le=5)
    exit_load: Text
    min_sip_inr: int = Field(gt=0)
    min_lumpsum_inr: int = Field(gt=0)
    riskometer: RiskLevel
    benchmark: Text
    fund_managers: list[Text] = Field(min_length=1)
    nav_inr: PositiveNumber
    nav_date: date
    fund_size_inr_crore: PositiveNumber
    lock_in: Text
    objective: Text
    tax: Text
    stamp_duty: Text
    launch_date: date
    isin: str = Field(pattern=r"^INF[A-Z0-9]{9}$")


class SchemeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheme_id: str
    scheme_name: str
    amc: Text
    source_url: str
    fetched_at: date
    facts: Facts

    @model_validator(mode="after")
    def check_dates(self):
        if not self.facts.launch_date <= self.facts.nav_date <= self.fetched_at:
            raise ValueError(
                "expected launch_date <= nav_date <= fetched_at, got "
                f"{self.facts.launch_date}, {self.facts.nav_date}, {self.fetched_at}"
            )
        return self


def validate_record(source: Source, record: dict, displayed_risk: str) -> SchemeRecord:
    """Check a parsed record against its types, the config and the visible page."""
    try:
        result = SchemeRecord.model_validate(record)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc']))}: {e['msg']} (got {e['input']!r})"
            if e["loc"]
            else e["msg"]  # whole-record checks have no field
            for e in error.errors()
        )
        raise IngestionError(f"{source.id}: {problems}") from error

    if result.scheme_name != source.scheme_name:
        raise IngestionError(
            f"{source.id}: scheme_name is {result.scheme_name!r} on the page "
            f"but {source.scheme_name!r} in sources.yaml"
        )
    if result.facts.riskometer != displayed_risk:
        raise IngestionError(
            f"{source.id}: riskometer is {result.facts.riskometer.value!r} in the data "
            f"but {displayed_risk!r} on the page"
        )
    return result
