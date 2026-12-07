export type NetworkId = bigint;

export function isMainnet(chainId: NetworkId): boolean {
  return chainId === 1n;
}

export function toHex(value: bigint): `0x${string}` {
  return `0x${value.toString(16)}`;
}
