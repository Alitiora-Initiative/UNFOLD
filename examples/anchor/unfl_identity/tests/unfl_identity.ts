import { AnchorProvider, Program, setProvider } from "@anchor-lang/core";
import { PublicKey, SystemProgram } from "@solana/web3.js";
import { strict as assert } from "node:assert";
import { describe, it } from "mocha";
import idl from "../target/idl/unfl_identity.json";
import type { UnflIdentity } from "../target/types/unfl_identity";

const provider = AnchorProvider.env();
setProvider(provider);

const program = new Program(idl as UnflIdentity, provider);
const authority = provider.wallet.publicKey;
const [profile] = PublicKey.findProgramAddressSync(
  [Buffer.from("profile"), authority.toBuffer()],
  program.programId,
);

describe("unfl_identity", function () {
  this.timeout(100_000);

  it("creates, reads, updates, validates and closes the wallet-owned profile", async () => {
    const signature = await program.methods
      .createProfile("unfl-builder", "UNFL Builder", "https://example.com/profile.json")
      .accounts({
        authority,
        profile,
        systemProgram: SystemProgram.programId,
      })
      .rpc();

    assert.ok(signature.length > 40, "Anchor should return a transaction signature");

    const created = await program.account.identityProfile.fetch(profile);
    assert.equal(created.authority.toBase58(), authority.toBase58());
    assert.equal(created.handle, "unfl-builder");
    assert.equal(created.displayName, "UNFL Builder");

    await program.methods
      .updateProfile("unfl-engineer", "UNFL Engineer", "ipfs://bafybeigdyr")
      .accounts({ authority, profile })
      .rpc();

    const updated = await program.account.identityProfile.fetch(profile);
    assert.equal(updated.handle, "unfl-engineer");
    assert.equal(updated.displayName, "UNFL Engineer");
    assert.equal(updated.metadataUri, "ipfs://bafybeigdyr");

    await assert.rejects(
      program.methods
        .updateProfile("unfl-engineer", "UNFL Engineer", "javascript:alert(1)")
        .accounts({ authority, profile })
        .rpc(),
      "Program should reject unsupported metadata URI schemes",
    );

    await program.methods
      .closeProfile()
      .accounts({ authority, profile })
      .rpc();

    await assert.rejects(
      program.account.identityProfile.fetch(profile),
      "The profile account should no longer exist after owner close",
    );
  });
});
