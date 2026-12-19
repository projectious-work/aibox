"""Developer helper: run named journeys of the suite against the stand-in repository; print the failures. Usage: selfrun.py [--defect NAME] J-SB-nn ..."""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_selftest as ts
args = sys.argv[1:]
defect = ""
if args[:1] == ["--defect"]:
    defect, args = args[1], args[2:]
with tempfile.TemporaryDirectory(prefix="sb17-sr-") as d:
    cp, summ, recs = ts.run_suite(Path(d), args, defect)
    print(cp.returncode, cp.stderr[-300:] if cp.returncode == 2 else "")
    for j, r in sorted(recs.items()):
        print(j, r["outcome"], r["checksPassed"], r["checksFailed"])
        for f in r["failures"][:6]:
            print("   -", f["case"], "|", f["check"][:140], "|", json.dumps(f.get("actual", ""))[:(2500 if f["check"] == "harness exception" else 160)])
