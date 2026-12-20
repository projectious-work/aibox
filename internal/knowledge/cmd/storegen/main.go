// Command storegen generates and verifies the embedded knowledge store of
// operator-interface@v1 (OI-055, OI-056): the guide index, the topic bodies,
// the template index, the template files and the schema copies.
//
//	storegen --source internal/knowledge/store.source.json --root . --out internal/knowledge/generated
//	storegen --check --source ... --root . --out ...
//
// Without --check it writes the files; with --check it writes nothing and
// fails with the drift reason of store.driftReasons. The exit code is 1 for a
// failure and 2 for a usage error.
package main

import (
	"errors"
	"flag"
	"fmt"
	"os"
	"strings"

	"github.com/projectious-work/aibox/internal/knowledge"
)

func main() {
	var source, root, out, version string
	var check bool
	var checkDir string
	flag.StringVar(&source, "source", "internal/knowledge/store.source.json", "the source manifest")
	flag.StringVar(&root, "root", ".", "the directory the source paths are relative to")
	flag.StringVar(&out, "out", "internal/knowledge/generated", "the directory to generate into")
	flag.StringVar(&checkDir, "check", "", "verify that this committed directory is current; write nothing")
	flag.StringVar(&version, "product-version", knowledge.SourceVersion, "the product version of the generated indexes")
	flag.Parse()
	check = checkDir != ""
	if check {
		out = checkDir
	}
	if flag.NArg() != 0 {
		fmt.Fprintln(os.Stderr, "storegen: no arguments are accepted")
		os.Exit(2)
	}
	raw, err := os.ReadFile(source)
	if err != nil {
		fail(err)
	}
	manifest, err := knowledge.ParseManifest(raw)
	if err != nil {
		fail(err)
	}
	opts := knowledge.Options{Root: root, Manifest: manifest, Version: strings.TrimPrefix(version, "v"), Lint: true}
	if check {
		if err := knowledge.Verify(opts, out); err != nil {
			fail(err)
		}
		fmt.Println("storegen: the committed store is current")
		return
	}
	files, err := knowledge.Generate(opts)
	if err != nil {
		fail(err)
	}
	if err := knowledge.Write(out, files); err != nil {
		fail(err)
	}
	fmt.Printf("storegen: wrote %d files\n", len(files))
}

// fail prints the drift reason as "storegen: failed: <reason>" and exits 1.
func fail(err error) {
	var f *knowledge.Failure
	if errors.As(err, &f) {
		fmt.Fprintln(os.Stderr, "storegen: failed: "+f.Reason)
	} else {
		fmt.Fprintln(os.Stderr, "storegen: failed:", err)
	}
	os.Exit(1)
}
