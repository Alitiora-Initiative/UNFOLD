import { AnchorProvider, Program, setProvider } from "@anchor-lang/core";
import { PublicKey, SystemProgram } from "@solana/web3.js";
import idl from "../target/idl/unfl_identity.json" with { type: "json" };
import type { UnflIdentity } from "../target/types/unfl_identity";

// The generated Anchor IDL provides the typed instruction and account interface.
// Signing is delegated to the wallet configured in AnchorProvider; this client
// never reads or stores a private key.
const provider = AnchorProvider.env();
setProvider(provider);

const program = new Program(idl as UnflIdentity, provider);
const authority = provider.wallet.publicKey;

const [profile] = PublicKey.findProgramAddressSync(
  [Buffer.from("profile"), authority.toBuffer()],
  program.programId,
);

export async function createUnflProfile(
  handle: string,
  displayName: string,
  metadataUri = "",
): Promise<string> {
  return program.methods
    .createProfile(handle, displayName, metadataUri)
    .accounts({
      authority,
      profile,
      systemProgram: SystemProgram.programId,
    })
    .rpc();
}

export async function updateUnflProfile(
  handle: string,
  displayName: string,
  metadataUri = "",
): Promise<string> {
  return program.methods
    .updateProfile(handle, displayName, metadataUri)
    .accounts({ authority, profile })
    .rpc();
}

export async function readUnflProfile() {
  return program.account.identityProfile.fetch(profile);
}

export async function closeUnflProfile(): Promise<string> {
  return program.methods
    .closeProfile()
    .accounts({ authority, profile })
    .rpc();
}
