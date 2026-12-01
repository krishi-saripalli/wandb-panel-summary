import argparse
import datetime
import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from wandb_source import Source, flatten, number, parse_run, read_json


def positive(value):
    value = int(value)
    if value < 1:
        raise argparse.ArgumentTypeError('must be positive')
    return value


def arguments():
    parser = argparse.ArgumentParser(description='Render original W&B data/media into full-resolution panels and paginated collages. Online access is read-only.')
    parser.add_argument('--run', help='entity/project/run-id or full run URL')
    parser.add_argument('--files-dir', help='Local W&B run files directory (media/, config.yaml, wandb-summary.json)')
    parser.add_argument('--history', help='Local JSONL, JSON array, or CSV history export')
    parser.add_argument('--summary', help='Local summary JSON; defaults to files-dir/wandb-summary.json')
    parser.add_argument('--config', help='Local raw run config JSON or W&B config.yaml')
    parser.add_argument('--project-dir', default='.', help='Project root; output defaults to PROJECT/wandb-visuals')
    parser.add_argument('--output', help='Output parent override')
    parser.add_argument('--prefix', action='append', default=[], help='Select an exact key or namespace, e.g. train or val/graphs; repeatable')
    parser.add_argument('--include', action='append', default=[], help='Additional OR selector using shell globs; repeatable')
    parser.add_argument('--exclude', action='append', default=[], help='Exclude shell glob; repeatable')
    parser.add_argument('--separator', default='/', help='Namespace separator (default /; use . for train.loss)')
    parser.add_argument('--x-key', default='_step', help='History x axis; pass the logged custom step key when applicable')
    parser.add_argument('--min-step', type=int, help='Inclusive W&B internal step')
    parser.add_argument('--max-step', type=int, help='Exclusive W&B internal step')
    parser.add_argument('--max-rows', type=positive, default=100000, help='Unsampled scan safety limit; incomplete scans are marked in manifest')
    parser.add_argument('--spec', help='JSON object mapping table keys to explicit chart specs')
    parser.add_argument('--artifact', action='append', default=[], metavar='KEY=ARTIFACT:VERSION', help='Pin a table artifact by entity/project/name:vN')
    parser.add_argument('--artifact-dir', action='append', default=[], metavar='KEY=DIRECTORY', help='Downloaded artifact root with table JSON and original media')
    parser.add_argument('--list', action='store_true', help='Print discovered keys/types without scanning history or rendering')
    parser.add_argument('--summary-only', action='store_true', help='Render latest summary values/media without scanning history')
    parser.add_argument('--table-rows', type=positive, default=6)
    parser.add_argument('--max-media', type=positive, default=24, help='Maximum images per table or media list')
    parser.add_argument('--panel-width', type=positive, default=2000)
    parser.add_argument('--panel-height', type=positive, default=1250)
    parser.add_argument('--dpi', type=positive, default=200)
    parser.add_argument('--columns', type=positive, default=3)
    parser.add_argument('--page-size', type=positive, default=12)
    parser.add_argument('--tile-width', type=positive, default=800)
    parser.add_argument('--tile-height', type=positive, default=560)
    parser.add_argument('--plotly-engine', choices=['auto', 'native', 'matplotlib'], default='auto', help='Auto attempts native Plotly export then reconstructs common traces')
    args = parser.parse_args()
    if not any([args.run, args.files_dir, args.history, args.summary]):
        parser.error('Provide --run, --files-dir, --history, or --summary')
    if args.min_step is not None and args.max_step is not None and args.max_step <= args.min_step:
        parser.error('--max-step must exceed --min-step')
    if args.summary_only and (args.min_step is not None or args.max_step is not None):
        parser.error('--summary-only cannot represent a historical step interval')
    for item in args.artifact + args.artifact_dir:
        if '=' not in item or not all(item.split('=', 1)):
            parser.error('--artifact and --artifact-dir require KEY=VALUE')
    if not args.separator:
        parser.error('--separator must be nonempty')
    if args.tile_width < 160 or args.tile_height < 160:
        parser.error('Collage tiles must be at least 160 pixels in each dimension')
    return args


def selector(args, aliases=None):
    def select(key):
        if key.startswith('_') or key == args.x_key:
            return False
        names = [key, (aliases or {}).get(key, key)]
        chosen = not (args.prefix or args.include) or any(name == p.rstrip(args.separator) or name.startswith(p.rstrip(args.separator) + args.separator) for p in args.prefix for name in names) or any(fnmatch.fnmatchcase(name, pattern) for pattern in args.include for name in names)
        return chosen and not any(fnmatch.fnmatchcase(name, pattern) for pattern in args.exclude for name in names)
    return select


def ignore_output(project, output):
    try:
        result = subprocess.run(['git', '-C', str(project), 'rev-parse', '--show-toplevel'], capture_output=True, text=True)
    except FileNotFoundError:
        return
    if result.returncode:
        return
    root = Path(result.stdout.strip()).resolve()
    if not output.is_relative_to(root) or output == root:
        return
    relative = output.relative_to(root).as_posix()
    checked = subprocess.run(['git', '-C', str(root), 'check-ignore', '--quiet', '--', relative + '/'], capture_output=True)
    if checked.returncode == 0:
        return
    path = root / '.gitignore'
    pattern = '/' + re.sub(r'([\\*?\[\]#! ])', r'\\\1', relative) + '/'
    old = path.read_text() if path.exists() else ''
    with path.open('a') as handle:
        handle.write(('\n' if old and not old.endswith('\n') else '') + pattern + '\n')
    verified = subprocess.run(['git', '-C', str(root), 'check-ignore', '--quiet', '--', relative + '/'], capture_output=True)
    if verified.returncode:
        raise RuntimeError(f'Could not ignore output directory {relative}; inspect existing gitignore negations')


def main():
    args = arguments()
    project = Path(args.project_dir).resolve()
    output = Path(args.output).resolve() if args.output else project / 'wandb-visuals'
    select = selector(args)
    label = parse_run(args.run).replace('/', '-') if args.run else 'local'
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    destination = output / (label + '-' + timestamp)
    source = Source(args, destination / 'data')
    specs = source.chart_specs()
    select = selector(args, {key: spec['logical_key'] for key, spec in specs.items()})
    if args.list:
        keys = dict(source.summary)
        if source.run:
            history_keys = source.run.history_keys or {}
            for key in history_keys.get('keys', {}):
                keys.setdefault(key, None)
        print(json.dumps({'source': source.metadata, 'keys': {k: v.get('_type', 'object') if isinstance(v, dict) else type(v).__name__ for k, v in sorted(keys.items()) if select(k)}, 'custom_charts': list(source.charts)}, indent=2))
        return 0
    ignore_output(project, output)
    from wandb_render import Renderer
    renderer = Renderer(args, source, destination)
    latest = source.scan(select) if not args.summary_only else {}
    values = {} if args.min_step is not None or args.max_step is not None else {k: (v, None) for k, v in source.summary.items() if select(k)}
    values.update({k: v for k, v in latest.items() if select(k)})
    (destination / 'data').mkdir(parents=True, exist_ok=True)
    (destination / 'data' / 'selected-summary.json').write_text(json.dumps({k: v for k, (v, _) in values.items()}, indent=2) + '\n')
    if args.spec:
        specs.update(read_json(args.spec))
    series = {}
    missing_x = {}
    for row in source.history:
        x = row.get(args.x_key)
        for key, value in row.items():
            if not select(key) or not number(value):
                continue
            if number(x):
                series.setdefault(key, []).append((x, value))
            else:
                missing_x[key] = missing_x.get(key, 0) + 1
    for key in sorted(values.keys() | series.keys()):
        value, step = values.get(key, (None, None))
        start = len(renderer.panels)
        try:
            source.active_artifact = None
            source.active_root = None
            if key in series:
                renderer.scalar(key, series[key])
            elif number(value):
                renderer.skip(key, 'Scalar has no history with the chosen x key; latest value remains in cached data')
            else:
                renderer.media(key, value, specs.get(key))
        except Exception as exc:
            renderer.skip(key, exc)
        for panel in renderer.panels[start:]:
            panel['media_internal_step'] = step
    for key, count in missing_x.items():
        renderer.notes.append({'key': key, 'note': f'{count} rows omitted because {args.x_key} is missing or nonfinite; choose an x key logged in the same row.'})
    if source.metadata.get('history_complete') is False:
        renderer.notes.append({'note': f'History truncated at {args.max_rows} rows, starting at min-step; increase --max-rows or narrow the interval.'})
    collages = renderer.grids(f'{source.metadata.get("name", label)} | {", ".join(args.prefix or args.include) or "all namespaces"}')
    manifest = {'created_at_utc': timestamp, 'source': source.metadata, 'selection': {'prefix': args.prefix, 'include': args.include, 'exclude': args.exclude, 'x_key': args.x_key}, 'panels': renderer.panels, 'collages': collages, 'skipped': renderer.skipped, 'notes': renderer.notes}
    path = destination / 'manifest.json'
    path.write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'manifest': str(path), 'collages': collages, 'panels': len(renderer.panels), 'skipped': len(renderer.skipped), 'notes': renderer.notes}, indent=2))
    return 0 if renderer.panels else 2


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(1)
