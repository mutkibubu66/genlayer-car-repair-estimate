/* Direct StudioNet deploy of CarRepairEstimateReview using genlayer-js
 * (bypasses the `genlayer` CLI, whose deploy command hangs after printing
 * the deployment parameters — a known issue, also documented in the
 * grant-review README). Mirrors the CLI's deploy flow step for step, with
 * a timestamp log line before/after every await so a hang is diagnosable.
 * Password is read from the file at runtime and never printed.
 * Fees: full distribution from `genlayer estimate-fees` (10x-floor budget,
 * feeValue 3154080000010352) — a bare executionBudgetPerRound alone leaves
 * the fee value at zero and the tx reverts with FeeValueMustBeNonZero.
 */
const fs = require("fs");
const path = require("path");
const { ethers } = require("ethers");
const { createClient, createAccount, chains } = require("genlayer-js");

const HOME = process.env.HOME;
const CONTRACT = path.join(HOME, "workspace/genlayer/car-repair-estimate/contracts/carrepairsestimate.py");
const OUT = path.join(HOME, "workspace/genlayer/car-repair-estimate/deploy-result.json");

const FEES = {
  distribution: {
    leaderTimeunitsAllocation: "100",
    validatorTimeunitsAllocation: "200",
    appealRounds: "0",
    executionBudgetPerRound: "788520000000000",
    executionConsumed: "0",
    totalMessageFees: "0",
    rotations: ["3"],
    maxPriceGenPerTimeUnit: "2",
    storageFeeMaxGasPrice: "300000000",
    receiptFeeMaxGasPrice: "300000000",
  },
  feeValue: "3154080000010352",
};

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

async function main() {
  const pw = fs
    .readFileSync(path.join(HOME, "workspace/genlayer/.builder-account-password"), "utf8")
    .replace(/[\r\n]+$/, "");
  const keystoreJson = fs.readFileSync(
    path.join(HOME, ".genlayer/keystores/genlayer-builder.json"),
    "utf8"
  );

  log("decrypting keystore...");
  const wallet = await withTimeout(
    ethers.Wallet.fromEncryptedJson(keystoreJson, pw),
    60000,
    "decrypt keystore"
  );
  log(`account: ${wallet.address}`);

  const account = createAccount(wallet.privateKey);
  const client = createClient({ chain: chains.studionet, account });
  log(`client created, chain: ${chains.studionet.name} id=${chains.studionet.id}`);

  log("getCurrentNonce...");
  const nonce = await withTimeout(
    client.getCurrentNonce({ address: account.address }),
    60000,
    "getCurrentNonce"
  );
  log(`nonce: ${nonce}`);

  const code = fs.readFileSync(CONTRACT, "utf8");
  log(`contract code read: ${code.length} chars`);

  log("deployContract...");
  const hash = await withTimeout(
    client.deployContract({ code, args: [], leaderOnly: false, fees: FEES }),
    300000,
    "deployContract"
  );
  log(`DEPLOY_TX_HASH: ${hash}`);

  log("waitForTransactionReceipt (decided)...");
  const receipt = await withTimeout(
    client.waitForTransactionReceipt({
      hash,
      retries: 100,
      interval: 5000,
      waitUntil: "decided",
      fullTransaction: true,
    }),
    900000,
    "waitForTransactionReceipt"
  );
  const contractAddress =
    receipt?.data?.contract_address ?? receipt?.txDataDecoded?.contractAddress ?? null;
  log(`CONTRACT_ADDRESS: ${contractAddress}`);
  log(`RECEIPT_STATUS: ${JSON.stringify(receipt?.status ?? receipt?.consensusStatus ?? null)}`);
  fs.writeFileSync(
    OUT,
    JSON.stringify({ deployTxHash: hash, contractAddress, receipt }, null, 2)
  );
  log(`result written to ${OUT}`);
}

main().catch((e) => {
  console.error(`FAILED: ${e && e.stack ? e.stack : e}`);
  process.exit(1);
});
