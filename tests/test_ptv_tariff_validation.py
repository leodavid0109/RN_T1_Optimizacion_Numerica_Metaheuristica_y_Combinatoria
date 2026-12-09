from copy import deepcopy
from decimal import Decimal

import pytest

from experiments.validate_tsp_ptv_tariffs import compare_case, REFERENCE
from src.tsp.etl.ptv_collection import load_json


def case(section="A Coruña/A Barcala - Macenda", price=2.02):
    return {"system": "AUDASA", "section": section, "profile": "EUR_CAR", "country_code": "ES",
            "tariff_version": "2026-01 rate", "tariff_valid_from": "2026-01-01T00:00:00.000Z",
            "costs": [{"price": price, "currency": "EUR", "paymentMethods": ["CREDIT_CARD"]}]}


def test_cent_is_explained_by_net_rounding_and_original_stays_unchanged():
    source = case()
    before = deepcopy(source)
    reviewed = compare_case(source, load_json(REFERENCE), "2026-12-09T10:00:00+01:00")
    assert source == before
    assert reviewed["price_status"] == "NET_ROUNDING_COMPATIBLE"
    assert reviewed["reconstructed_gross_eur"] == "2.44"
    assert reviewed["official_gross_eur"] == "2.45"
    assert reviewed["approved_override_eur"] is None


def test_small_difference_is_not_automatically_accepted():
    reviewed = compare_case(case(price=2.03), load_json(REFERENCE), "2026-12-09")
    assert abs(Decimal(reviewed["difference_eur"])) < Decimal("0.10")
    assert reviewed["price_status"] == "PRICE_MISMATCH"


@pytest.mark.parametrize("section", ["Santiago Norte - Santiago Sur", "Santiago Sur - Santiago Norte"])
def test_santiago_row_match_does_not_certify_through_journey(section):
    reviewed = compare_case(case(section, 3.76), load_json(REFERENCE), "2026-12-09")
    assert reviewed["price_status"] == "GROSS_MATCH"
    assert reviewed["application_status"] == "CONDITIONAL_SANTIAGO_THROUGH_JOURNEY_REVIEW"
    assert reviewed["whole_journey_verified"] is False


@pytest.mark.parametrize("change", ["year", "profile", "currency", "subscription", "discount", "category", "vat"])
def test_incompatible_context_is_rejected(change):
    source, reference = case(), load_json(REFERENCE)
    departure = "2026-12-09"
    if change == "year":
        departure = "2027-01-01"
    elif change == "profile":
        source["profile"] = "EUR_TRUCK_40T"
    elif change == "currency":
        source["costs"][0]["currency"] = "USD"
    elif change == "subscription":
        source["costs"][0]["etcSubscriptions"] = ["VIA_T"]
    elif change == "discount":
        reference["discounts"] = "RECURRENCE"
    elif change == "category":
        reference["vehicle_category"] = "pesado"
    else:
        reference["vat_rate"] = "0.23"
    with pytest.raises(ValueError, match="incompatible"):
        compare_case(source, reference, departure)


def test_unmapped_ap9_section_does_not_fall_back_to_fuzzy_match():
    with pytest.raises(ValueError, match="no emparejada"):
        compare_case(case("Santiago - Pontevedra"), load_json(REFERENCE), "2026-12-09")


def test_other_operators_remain_pending():
    source = case()
    source["system"] = "ACEGA"
    reviewed = compare_case(source, load_json(REFERENCE), "2026-12-09")
    assert reviewed["price_status"] == "PENDING_OFFICIAL_TARIFF"
    assert reviewed["official_gross_eur"] is None
    assert reviewed["costs"] == source["costs"]
