# Runtime setup

## Check an existing environment

Set `PYTHON` to the candidate interpreter's full path. This check reads the installed packages and imports the required modules without installing anything:

```bash
"$PYTHON" - "$SKILL_DIR/scripts/requirements.txt" <<'PY'
import importlib
import sys
from importlib.metadata import version
from pathlib import Path
from packaging.requirements import Requirement

if sys.version_info < (3, 9):
    raise SystemExit("Python 3.9 or later is required")
for line in Path(sys.argv[1]).read_text().splitlines():
    if not line.strip() or line.lstrip().startswith("#"):
        continue
    req = Requirement(line)
    installed = version(req.name)
    if not req.specifier.contains(installed):
        raise SystemExit(f"{req.name} {installed} does not satisfy {req.specifier}")
for module in ("matplotlib", "numpy", "PIL", "wandb", "yaml"):
    importlib.import_module(module)
print(f"Requirements satisfied: {sys.executable}")
PY
```

A missing package, incompatible version, or failed import makes this candidate unsuitable. `packaging` is a dependency of Matplotlib and is available in a complete environment. Try the other existing candidates before installing anything. When a candidate passes, reuse it and skip the setup below.

## Create the local environment

Use `uv` for setup. If it is unavailable, obtain it through the environment's existing tool manager or the [official installation instructions](https://docs.astral.sh/uv/getting-started/installation/).

Set `PROJECT_DIR` and `SKILL_DIR` to absolute paths. The dedicated runtime project is `PROJECT_DIR/.wandb-panel-summary-runtime`; its virtual environment is `PROJECT_DIR/wandb-panel-summary-venv`. Add both directories to the project's ignore rules when applicable.

`uv add` needs a project manifest. Initialize this separate runtime project only when it does not already exist:

```bash
uv init --bare --no-workspace --vcs none --no-pin-python \
  --python '>=3.9' --name wandb-panel-summary-runtime \
  "$PROJECT_DIR/.wandb-panel-summary-runtime"
```

Create the named virtual environment only when it does not already exist. Preserve an existing environment and fill in its missing dependencies instead of recreating it:

```bash
uv venv --python '>=3.9' "$PROJECT_DIR/wandb-panel-summary-venv"
```

Add the skill's requirements to the dedicated runtime project and install them into the named environment:

```bash
UV_PROJECT_ENVIRONMENT="$PROJECT_DIR/wandb-panel-summary-venv" \
  uv add --project "$PROJECT_DIR/.wandb-panel-summary-runtime" \
  --requirements "$SKILL_DIR/scripts/requirements.txt"
```

This records the requirements in the runtime project's `pyproject.toml` and creates its `uv.lock`. It leaves the user's main project manifest and existing environments untouched. Do not use `--upgrade` or `--reinstall` for routine setup.

Use `wandb-panel-summary-venv/bin/python` on macOS/Linux or `wandb-panel-summary-venv/Scripts/python.exe` on Windows. Rerun the requirements check, then invoke the helper with that interpreter directly. Do not use an unqualified `uv run`, which could choose a different environment. The shell examples above use POSIX syntax; adapt paths and environment-variable assignment for Windows.

## Optional Plotly export

First check whether `plotly` and `kaleido` already import in the selected environment. Install them only when native Plotly export is needed and they are missing. Use the dedicated local runtime project and environment above, then run:

```bash
UV_PROJECT_ENVIRONMENT="$PROJECT_DIR/wandb-panel-summary-venv" \
  uv add --project "$PROJECT_DIR/.wandb-panel-summary-runtime" plotly kaleido
```

If the original environment was reused, switch helper commands to the dedicated environment after setting it up. See [rendering options](rendering.md#plotly-images) for browser requirements and alternatives.
