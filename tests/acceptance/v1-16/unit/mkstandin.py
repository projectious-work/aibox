"""Build stand-in launchers (correct and mutants) for the self-test."""
import json, os, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
UVP = os.environ.get('UV_PYTHON_INSTALL_DIR') or os.path.expanduser('~/.local/share/uv/python')
UVC = os.environ.get('UV_CACHE_DIR') or os.path.expanduser('~/.cache/uv')


def make(dest, repo, mutate=(), tags=("seams",), name="aibox"):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    cfg = dest / f"{name}.cfg"
    cfg.write_text(json.dumps({"repo": str(repo), "mutate": list(mutate), "tags": list(tags)}))
    exe = dest / name
    py = dest / f"_{name}.py"
    py.write_text(f'import os, sys\nos.environ["STANDIN_CFG"] = "{cfg}"\nsys.path.insert(0, "{HERE}")\nimport standin\nstandin.main()\n')
    exe.write_text(f'#!/bin/sh\nUV_CACHE_DIR="{UVC}" UV_PYTHON_INSTALL_DIR="{UVP}" exec uv run --offline --python 3.12 --quiet --with jsonschema==4.23.0 --with referencing==0.35.1 python3 -I "{py}" "$@"\n')
    os.chmod(exe, 0o755)
    return str(exe)
