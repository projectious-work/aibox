"""Developer helper: run named journeys against the stand-in (no consistency check of the registry)."""
import sys, tempfile, os, json
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from sb17 import j_offline, j_static, j_tmux, lib
S = HERE / "standin"
def tools(): 
    return lib.SbTools(repo=lib.REPO, work=Path(tempfile.mkdtemp(prefix="sbq-")), sidebar=str(S/"aibox-sidebar"), sidebar_release=str(S/"aibox-sidebar-release"),
                       aibox_tmux=str(S/"aibox-tmux"), aibox_agent_signal=str(S/"aibox-agent-signal"), tmux="/usr/bin/tmux", canaries=["cnr-x"], uv=None)
if __name__ == "__main__":
    brk = os.environ.get("SBSTANDIN_BREAK", "")
    for j in sys.argv[1:]:
        rec = lib.run_journey(lib.REGISTRY[j], tools())
        print(j, rec["outcome"], rec["checksPassed"], rec["checksFailed"], round(rec["durationSeconds"],1))
        for f in rec["failures"][:6]:
            print("   -", f["case"], "|", f["check"][:150], "|", json.dumps(f.get("actual", ""))[:200], json.dumps(f.get("expected",""))[:100])
