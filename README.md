# W&B Panel Summary

Create image grids from charts, images, and tables logged to a Weights & Biases run. The tool also saves individual panels for closer inspection and supports both online runs and local exports.

Requires Python 3.9+ and the packages in `scripts/requirements.txt`. Install them with `pip install -r scripts/requirements.txt`, then run:

```bash
python scripts/wandb_panel_summary.py --run ENTITY/PROJECT/RUN_ID --prefix train --project-dir /path/to/project
```

Use `--help` for all options. See [SKILL.md](SKILL.md) for usage and [rendering details](references/rendering.md) for supported formats and limits.
