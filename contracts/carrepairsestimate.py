# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }

"""CarRepairEstimateReview - auto repair estimate fairness review by GenLayer consensus.

A car owner wants to know whether a repair shop's estimate is fair before
authorising the work. Anyone registers an estimate review with the vehicle
(make, model, year), the shop name, the itemized parts and labor lines, the
total estimate and the estimate text and/or a URL to the estimate. Anyone
triggers a review. The leader fetches the estimate (stored text, plus the
linked page when a URL is given) and an LLM reviews its fairness, returning
strict JSON with a verdict (fair / needs_revision / overpriced), scores
0-100 for parts-pricing fairness, labor fairness and work necessity, and a
short rationale; the total is the deterministic sum of the three scores
(0-300). Every validator independently re-fetches the same estimate and
re-runs the review; consensus accepts only when the verdict matches exactly
AND the total scores agree within +/-10 points, so no single leader can set
a verdict alone. The owner can close a review; the submitter can withdraw
their own open review. No money moves in this contract - no GEN transfers,
no payments.

Written for the GenLayer v0.6 SDK (py-genlayer:kzybg95x...): storage types and
the storage decorator come from genlayer.storage, the sender is
gl.message.sender_address, and consensus uses gl.vm.run_nondet.
"""

import json
import re
from dataclasses import dataclass

import genlayer as gl
from genlayer import Address, u256
from genlayer.storage import DynArray, TreeMap, allow as allow_storage

ERROR_EXPECTED = "[EXPECTED]"
ERROR_EXTERNAL = "[EXTERNAL]"
ERROR_TRANSIENT = "[TRANSIENT]"
ERROR_LLM = "[LLM_ERROR]"

MAX_EVIDENCE_CHARS = 6000
PAGE_CHARS = 6000

VERDICTS = ("fair", "needs_revision", "overpriced")


def _verdict_band(total: int) -> str:
    if total >= 240:
        return "fair"
    if total >= 150:
        return "needs_revision"
    return "overpriced"


def _clamp_score(value: int) -> int:
    if value < 0:
        return 0
    if value > 100:
        return 100
    return value


def _parse_score(analysis: dict, key: str, alts: tuple) -> int:
    """Extract one 0-100 score from an LLM response, defensively."""
    raw = analysis.get(key)
    if raw is None:
        for alt in alts:
            if alt in analysis:
                raw = analysis[alt]
                break
    if raw is None:
        raise gl.vm.UserError(f"{ERROR_LLM} Missing '{key}'. Keys: {list(analysis.keys())}")
    try:
        return _clamp_score(int(round(float(str(raw).strip()))))
    except (ValueError, TypeError):
        raise gl.vm.UserError(f"{ERROR_LLM} Non-numeric '{key}': {raw}")


def _parse_review(analysis) -> dict:
    """Parse verdict, three scores and rationale from an LLM response."""
    if isinstance(analysis, str):
        first = analysis.find("{")
        last = analysis.rfind("}")
        if first < 0 or last < 0 or last <= first:
            raise gl.vm.UserError(f"{ERROR_LLM} LLM returned no JSON object")
        text = analysis[first : last + 1]
        text = re.sub(r",(?!\s*?[\{\[\"\'\w])", "", text)
        try:
            analysis = json.loads(text)
        except Exception as e:
            raise gl.vm.UserError(f"{ERROR_LLM} LLM JSON unparseable: {e}")
    if not isinstance(analysis, dict):
        raise gl.vm.UserError(f"{ERROR_LLM} Non-dict LLM response: {type(analysis)}")
    parts_pricing_score = _parse_score(analysis, "parts_pricing_score", ("parts_pricing_fairness", "parts_pricing", "parts"))
    labor_score = _parse_score(analysis, "labor_score", ("labor_fairness", "labor"))
    necessity_score = _parse_score(analysis, "necessity_score", ("work_necessity", "necessity"))
    total = parts_pricing_score + labor_score + necessity_score
    verdict = analysis.get("verdict", "")
    if verdict is None:
        verdict = ""
    verdict = str(verdict).strip().lower()
    if verdict not in VERDICTS:
        verdict = _verdict_band(total)
    rationale = analysis.get("rationale", "")
    if rationale is None:
        rationale = ""
    rationale = str(rationale)[:500]
    return {
        "verdict": verdict,
        "parts_pricing_score": parts_pricing_score,
        "labor_score": labor_score,
        "necessity_score": necessity_score,
        "total_score": total,
        "rationale": rationale,
    }


def _result_message(res) -> str:
    """Message text of a leader Result (UserError carries .data, VMError .message)."""
    if hasattr(res, "data"):
        return str(res.data)
    if hasattr(res, "message"):
        return str(res.message)
    return str(res)


def _handle_leader_error(leaders_res, leader_fn) -> bool:
    leader_msg = _result_message(leaders_res)
    try:
        leader_fn()
        return False
    except gl.vm.UserError as e:
        validator_msg = str(e.data) if hasattr(e, "data") else str(e)
        if validator_msg.startswith(ERROR_EXPECTED) or validator_msg.startswith(ERROR_EXTERNAL):
            return validator_msg == leader_msg
        if validator_msg.startswith(ERROR_TRANSIENT) and leader_msg.startswith(ERROR_TRANSIENT):
            return True
        return False
    except Exception:
        return False


@allow_storage
@dataclass
class CarRepairEstimate:
    submitter: Address
    vehicle_make: str
    vehicle_model: str
    vehicle_year: str
    shop_name: str
    parts_lines: str
    labor_lines: str
    total_estimate: str
    estimate_text: str
    estimate_url: str
    status: str
    verdict: str
    parts_pricing_score: u256
    labor_score: u256
    necessity_score: u256
    total_score: u256
    rationale: str


class CarRepairEstimateReview(gl.contract.Contract):
    owner: Address
    reviews: TreeMap[str, CarRepairEstimate]
    review_ids: DynArray[str]
    review_count: u256

    def __init__(self):
        self.owner = gl.message.sender_address
        self.review_count = u256(0)

    def _fetch_page(self, url: str) -> str:
        """Fetch one URL, classifying failures for consensus."""
        res = gl.nondet.web.get(url)
        if res.status == 200:
            pass
        elif 400 <= res.status < 500:
            raise gl.vm.UserError(f"{ERROR_EXTERNAL} URL returned {res.status}: {url}")
        else:
            raise gl.vm.UserError(f"{ERROR_TRANSIENT} URL returned {res.status}: {url}")
        try:
            return res.body.decode("utf-8", errors="ignore")[:PAGE_CHARS]
        except Exception:
            raise gl.vm.UserError(f"{ERROR_TRANSIENT} Page undecodable: {url}")

    @gl.public.write
    def register_review(
        self,
        review_id: str,
        vehicle_make: str,
        vehicle_model: str,
        vehicle_year: str,
        shop_name: str,
        parts_lines: str,
        labor_lines: str,
        total_estimate: str,
        estimate_text: str,
        estimate_url: str,
    ) -> str:
        if review_id is None or review_id.strip() == "":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} review_id must not be empty")
        if vehicle_make is None or vehicle_make.strip() == "":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} vehicle_make must not be empty")
        if review_id in self.reviews:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Review already exists: {review_id}")
        has_estimate = estimate_text.strip() != "" or estimate_url.strip() != ""
        if not has_estimate:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Estimate text or estimate URL is required")
        review = CarRepairEstimate(
            submitter=gl.message.sender_address,
            vehicle_make=vehicle_make,
            vehicle_model=vehicle_model,
            vehicle_year=vehicle_year,
            shop_name=shop_name,
            parts_lines=parts_lines,
            labor_lines=labor_lines,
            total_estimate=total_estimate,
            estimate_text=estimate_text,
            estimate_url=estimate_url,
            status="pending",
            verdict="unreviewed",
            parts_pricing_score=u256(0),
            labor_score=u256(0),
            necessity_score=u256(0),
            total_score=u256(0),
            rationale="",
        )
        self.reviews[review_id] = review
        self.review_ids.append(review_id)
        self.review_count = self.review_count + u256(1)
        return review_id

    @gl.public.write
    def review_estimate(self, review_id: str) -> dict:
        if review_id not in self.reviews:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown review: {review_id}")
        review = self.reviews[review_id]
        if review.status == "closed":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Review is closed: {review_id}")
        if review.status == "withdrawn":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Review is withdrawn: {review_id}")
        # Copy plain values out of storage: the nondet closures must only
        # capture plain data, never a storage-backed object.
        vehicle_make = review.vehicle_make
        vehicle_model = review.vehicle_model
        vehicle_year = review.vehicle_year
        shop_name = review.shop_name
        parts_lines = review.parts_lines
        labor_lines = review.labor_lines
        total_estimate = review.total_estimate
        estimate_text = review.estimate_text
        estimate_url = review.estimate_url

        def leader_fn():
            evidence_parts = []
            evidence_parts.append("VEHICLE:\n" + (vehicle_make + " " + vehicle_model + " " + vehicle_year)[:MAX_EVIDENCE_CHARS])
            if shop_name.strip() != "":
                evidence_parts.append("REPAIR SHOP:\n" + shop_name[:MAX_EVIDENCE_CHARS])
            if parts_lines.strip() != "":
                evidence_parts.append("ITEMIZED PARTS:\n" + parts_lines[:MAX_EVIDENCE_CHARS])
            if labor_lines.strip() != "":
                evidence_parts.append("ITEMIZED LABOR:\n" + labor_lines[:MAX_EVIDENCE_CHARS])
            if total_estimate.strip() != "":
                evidence_parts.append("TOTAL ESTIMATE:\n" + total_estimate[:MAX_EVIDENCE_CHARS])
            if estimate_text.strip() != "":
                evidence_parts.append("ESTIMATE TEXT:\n" + estimate_text[:MAX_EVIDENCE_CHARS])
            if estimate_url.strip() != "":
                page = self._fetch_page(estimate_url)
                evidence_parts.append("ESTIMATE FETCHED FROM URL:\n" + page)
            if len(evidence_parts) == 0:
                raise gl.vm.UserError(f"{ERROR_EXPECTED} No estimate could be retrieved for {review_id}")
            evidence = "\n\n".join(evidence_parts)
            prompt = (
                "Car repair estimate fairness review. Judge whether "
                "this repair estimate is fair to the car owner, using only "
                "the evidence below. Score each area 0-100. Parts-pricing "
                "fairness: a high score when parts are priced near typical "
                "retail or OEM list prices; a low score when parts are "
                "marked up far above market prices or cheap aftermarket "
                "parts are billed at OEM prices. Labor fairness: a high "
                "score when labor hours match standard flat-rate times and "
                "the hourly rate is typical for the area; a low score when "
                "hours are padded or the rate is far above the local norm. "
                "Work necessity: a high score when every listed job is "
                "genuinely needed for the stated symptom and mileage; a "
                "low score when the estimate adds unrelated or premature "
                "work. Verdict: fair if the total is >= 240, "
                "needs_revision if >= 150, otherwise overpriced. "
                "Return ONLY strict JSON with the verdict, the three scores "
                "and a short rationale: "
                '{"verdict": "fair", "parts_pricing_score": 0, "labor_score": 0, '
                '"necessity_score": 0, "rationale": "..."}.\n\n'
                f"EVIDENCE:\n{evidence}"
            )
            analysis = gl.nondet.exec_prompt(prompt, response_format="text")
            # NOTE: response_format="text" (not "json") on purpose. The v0.6
            # SDK decodes a "json" response by json.loads-ing text, while the
            # direct-test mocks auto-parse JSON strings into dicts, so the two
            # disagree; _parse_review defensively handles both str and dict,
            # and works identically against the live LLM either way.
            return _parse_review(analysis)

        def validator_fn(leaders_res: gl.vm.Result) -> bool:
            if not isinstance(leaders_res, gl.vm.Return):
                return _handle_leader_error(leaders_res, leader_fn)
            validator_result = leader_fn()
            leader_total = leaders_res.calldata["total_score"]
            validator_total = validator_result["total_score"]
            if leader_total > validator_total + 10 or leader_total < validator_total - 10:
                return False
            if leaders_res.calldata["verdict"] != validator_result["verdict"]:
                return False
            return True

        result = gl.vm.run_nondet(leader_fn, validator_fn)
        review = self.reviews[review_id]
        review.verdict = result["verdict"]
        review.parts_pricing_score = u256(result["parts_pricing_score"])
        review.labor_score = u256(result["labor_score"])
        review.necessity_score = u256(result["necessity_score"])
        review.total_score = u256(result["total_score"])
        review.rationale = result["rationale"]
        review.status = "reviewed"
        self.reviews[review_id] = review
        return result

    @gl.public.write
    def close_review(self, review_id: str) -> None:
        if gl.message.sender_address != self.owner:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Only owner can close reviews")
        if review_id not in self.reviews:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown review: {review_id}")
        review = self.reviews[review_id]
        if review.status == "closed":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Review already closed: {review_id}")
        review.status = "closed"
        self.reviews[review_id] = review

    @gl.public.write
    def withdraw_review(self, review_id: str) -> None:
        if review_id not in self.reviews:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown review: {review_id}")
        review = self.reviews[review_id]
        if gl.message.sender_address != review.submitter:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Only the submitter can withdraw a review")
        if review.status != "pending":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Only an open review can be withdrawn: {review_id}")
        review.status = "withdrawn"
        self.reviews[review_id] = review

    @gl.public.view
    def get_review(self, review_id: str) -> dict:
        if review_id not in self.reviews:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown review: {review_id}")
        review = self.reviews[review_id]
        return {
            "review_id": review_id,
            "submitter": review.submitter.as_hex,
            "vehicle_make": review.vehicle_make,
            "vehicle_model": review.vehicle_model,
            "vehicle_year": review.vehicle_year,
            "shop_name": review.shop_name,
            "parts_lines": review.parts_lines,
            "labor_lines": review.labor_lines,
            "total_estimate": review.total_estimate,
            "estimate_text": review.estimate_text,
            "estimate_url": review.estimate_url,
            "status": review.status,
            "verdict": review.verdict,
            "parts_pricing_score": int(review.parts_pricing_score),
            "labor_score": int(review.labor_score),
            "necessity_score": int(review.necessity_score),
            "total_score": int(review.total_score),
            "rationale": review.rationale,
        }

    @gl.public.view
    def get_review_count(self) -> u256:
        return self.review_count

    @gl.public.view
    def get_review_ids(self) -> DynArray[str]:
        return self.review_ids
