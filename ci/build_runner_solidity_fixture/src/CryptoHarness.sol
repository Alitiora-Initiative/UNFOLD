// SPDX-License-Identifier: MIT
pragma solidity 0.8.39;

contract CryptoHarness {
    function keccak(bytes calldata input) external pure returns (bytes32) {
        return keccak256(input);
    }

    function recover(bytes32 digest, uint8 v, bytes32 r, bytes32 s)
        external
        pure
        returns (address)
    {
        return ecrecover(digest, v, r, s);
    }
}
