"""Records and a fake LLM shared by the answer tests."""

from src.config import load_sources
from src.ingestion.validate import SchemeRecord

SOURCES = load_sources()
EQUITY_TAX = (
    "If you redeem within one year, returns are taxed at 20%. If you redeem after one year, "
    "returns exceeding Rs 1.25 lakh in a financial year are taxed at 12.5%."
)
SILVER_TAX = (
    "If you redeem within two years, returns are taxed as per your Income Tax slab. "
    "If you redeem after two years, returns are taxed at 12.5%."
)


def make_record(scheme_id="hdfc-mid-cap", **facts):
    source = next(s for s in SOURCES if s.id == scheme_id)
    return SchemeRecord.model_validate_json(
        SchemeRecord.model_construct(
            scheme_id=source.id,
            scheme_name=source.scheme_name,
            amc="HDFC Mutual Fund",
            source_url=source.url,
            fetched_at="2026-12-27",
            facts={
                "category": "Equity",
                "sub_category": "Mid Cap",
                "expense_ratio_pct": 0.73,
                "exit_load": "Exit load of 1% if redeemed within 1 year.",
                "min_sip_inr": 100,
                "min_lumpsum_inr": 5000,
                "riskometer": "Very High",
                "benchmark": "NIFTY Midcap 150 Total Return Index",
                "fund_managers": ["Chirag Setalvad", "Gopal Agrawal"],
                "nav_inr": 230.813,
                "nav_date": "2026-12-24",
                "fund_size_inr_crore": 109847.79,
                "lock_in": "not stated",
                "objective": "The scheme seeks to provide long-term capital appreciation.",
                "tax": EQUITY_TAX,
                "stamp_duty": "0.005% (from July 1st, 2020)",
                "launch_date": "2013-01-01",
                "isin": "INF179K01XQ0",
            }
            | facts,
        ).model_dump_json(warnings=False)
    )


class FakeLLM:
    """Gives the replies in order; an exception is raised instead of returned."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, system, user, schema=None):
        self.calls.append((system, user, schema))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
