// SPDX-License-Identifier: MIT
pragma solidity 0.8.39;

import {Counter} from "../src/Counter.sol";

contract CounterTest {
    function testSetNumber() public {
        Counter counter = new Counter();
        counter.setNumber(42);
        require(counter.number() == 42, "number was not stored");
    }

    function testIncrement() public {
        Counter counter = new Counter();
        counter.increment();
        require(counter.number() == 1, "counter did not increment");
    }
}
