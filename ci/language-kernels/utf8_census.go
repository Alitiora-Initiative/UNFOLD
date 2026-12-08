package main

import (
	"fmt"
	"io"
	"os"
	"unicode/utf8"
)

func main() {
	payload, err := io.ReadAll(os.Stdin)
	if err != nil {
		fmt.Fprintln(os.Stderr, "read")
		os.Exit(2)
	}
	if !utf8.Valid(payload) {
		fmt.Fprintln(os.Stderr, "invalid utf-8")
		os.Exit(1)
	}
	fmt.Printf("%d %d\n", len(payload), utf8.RuneCount(payload))
}
