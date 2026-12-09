import json

import pytest

MOCK_REVIEW = {
    "verdict": "fair",
    "parts_pricing_score": 92,
    "labor_score": 88,
    "necessity_score": 95,
    "rationale": "Parts are priced near OEM list; labor is 1.5 hours at a typical rate; the brake job is genuinely needed at this mileage.",
}


def _register(contract, review_id="repair-001"):
    return contract.register_review(
        review_id,
        "Toyota",
        "Corolla",
        "2018",
        "City Auto Care",
        "Front brake pads (OEM): $85; front brake rotors (pair): $120",
        "Brake pad and rotor replacement: 1.5 hours at $95/hr = $142.50",
        "$420 total (parts $205, labor $142.50, shop supplies and tax $72.50)",
        "2018 Toyota Corolla, 78,000 miles, front brakes squealing and "
        "pulsing. Shop recommends front brake pad and rotor replacement. "
        "Parts are OEM, labor is 1.5 hours at $95/hr. Total $420.",
        "",
    )


def _mock_sources(direct_vm):
    direct_vm.mock_llm(
        r".*repair estimate fairness review.*",
        # Deliberately wrapped in prose: direct-mode mocks auto-parse a bare
        # JSON string into a dict, which the v0.6 text decoder rejects; the
        # contract's defensive parser extracts the {...} block either way.
        "Review complete.\n" + json.dumps(MOCK_REVIEW) + "\nEnd of review.",
    )


def test_register_and_get(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/carrepairsestimate.py")
    direct_vm.sender = direct_alice

    _register(contract)
    assert contract.get_review_count() == 1
    review = contract.get_review("repair-001")
    assert "Toyota" in review["vehicle_make"]
    assert "Corolla" in review["vehicle_model"]
    assert review["status"] == "pending"
    assert review["total_score"] == 0
    assert review["verdict"] == "unreviewed"
    assert review["total_estimate"].startswith("$420")
    assert contract.get_review_ids() == ["repair-001"] or list(contract.get_review_ids()) == ["repair-001"]


def test_register_duplicate_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/carrepairsestimate.py")
    direct_vm.sender = direct_alice

    _register(contract)
    with direct_vm.expect_revert("already exists"):
        _register(contract)


def test_register_empty_review_id_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/carrepairsestimate.py")
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("must not be empty"):
        contract.register_review(
            "", "Toyota", "Corolla", "2018", "City Auto Care",
            "Pads: $85", "Labor: $142.50", "$420", "Brake job.", "",
        )


def test_register_no_estimate_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/carrepairsestimate.py")
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("Estimate text or estimate URL"):
        contract.register_review(
            "repair-no-est", "Toyota", "Corolla", "2018", "City Auto Care",
            "Pads: $85", "Labor: $142.50", "$420", "", "",
        )


def test_review_with_mocked_llm(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/carrepairsestimate.py")
    direct_vm.sender = direct_alice
    _mock_sources(direct_vm)

    _register(contract)
    result = contract.review_estimate("repair-001")

    assert result["verdict"] == "fair"
    assert result["parts_pricing_score"] == 92
    assert result["labor_score"] == 88
    assert result["necessity_score"] == 95
    assert result["total_score"] == 275

    review = contract.get_review("repair-001")
    assert review["status"] == "reviewed"
    assert review["total_score"] == 275
    assert review["verdict"] == "fair"
    assert "Parts" in review["rationale"]


def test_review_verdict_band_derived_when_llm_omits_it(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/carrepairsestimate.py")
    direct_vm.sender = direct_alice
    direct_vm.mock_llm(
        r".*repair estimate fairness review.*",
        "Review complete.\n" + json.dumps({
            "parts_pricing_score": 30,
            "labor_score": 40,
            "necessity_score": 35,
            "rationale": "Parts are marked up 3x over retail; labor hours are padded; the estimate adds an unrelated transmission flush.",
        }) + "\nEnd of review.",
    )

    _register(contract)
    result = contract.review_estimate("repair-001")

    assert result["total_score"] == 105
    assert result["verdict"] == "overpriced"


def test_review_unknown_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/carrepairsestimate.py")
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("Unknown review"):
        contract.review_estimate("repair-missing")


def test_close_review_owner_only(direct_vm, direct_deploy, direct_alice, direct_bob):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/carrepairsestimate.py")
    _register(contract)

    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("Only owner"):
        contract.close_review("repair-001")

    direct_vm.sender = direct_alice
    contract.close_review("repair-001")
    assert contract.get_review("repair-001")["status"] == "closed"

    with direct_vm.expect_revert("already closed"):
        contract.close_review("repair-001")

    with direct_vm.expect_revert("is closed"):
        contract.review_estimate("repair-001")


def test_withdraw_review_submitter_only(direct_vm, direct_deploy, direct_alice, direct_bob):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/carrepairsestimate.py")
    _register(contract)

    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("Only the submitter"):
        contract.withdraw_review("repair-001")

    direct_vm.sender = direct_alice
    contract.withdraw_review("repair-001")
    assert contract.get_review("repair-001")["status"] == "withdrawn"

    with direct_vm.expect_revert("is withdrawn"):
        contract.review_estimate("repair-001")

    with direct_vm.expect_revert("Only an open review"):
        contract.withdraw_review("repair-001")
