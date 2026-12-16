"""Inventory runtime distributions as resolved by each Python interpreter."""

import json
import os
import subprocess
import sys
from importlib import metadata
from pathlib import Path

root = Path(os.environ["BP_ROOT"])
if len(sys.argv) == 2:
    packages = {}
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if name:
            packages.setdefault(name.lower().replace("_", "-"), dist.version)
    print(json.dumps(dict(executable=sys.executable, python=sys.version, packages=packages)))
else:
    result = {}
    for kind in ["paos", "sim", "policy"]:
        cmd = "source environments/activate.sh; "
        if kind != "paos":
            cmd += f'source benchmark-pamm/scripts/node_env.sh {kind}; "$BP_PYTHON" '
        else:
            cmd += "python "
        output = subprocess.check_output(
            ["bash", "-ec", cmd + "benchmark-pamm/scripts/environment.py inventory"], cwd=root
        )
        result[kind] = json.loads(output)
        print(kind, len(result[kind]["packages"]))
    (root / "acceptance/environments.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n"
    )
