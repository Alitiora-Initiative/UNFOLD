// SPDX-License-Identifier: MIT
pragma solidity 0.8.39;

contract Counter {
    uint256 public number;

    function setNumber(uint256 next) external {
        number = next;
    }

    function increment() external {
        number += 1;
    }
}
