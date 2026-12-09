"""Integration tests for CarRepairEstimateReview against GLSim (localnet).

Full consensus: leader + validators run the real review flow.
"""

import json

from gltest import get_contract_factory
from gltest.assertions import tx_execution_succeeded

# GLSim has no real LLM key in this environment (no OPENAI/ANTHROPIC key), so
# the consensus review test drives the LLM through GLSim's per-transaction
# mock (validators[0].plugin_config.mock_response.response). The response is
# prose-wrapped JSON, as in the direct tests: GLSim's mock auto-parses a bare
# JSON string into a dict, which the v0.6 text decoder rejects.
MOCK_REVIEW_TEXT = "Review complete.\n" + json.dumps(
    {
        "verdict": "fair",
        "parts_pricing_score": 92,
        "labor_score": 88,
        "necessity_score": 95,
        "rationale": "Parts are priced near OEM list; labor is 1.5 hours at a typical rate; the brake job is genuinely needed at this mileage.",
    }
) + "\nEnd of review."

MOCK_LLM_CONTEXT = {
    "validators": [
        {
            "provider": "glsim",
            "model": "direct",
            "config": {},
            "plugin": "glsim",
            "plugin_config": {
                "mock_response": {
                    "response": {
                        ".*repair estimate fairness review.*": MOCK_REVIEW_TEXT,
                    }
                }
            },
        }
    ]
}

REVIEW_ID = "repair-int-001"
REVIEW_ARGS = [
    REVIEW_ID,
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
]


def test_register_and_count():
    factory = get_contract_factory("CarRepairEstimateReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_review(args=REVIEW_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    count = contract.get_review_count(args=[]).call()
    assert int(count) == 1

    review = contract.get_review(args=[REVIEW_ID]).call()
    assert "Toyota" in review["vehicle_make"]
    assert review["status"] == "pending"
    assert int(review["total_score"]) == 0


def test_review_reaches_consensus():
    factory = get_contract_factory("CarRepairEstimateReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_review(args=REVIEW_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.review_estimate(args=[REVIEW_ID]).transact(
        transaction_context=MOCK_LLM_CONTEXT
    )
    assert tx_execution_succeeded(receipt)

    review = contract.get_review(args=[REVIEW_ID]).call()
    assert review["status"] == "reviewed"
    assert int(review["total_score"]) == 275
    assert review["verdict"] == "fair"
    assert "Parts" in review["rationale"]


def test_duplicate_register_fails():
    factory = get_contract_factory("CarRepairEstimateReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_review(args=REVIEW_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.register_review(args=REVIEW_ARGS).transact()
    assert not tx_execution_succeeded(receipt)


def test_withdraw_review_flow():
    factory = get_contract_factory("CarRepairEstimateReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_review(args=REVIEW_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.withdraw_review(args=[REVIEW_ID]).transact()
    assert tx_execution_succeeded(receipt)

    review = contract.get_review(args=[REVIEW_ID]).call()
    assert review["status"] == "withdrawn"

    receipt = contract.review_estimate(args=[REVIEW_ID]).transact()
    assert not tx_execution_succeeded(receipt)


def test_close_review_flow():
    factory = get_contract_factory("CarRepairEstimateReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_review(args=REVIEW_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.close_review(args=[REVIEW_ID]).transact()
    assert tx_execution_succeeded(receipt)

    review = contract.get_review(args=[REVIEW_ID]).call()
    assert review["status"] == "closed"

    receipt = contract.review_estimate(args=[REVIEW_ID]).transact()
    assert not tx_execution_succeeded(receipt)
