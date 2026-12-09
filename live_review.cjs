/* Live on-chain review for CarRepairEstimateReview on StudioNet.
 * Steps: register | review | read
 * Password is read from the file at runtime and never printed.
 * Fees are passed as JSON via --fees (full distribution + feeValue from
 * `genlayer estimate-fees`, same as the deploy).
 * CONTRACT is filled in from deploy-result.json after deploy.
 */
const fs = require("fs");
const path = require("path");
const { ethers } = require("ethers");
const { createClient, createAccount, chains } = require("genlayer-js");

const HOME = process.env.HOME;
const DEPLOY_RESULT = path.join(HOME, "workspace/genlayer/car-repair-estimate/deploy-result.json");
const CONTRACT = JSON.parse(fs.readFileSync(DEPLOY_RESULT, "utf8")).contractAddress;
const OUT = path.join(HOME, "workspace/genlayer/car-repair-estimate/live-review-result.json");

const CASE_ARGS = [
  "repair-live-001",
  "Toyota",
  "Corolla",
  "2018",
  "City Auto Care",
  "Front brake pads (OEM): $85; front brake rotors (pair): $120",
  "Brake pad and rotor replacement: 1.5 hours at $95/hr = $142.50",
  "$420 total (parts $205, labor $142.50, shop supplies and tax $72.50)",
  "2018 Toyota Corolla, 78,000 miles, front brakes squealing and "
    + "pulsing. Shop recommends front brake pad and rotor replacement. "
    + "Parts are OEM, labor is 1.5 hours at $95/hr. Total $420.",
  "",
];

function log(msg) {
  console.log(`[${new Date().toISOString()}] ${msg}`);
}

function withTimeout(promise, ms, label) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`TIMEOUT after ${ms}ms: ${label}`)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

function parseFees(argv) {
  const i = argv.indexOf("--fees");
  if (i < 0) throw new Error("--fees JSON required");
  return JSON.parse(argv[i + 1]);
}

async function main() {
  const step = process.argv[2];
  const pw = fs
    .readFileSync(path.join(HOME, "workspace/genlayer/.builder-account-password"), "utf8")
    .replace(/[\r\n]+$/, "");
  const keystoreJson = fs.readFileSync(
    path.join(HOME, ".genlayer/keystores/genlayer-builder.json"),
    "utf8"
  );
  const wallet = await withTimeout(
    ethers.Wallet.fromEncryptedJson(keystoreJson, pw),
    60000,
    "decrypt keystore"
  );
  const account = createAccount(wallet.privateKey);
  const client = createClient({ chain: chains.studionet, account });
  log(`account: ${wallet.address} chain: ${chains.studionet.name} contract: ${CONTRACT}`);

  if (step === "read") {
    const kase = await withTimeout(
      client.readContract({ address: CONTRACT, functionName: "get_review", args: ["repair-live-001"] }),
      60000,
      "read get_review"
    );
    log(`CASE: ${JSON.stringify(kase)}`);
    const count = await client.readContract({ address: CONTRACT, functionName: "get_review_count", args: [] });
    log(`COUNT: ${count}`);
    return;
  }

  const fees = parseFees(process.argv);
  const method = step === "register" ? "register_review" : "review_estimate";
  const args = step === "register" ? CASE_ARGS : ["repair-live-001"];
  log(`${method}...`);
  const hash = await withTimeout(
    client.writeContract({ address: CONTRACT, functionName: method, args, value: 0n, fees }),
    300000,
    method
  );
  log(`TX_HASH: ${hash}`);
  const receipt = await withTimeout(
    client.waitForTransactionReceipt({ hash, retries: 100, interval: 5000, waitUntil: "decided", fullTransaction: true }),
    900000,
    "waitForTransactionReceipt"
  );
  const status = receipt?.consensus_history?.latestDecision?.status ?? receipt?.status ?? null;
  log(`CONSENSUS: ${status}`);
  log(`RECEIPT: ${JSON.stringify(receipt).slice(0, 2000)}`);
  const prev = fs.existsSync(OUT) ? JSON.parse(fs.readFileSync(OUT, "utf8")) : {};
  prev[step] = { txHash: hash, consensus: status };
  fs.writeFileSync(OUT, JSON.stringify(prev, null, 2));
  if (step === "review") {
    const kase = await withTimeout(
      client.readContract({ address: CONTRACT, functionName: "get_review", args: ["repair-live-001"] }),
      60000,
      "read get_review"
    );
    log(`CASE: ${JSON.stringify(kase)}`);
    prev.case = kase;
    fs.writeFileSync(OUT, JSON.stringify(prev, null, 2));
  }
}

main().catch((e) => {
  console.error(`FAILED: ${e && e.stack ? e.stack : e}`);
  process.exit(1);
});
