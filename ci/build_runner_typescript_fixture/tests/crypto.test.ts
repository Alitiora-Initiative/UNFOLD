import { createAndVerifySignature, sha256Hex } from "../src/crypto";

async function runCryptoChecks(): Promise<void> {
  const hash = await sha256Hex("abc");
  if (hash !== "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad") {
    throw new Error("SHA-256 known-answer test failed");
  }
  if (!(await createAndVerifySignature("UNFOLD local crypto test"))) {
    throw new Error("P-256 Web Crypto sign/verify test failed");
  }
  console.log("PASS: TypeScript Web Crypto SHA-256 and ECDSA sign/verify");
}

void runCryptoChecks().catch((error: unknown) => {
  console.error(error);
  process.exitCode = 1;
});
