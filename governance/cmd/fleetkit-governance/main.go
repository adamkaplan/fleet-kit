package main

import (
	"fmt"
	"os"
)

func main() {
	if len(os.Args) == 2 && os.Args[1] == "run" {
		fmt.Fprintln(os.Stderr, "governance service is not configured")
		os.Exit(2)
	}
	fmt.Fprintln(os.Stderr, "unknown command or subcommand")
	os.Exit(2)
}
