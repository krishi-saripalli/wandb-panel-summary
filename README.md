# Weights & Biases Panel Summary

Let your agents quickly render visualizations from your local W&B run data for debugging.

This skill turns logged charts, images, and tables into image grids that an agent can inspect. It also saves individual panels for a closer look. It works with local exports and online Weights & Biases runs.

## How To Use It

### Install the skill

With [GitHub CLI](https://cli.github.com/) 2.90.0 or later:

```bash
gh skill install krishi-saripalli/wandb-panel-summary wandb-panel-summary
```

Choose your agent when prompted. You can also pass `--agent <agent-name>` and `--scope user` to install for a specific agent across projects. See the [installation options](https://cli.github.com/manual/gh_skill_install).

For a manual install, copy the entire [`skills/wandb-panel-summary`](skills/wandb-panel-summary) folder into your agent's skills directory. Include its scripts and references.

The helper needs Python 3.9 or later. Ask your agent to install `scripts/requirements.txt` from the installed skill into a suitable Python environment, or run:

```bash
python -m pip install -r /path/to/wandb-panel-summary/scripts/requirements.txt
```

### Debug a local run

In an agent that supports skill slash commands:

```text
/wandb-panel-summary Render train/loss and eval/accuracy from ./wandb/run-example/files using ./exports/history.jsonl. Look for loss spikes and stalled accuracy.
```

Replace the example paths and logged names with your own. Local history can be JSONL, a JSON array, or CSV. A binary `run-*.wandb` file alone needs a separate history export or access to the online run.

For an online run, use your existing W&B credentials:

```text
/wandb-panel-summary Inspect ENTITY/PROJECT/RUN_ID. Render the eval panels and check the prediction images for failures.
```

Agents with another invocation syntax can use the skill name or read [`SKILL.md`](skills/wandb-panel-summary/SKILL.md) as instructions.

The agent saves grids, individual panels, selected data, and a manifest under your project's `wandb-visuals/` directory. It opens the images and reports relevant limits or skipped data. Local exports stay offline; online access only reads run data.

### Run the helper directly

From a clone of this repository:

```bash
python skills/wandb-panel-summary/scripts/wandb_panel_summary.py \
  --files-dir ./wandb/run-example/files \
  --history ./exports/history.jsonl \
  --prefix train --project-dir .
```

Use `--help` for all options. See the [rendering guide](skills/wandb-panel-summary/references/rendering.md) for supported formats, artifact images, and rendering limits.

## What's In Here

- [`SKILL.md`](skills/wandb-panel-summary/SKILL.md): instructions for selecting run data, rendering panels, and reviewing the images.
- [`scripts/`](skills/wandb-panel-summary/scripts): the Python helper, data loading and rendering code, dependencies, and local tests.
- [`references/rendering.md`](skills/wandb-panel-summary/references/rendering.md): supported data types, advanced options, and output details.

The skill uses plain Markdown instructions and Python helpers, so agents that support skills can use it without an agent-specific integration.
