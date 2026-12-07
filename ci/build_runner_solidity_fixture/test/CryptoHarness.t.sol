// SPDX-License-Identifier: MIT
pragma solidity 0.8.39;

import "../src/CryptoHarness.sol";

contract CryptoHarnessTest {
    function testKeccak256EmptyVector() public pure {
        require(
            keccak256("") ==
                0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470,
            "keccak known-answer vector mismatch"
        );
    }

    function testContractKeccakAndEcrecoverEntryPoint() public {
        CryptoHarness harness = new CryptoHarness();
        require(
            harness.keccak(bytes("")) ==
                0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470,
            "contract keccak mismatch"
        );
        require(harness.recover(bytes32(0), 27, bytes32(0), bytes32(0)) == address(0));
    }
}
