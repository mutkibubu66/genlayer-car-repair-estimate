# CarRepairEstimateReview — GenLayer Intelligent Contract

Car repair estimate fairness review by GenLayer consensus. A car owner
wants to know whether a repair shop's estimate is fair before authorising
the work. Anyone registers a review with the vehicle (make, model, year),
the shop name, the itemized parts and labor lines, the total estimate and
the estimate text and/or a URL to the estimate. Anyone triggers a review.
The leader fetches the estimate (stored text, plus the linked page when a
URL is given) and an LLM reviews its fairness, returning strict JSON with a
verdict (`fair` / `needs_revision` / `overpriced`), scores 0–100 for
parts-pricing fairness, labor fairness and work necessity, and a short
rationale; the total is the deterministic sum of the three scores (0–300).
Every validator independently re-fetches the same estimate and re-runs the
review; consensus accepts only when the verdict matches exactly **and**
the total scores agree within ±10 points, so no single leader can set a
verdict alone. The owner can close a review; the submitter can withdraw
their own open review. No money moves in this contract — no GEN transfers,
no payments.

## Deployed on StudioNet

- **Contract address:** `0xa62b8C354b77E78A44a1caf5Fa94441F5Da72a3a`
- **Deploy tx hash:** `0xd096eab13417020e8205f5b2d181728b13c3fc96066678eba6647bbf6164e3b2`
- **Consensus:** ACCEPTED
- **Deployer:** `genlayer-builder` (`0x964a26eae6b98b0b14de7e42175110f50d6e5559`)
- **Deployed:** 2026-12-09 (GenLayer StudioNet, runner
  `py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0`)

## Live consensus proof (2026-12-09)

Review `repair-live-001` (2018 Toyota Corolla, 78,000 miles, front brake
pad + rotor replacement at City Auto Care — parts $205, labor 1.5 hours at
$95/hr = $142.50, total $420) was registered and reviewed on-chain:

- Register tx
  (`0x7963b52fa3cbb2419cb986eb247d7528d110c4ddc8c7ca98e6dc6376dbb79c96`)
  — consensus ACCEPTED.
- Review tx
  (`0x889d9c1d6877c2512bf0b6d6739eaa088a93f44ab53113491d1a3c4ddc9a67ba`)
  — consensus ACCEPTED on the first attempt: **verdict `fair`, total 285 /
  300** (parts pricing 90, labor 95, necessity 100), stored on-chain with
  the leader's rationale ("OEM front brake pads and rotors priced at $205
  are very reasonable, labor of 1.5 hours at $95/hr is standard and fairly
  priced, and the brake replacement is entirely necessary for the reported
  squealing and pulsing at 78,000 miles.").

## How it works

- `register_review(...)` — register a repair estimate review with 10
  string fields (review id, vehicle make, vehicle model, vehicle year,
  shop name, itemized parts lines, itemized labor lines, total estimate,
  estimate text, estimate URL). Estimate text or a URL is required;
  duplicate ids revert.
- `review_estimate(review_id)` — leader fetches the estimate (and the
  linked page when a URL is given) and prompts the LLM for strict JSON
  verdict + three scores + rationale; a custom validator re-runs the
  review and accepts only on exact verdict match and total within ±10.
  Errors are classified `[EXPECTED]` / `[EXTERNAL]` / `[TRANSIENT]` /
  `[LLM_ERROR]` for consensus on failure paths. If the LLM omits the
  verdict, the band is derived deterministically from the total (fair ≥
  240, needs_revision ≥ 150, otherwise overpriced).
- `close_review(review_id)` — owner only.
- `withdraw_review(review_id)` — submitter only, while the review is still
  open (pending).
- `get_review(review_id)`, `get_review_count()`,
  `get_review_ids()` — read-only views.

## Tests

- Lint: `genvm-lint check contracts/carrepairsestimate.py` — AST 3/3 clean.
  (genvm-lint 0.11.0 cannot validate v0.6 runners — it looks for a `.tar`
  bundle while v0.6 runners ship as `.zip` — so the `validate` step reports
  `E101 Failed to load SDK`; AST lint + the tests below are the effective
  validation.)
- Direct mode: 9 tests, all passing — `pytest tests/direct/`
- GLSim integration (localnet, full consensus): 5 tests, all passing —
  `gltest tests/integration/ -v -s --network localnet` (start GLSim first:
  `.venv/bin/glsim --port 4000 --validators 5`)

Known tooling notes (v0.6, December 2026):

- The v0.6 SDK renamed several APIs vs the older skill docs:
  `gl.contract.Contract` (not `gl.Contract`), `gl.message.sender_address`
  (not `sender_account`), `gl.vm.run_nondet` (not `run_nondet_unsafe`),
  storage types + decorator from `genlayer.storage`
  (`TreeMap`, `DynArray`, `allow`, aliased here as `allow_storage`), and
  `gl.vm.UserError` carries its message in `.data`, not `.message`.
- The contract uses `response_format="text"` with a defensive JSON parser:
  in direct mode, `mock_llm` auto-parses a bare JSON string into a dict,
  which the v0.6 SDK's JSON decoder rejects; text + defensive parsing works
  identically against the live LLM either way.
- glsim (genlayer-test ≤ 0.30.2) has a calldata bug: it looks for the method
  name under the `"method"` key, but the v0.6 protocol puts it under the `""`
  key. The local venv's glsim is patched (`cd.get("method") or cd.get("")`)
  so integration tests pass; the contract itself is unaffected and deploys
  fine on StudioNet.
- StudioNet is fee-charging since v0.6: deploy/write with a full fee
  distribution (a bare `executionBudgetPerRound` alone leaves the fee value
  at zero and the tx reverts with `FeeValueMustBeNonZero`). For this
  contract the deploy, register and review all used a 10×-floor budget
  (788,520,000,000,000; fee deposit 3,154,080,000,010,352).
- `genlayer deploy` (CLI 0.40.3) does not accept a piped keystore password
  in this environment ("Invalid password" on stdin pipe) and is documented
  to hang after printing deployment parameters. Deploy via
  [`deploy_direct.cjs`](deploy_direct.cjs) instead, which calls `genlayer-js`
  directly (`NODE_PATH=deploy-tools/node_modules node deploy_direct.cjs`).
  `live_review.cjs` does the same for the register/review writes
  (`NODE_PATH=deploy-tools/node_modules node live_review.cjs <register|review|read> --fees '<json>'`).
  Note: `@genlayer/cli` does not exist on npm — the CLI package is
  `genlayer` (`npm install -g genlayer@0.40.3`).

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm install -g genlayer@0.40.3
```

Deploy (StudioNet, gasless apart from the Studio fee deposit):

```bash
NODE_PATH=deploy-tools/node_modules node deploy_direct.cjs
```
