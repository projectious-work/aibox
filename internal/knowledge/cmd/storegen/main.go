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
	"path/filepath"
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
	sourceGiven := false
	flag.Visit(func(f *flag.Flag) { sourceGiven = sourceGiven || f.Name == "source" })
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
	opts := knowledge.Options{Root: root, Manifest: manifest, Version: strings.TrimPrefix(version, "v"), Lint: lintApplies(sourceGiven, root)}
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

// lintApplies tells whether the generator runs the guide lint of guidance@v1 (GD-021). It always does for the manifest of the product. A manifest
// that is named with --source and whose root holds no lint profile (docs-site/guide-lint.json) is a foreign store, such as the fixture store of
// operator-interface@v4 J-OI-04, which has guides of its own and no profile: it is generated without the lint.
func lintApplies(sourceGiven bool, root string) bool {
	if !sourceGiven {
		return true
	}
	_, err := os.Stat(filepath.Join(root, "docs-site", "guide-lint.json"))
	return err == nil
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
