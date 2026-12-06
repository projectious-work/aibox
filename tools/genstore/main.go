// Command genstore generates and verifies the embedded knowledge store of
// operator-interface@v1 (OI-055, OI-056): the guide index, the topic bodies,
// the template index, the template files and the schema copies.
//
//	genstore --source internal/knowledge/source.json --root . --out internal/knowledge/embedded
//	genstore --check --source ... --root . --out ...
//
// Without --check it writes the files; with --check it writes nothing and
// fails with the drift reason of store.driftReasons. The exit code is 1 for a
// failure and 2 for a usage error.
package main

import (
	"flag"
	"fmt"
	"os"
	"strings"

	"github.com/projectious-work/aibox/internal/knowledge"
)

func main() {
	var source, root, out, version string
	var check bool
	flag.StringVar(&source, "source", "internal/knowledge/source.json", "the source manifest")
	flag.StringVar(&root, "root", ".", "the directory the source paths are relative to")
	flag.StringVar(&out, "out", "internal/knowledge/embedded", "the generated store directory")
	flag.StringVar(&version, "version", knowledge.SourceVersion, "the product version of the generated indexes")
	flag.BoolVar(&check, "check", false, "verify that the committed store is current; write nothing")
	flag.Parse()
	if flag.NArg() != 0 {
		fmt.Fprintln(os.Stderr, "genstore: no arguments are accepted")
		os.Exit(2)
	}
	raw, err := os.ReadFile(source)
	if err != nil {
		fmt.Fprintln(os.Stderr, "genstore:", err)
		os.Exit(1)
	}
	manifest, err := knowledge.ParseManifest(raw)
	if err != nil {
		fmt.Fprintln(os.Stderr, "genstore:", err)
		os.Exit(1)
	}
	opts := knowledge.Options{Root: root, Manifest: manifest, Version: strings.TrimPrefix(version, "v")}
	if check {
		if err := knowledge.Verify(opts, out); err != nil {
			fmt.Fprintln(os.Stderr, "genstore:", err)
			os.Exit(1)
		}
		fmt.Println("genstore: the committed store is current")
		return
	}
	files, err := knowledge.Generate(opts)
	if err != nil {
		fmt.Fprintln(os.Stderr, "genstore:", err)
		os.Exit(1)
	}
	if err := knowledge.Write(out, files); err != nil {
		fmt.Fprintln(os.Stderr, "genstore:", err)
		os.Exit(1)
	}
	fmt.Printf("genstore: wrote %d files\n", len(files))
}
