---
name: wandb-panel-summary
description: Create image grids from charts, images, and tables logged to Weights & Biases. Use to inspect ongoing or completed runs, with data from W&B or local exports. Select related results by their logged names.
---

# Weights & Biases Panel Summary

Create an image grid to review related results from a Weights & Biases (W&B) run. The Python helper draws charts from logged values and downloads original image files. It also saves each chart or image separately so you can read details that are too small in the grid. Chart styling can differ from W&B.

## Invocation

In agents that support skill slash commands, use `/wandb-panel-summary` followed by a run path or URL and the results to inspect. Treat the text after the command as the user's request: identify the local files or online run, select the relevant logged names, and render the panels. For example:

```text
/wandb-panel-summary Render train/loss and eval/accuracy from ./wandb/run-example/files using ./exports/history.jsonl to debug this run.
```

For agents with another invocation syntax, use the skill name or load this file as instructions.

## Set up

Set `SKILL_DIR` to the directory containing this skill. Before running the helper, check for Python 3.9 or later and the packages in `scripts/requirements.txt`. Handle this setup as part of using the skill.

Use the project's Python environment when it has the required version and packages. Otherwise, create a separate virtual environment with a compatible interpreter and install the requirements there. If a compatible Python is missing, provision it using the environment's existing Python management tooling. Use the chosen environment's interpreter for all commands below, shown as `python`:

```bash
python -m pip install -r "$SKILL_DIR/scripts/requirements.txt"
python "$SKILL_DIR/scripts/wandb_panel_summary.py" --help
```

Skip installation when the required packages are already available. Local rendering needs Matplotlib, NumPy, and Pillow. Reading YAML also needs PyYAML, and downloading data from W&B needs `wandb`.

## Review a run

1. Find the run URL or `entity/project/run-id` the user wants to inspect. Read the project's logging code or a known local run directory when needed to identify the run and its logged data. Use existing W&B credentials, and keep them out of output files.
2. List the logged names with `--run RUN --list`, then choose the results to include. A logged key is a name such as `train/loss`. Use `--prefix train` to select a group, or use `--include '*loss*'` to match names. Check the logging code for a custom horizontal axis, and pass its name with `--x-key` when needed.
3. Generate the images in the project's `wandb-visuals/` directory. Pass `--project-dir /path/to/project` when running from another directory. The helper adds the output directory to `.gitignore` when needed, and each run of the helper writes to a new folder named with the UTC time. Downloads use read access to W&B.
4. Open the image grids before using grep, JSON or CSV readers, or other tools to look up exact numbers. Open the individual images when details are too small, then use what you see to choose which numbers to check. Read `manifest.json` for skipped data and limits, and mention any limits that affect the answer. Link the grids and any useful individual images in the response.

You can read key names, column names, and file formats before generating images. Use the saved data or original source when you need exact values, because reading a chart gives only an estimate.

For a run on W&B, use a command such as:

```bash
python "$SKILL_DIR/scripts/wandb_panel_summary.py" \
  --run ENTITY/PROJECT/RUN_ID --prefix train \
  --project-dir /path/to/project
```

For downloaded files and an exported history, use:

```bash
python "$SKILL_DIR/scripts/wandb_panel_summary.py" \
  --files-dir /path/to/run/files --history /path/to/history.jsonl \
  --prefix eval --project-dir /path/to/project
```

The history is the sequence of values logged during the run. `--history` accepts JSONL, a JSON array, or CSV. Use `--summary` and `--config` when the summary or settings files are stored elsewhere. A binary `run-*.wandb` file needs a separate history export or access to the online run. Keep offline runs offline unless the user asks to upload them.

## Choose the group and image size

Prefixes select whole name groups, so `--prefix train` includes `train/loss` and excludes `training/loss`. Repeat `--prefix` to include more groups, or use `--exclude` to leave out matching names. Use `--separator .` for names such as `train.loss`.

Charts default to 2000 by 1250 pixels, and charts drawn with Matplotlib also have SVG copies. Use `--panel-width` and `--panel-height` for larger charts. Original images keep their saved size and bytes, and increasing DPI does not add detail to them.

Each grid page shows up to 12 smaller previews. Use `--columns` and `--page-size` to change the layout, and open the individual files for fine details. Table previews show up to six rows and 24 images per table by default. Use `--table-rows` and `--max-media` to show more, and read image captions and table labels when comparing results.

For history limits, supported formats, Plotly options, and images stored in W&B artifacts, read [references/rendering.md](references/rendering.md). An artifact is a versioned set of files saved to W&B. Add support for a missing format only when the task needs it, and report data the helper could not render.
