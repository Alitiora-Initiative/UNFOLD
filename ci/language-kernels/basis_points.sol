// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

library BasisPoints {
    error BpsOutOfRange();

    function share(uint256 amount, uint256 bps) internal pure returns (uint256) {
        if (bps > 10000) revert BpsOutOfRange();
        return amount * bps / 10000;
    }
}
