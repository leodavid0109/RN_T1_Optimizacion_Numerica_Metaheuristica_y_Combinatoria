import csv

import pytest

from experiments.review_tsp_ptv_ap9 import REFERENCE, review


def test_matching_partial_fares_do_not_validate_full_journey_sum():
    with REFERENCE.open(encoding="utf-8", newline="") as stream:
        tariffs = {row["tariff_id"]: row for row in csv.DictReader(stream)}
    inspection = {"provider_total_excl_vat_eur": 18.43, "toll_sections": [
        {"displayName": label, "costs": [{"price": price, "currency": "EUR"}]}
        for label, price in [("A Coruña/A Barcala - Sigüeiro", 6.57), ("Sigüeiro - Santiago Norte", 1.86),
                             ("Santiago Norte - Santiago Sur", 3.76), ("Santiago Sur - Pontevedra Norte", 6.24)]]}
    result = review(inspection, tariffs)
    assert all(row["partial_fare_matches"] for row in result["rows"])
    assert result["provider_gross_eur"] == "22.30"
    assert result["standard_journey_reference_gross_eur"] == "16.35"
    assert result["difference_vs_standard_reference_eur"] == "5.95"
    assert not result["ready_to_expand_pilot"]
    assert result["operator_full_journey_confirmation"] is None


def test_different_sections_require_a_new_mapping():
    with pytest.raises(ValueError, match="emparejamiento"):
        review({"toll_sections": []}, {})
