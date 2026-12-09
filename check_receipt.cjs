/* One-shot receipt check for a StudioNet tx (no wait loop). */
const fs = require("fs");
const path = require("path");
const { ethers } = require("ethers");
const { createClient, createAccount, chains } = require("genlayer-js");

const HOME = process.env.HOME;
const HASH = process.argv[2];

async function main() {
  const pw = fs
    .readFileSync(path.join(HOME, "workspace/genlayer/.builder-account-password"), "utf8")
    .replace(/[\r\n]+$/, "");
  const keystoreJson = fs.readFileSync(
    path.join(HOME, ".genlayer/keystores/genlayer-builder.json"),
    "utf8"
  );
  const wallet = await ethers.Wallet.fromEncryptedJson(keystoreJson, pw);
  const account = createAccount(wallet.privateKey);
  const client = createClient({ chain: chains.studionet, account });
  const receipt = await client.waitForTransactionReceipt({
    hash: HASH,
    retries: 1,
    interval: 1000,
    waitUntil: "decided",
    fullTransaction: true,
  });
  const r = receipt || {};
  console.log(JSON.stringify({
    status: r.status ?? null,
    consensusStatus: r.consensusStatus ?? null,
    latestDecision: r.consensus_history?.latestDecision ?? null,
    txExecutionResult: r.txExecutionResult ?? null,
    txExecutionResultName: r.txExecutionResultName ?? null,
    votes: r.consensus_data?.votes ?? null,
    result: r.result ?? null,
  }, null, 2));
}

main().catch((e) => {
  console.error(`FAILED: ${e && e.stack ? e.stack : e}`);
  process.exit(1);
});
