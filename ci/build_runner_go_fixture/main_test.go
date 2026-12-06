package main

import "testing"

func TestAdd(t *testing.T) {
    if got := add(20, 22); got != 42 { t.Fatalf("add(20,22) = %d", got) }
}
