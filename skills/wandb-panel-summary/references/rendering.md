# Rendering options

## Supported data

The helper supports the following logged values.

| Logged value | Saved result |
| --- | --- |
| Numeric history | A line chart for each key, using the values returned by `scan_history`. |
| `wandb.Histogram` | A chart of the latest recorded counts, using the saved bin edges. |
| `wandb.Image`, image lists, and `images/separated` | The original image files and PNG previews. |
| `wandb.Plotly` | An image exported by Plotly, or a chart drawn with Matplotlib for supported chart types. |
| `wandb.Table` | A preview of text and numbers, with separate images from the selected rows. |
| Standard `wandb.plot` charts | Charts drawn from the saved settings for lines, scatter plots, bars, histograms, and confusion matrices. The helper also supports receiver operating characteristic (ROC) and precision and recall curves. |
| Other numeric tables | Charts drawn from column choices supplied with `--spec`. |

Tables keep their rows and columns unless you supply a chart description. Choose columns only when you know what they mean.

Custom Vega charts, tables split across files or joined together, HTML, audio, video, molecules, and 3D objects need more rendering code or a supported export. The helper records unsupported values in `manifest.json`. Images that already show masks or heat maps work as ordinary images, but the helper does not draw separately stored masks or boxes over an image.

## History and time limits

The helper reads history with `scan_history`, which returns values without sampling them. It keeps keys that were logged on different rows, so selecting several keys does not require them to appear together. The default limit is 100000 rows, and the manifest reports when the helper stops at the limit. Increase `--max-rows` or select a smaller step interval if you need more data.

Use `--min-step` and `--max-step` to select an interval. The minimum step is included, and the maximum step is excluded. Both options use W&B's internal step number. The horizontal axis chosen with `--x-key` can use a different step value, which must be logged in the same row as each plotted value.

For each image, table, or histogram key, the helper uses the latest nonempty value in the selected history. When no step interval is supplied, it can also use the run summary. Histograms show the latest recorded distribution, and media exports do not include every past version.

Use `--summary-only` to render images and charts from the run summary without reading history. Line charts of numeric values over time require history. Use `--list` to list keys without creating output or changing ignore rules.

An ongoing run can change while the helper downloads data. Each history scan fixes its maximum internal step before reading rows, but summary files and the latest table artifact may come from a different time. Tie conclusions to the saved export, and use an explicit step interval and artifact version when comparing a particular point in the run.

## Plotly images

With `--plotly-engine auto`, the helper first asks Plotly to export the chart through Kaleido. If that fails, it tries to draw supported chart types with Matplotlib. The manifest records when Matplotlib was used, because the appearance can differ from Plotly.

To enable Plotly's own image export, check for its optional packages and use the [local uv setup](runtime-setup.md#optional-plotly-export) if they are missing.

Recent Kaleido versions also need a compatible Chrome installation. Use a browser already available in the environment, or arrange installation as appropriate for the environment. The helper does not install a browser.

Use `--plotly-engine native` to require Plotly's own image export. Use `--plotly-engine matplotlib` for supported charts without a browser. The Matplotlib option supports common scatter plots, line charts, single bar charts, histograms, heat maps, and images. It can also read Plotly arrays stored as encoded binary data in JSON.

Charts with several axes or subplots, filled areas, error bars, or grouped or stacked bars need Plotly's own export. Other unsupported Plotly features are reported in the manifest. Plotly images use the requested pixel dimensions, and charts drawn with Matplotlib also have SVG copies.

## Images stored in table artifacts

Some downloaded run tables contain the text `"Image"` in place of each image. The corresponding artifact table contains the file references needed to retrieve the images.

With `--run`, the helper can find the latest logged `run_table` artifact containing the table and download the requested images. The manifest records the chosen artifact. The latest artifact may differ from the version at a particular history step, so choose a version explicitly when the comparison depends on that step:

```bash
python "$SKILL_DIR/scripts/wandb_panel_summary.py" \
  --run ENTITY/PROJECT/RUN_ID --prefix eval/predictions \
  --artifact 'eval/predictions=ENTITY/PROJECT/ARTIFACT_NAME:v3' \
  --project-dir /path/to/project
```

Automatic artifact selection is disabled when you select a step interval. Supply the matching version for a past table, and avoid using `latest` for a historical comparison. The helper uses the table path in the saved artifact reference and downloads files through W&B's public artifact API.

For local files, supply the directory of a downloaded artifact:

```bash
python "$SKILL_DIR/scripts/wandb_panel_summary.py" \
  --files-dir /path/to/run/files --prefix eval/predictions \
  --artifact-dir 'eval/predictions=/path/to/artifact' \
  --project-dir /path/to/project
```

Keep the artifact's directory structure, including the table path, such as `eval/predictions.table.json`, and its `media/images/` files. Downloading the table JSON alone does not download its images. The helper reads file references only within the supplied source or artifact directories.

Use W&B's download API when preparing local files. Avoid `wandb.init()` and calls that record artifact use, because they can create or change a run. The helper records the supplied artifact directory and table path in the manifest.

## Charts from table columns

Use `--spec /path/to/spec.json` to choose the chart type and columns for a table. The JSON object must use the logged table key, and column names must match the table exactly. For example:

```json
{
  "eval/metrics": {"kind": "line", "x": "epoch", "y": "accuracy", "group": "model", "title": "Accuracy by epoch"},
  "test/predictions": {"kind": "scatter", "x": "target", "y": "prediction"},
  "eval/class_scores": {"kind": "bar", "x": "class", "y": "score"},
  "train/activations": {"kind": "histogram", "x": "activation", "bins": 40},
  "test/confusion": {"kind": "heatmap", "x": "Predicted", "y": "Actual", "value": "count"}
}
```

Use `group` when rows belong to separate lines or point groups. The helper keeps row order and does not average or sort values. For heat maps, it adds values for repeated pairs of coordinates and uses zero for pairs with no value.

To support another format, add its drawing code to `wandb_render.py`. Downloads and file reading are in `wandb_source.py`, and command options and output handling are in `wandb_panel_summary.py`.

## Saved files

Each export contains the following files and directories.

- `collage-NNN.png` files contain the image grids, with one file per page.
- `panels/` contains individual chart and image files.
- `data/` contains the selected history rows, latest values, and downloaded files. The helper does not copy the full run configuration.
- `manifest.json` records the source, artifact versions or directories, and history limits. It also records image paths and sizes, grid pages, warnings, and skipped values.

Read the manifest after viewing the images, and include any relevant limits when reporting the result.

## Sharing and tests

Copy the whole `skills/wandb-panel-summary` directory into your agent's skills directory, such as a project's `.agents/skills/wandb-panel-summary`. The skill contains no run data, credentials, or paths tied to a particular project. Check existing environments first and follow [runtime setup](runtime-setup.md) only when dependencies are missing. Plotly's image export packages are optional.

Run the included tests with:

```bash
python "$SKILL_DIR/scripts/test_wandb_panel_summary.py"
```

The tests use local sample data and a temporary Git project without contacting W&B. Set `TMPDIR` to an approved scratch directory on a shared computing system. When checking a live run, start with a small selection and save output in the project's ignored output directory.

For W&B API details, see the upstream [run API code](https://github.com/wandb/wandb/blob/main/wandb/apis/public/runs.py) and [custom chart code](https://github.com/wandb/wandb/blob/main/wandb/plot/custom_chart.py). Check the installed SDK for the options available in that version.
