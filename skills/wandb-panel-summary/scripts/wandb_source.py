import csv
import json
import math
import re
from pathlib import Path
from urllib.parse import unquote, urlparse


def read_json(path):
    with Path(path).open(encoding='utf-8') as handle:
        return json.load(handle)


def flatten(value, prefix=''):
    result = {}
    for key, item in value.items():
        name = f'{prefix}/{key}' if prefix else key
        if isinstance(item, dict) and '_type' not in item and item and not any(k in item for k in ('columns', 'data', 'bins', 'values')):
            result.update(flatten(item, name))
        else:
            result[name] = item
    return result


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def safe_path(root, name):
    path = (Path(root) / name).resolve()
    if not path.is_relative_to(Path(root).resolve()):
        raise ValueError(f'File reference leaves its source directory: {name}')
    return path


def parse_run(value):
    if '://' in value:
        parts = [unquote(p) for p in urlparse(value).path.split('/') if p]
        if len(parts) < 4 or parts[2] != 'runs':
            raise ValueError('Expected a run URL with /entity/project/runs/run-id')
        return '/'.join([parts[0], parts[1], parts[3]])
    parts = value.strip('/').split('/')
    if len(parts) != 3 or not all(parts):
        raise ValueError('Expected entity/project/run-id')
    return '/'.join(parts)


def load_config(path):
    if not path or not Path(path).exists():
        return {}
    if Path(path).suffix.lower() == '.json':
        config = read_json(path)
    else:
        import yaml
        config = yaml.safe_load(Path(path).read_text())
    return {k: v.get('value') if isinstance(v, dict) and 'value' in v else v for k, v in (config or {}).items()}


class Source:
    def __init__(self, args, cache):
        self.args = args
        self.cache = Path(cache)
        self.run = None
        self.api = None
        self.root = Path(args.files_dir or '.').resolve()
        self.metadata = {'source': str(self.root), 'history': 'not requested'}
        self.history = []
        self.errors = []
        self.active_artifact = None
        self.active_root = None
        self.logged_artifacts = None
        self.artifact_map = dict(item.split("=", 1) for item in args.artifact)
        self.artifact_dirs = dict(item.split("=", 1) for item in args.artifact_dir)
        if args.run:
            import wandb
            self.api = wandb.Api(timeout=60)
            self.run = self.api.run(parse_run(args.run))
            summary = self.run.summary
            raw_summary = getattr(summary, '_json_dict', None)
            self.summary = flatten(raw_summary if isinstance(raw_summary, dict) else dict(summary))
            self.config = dict(getattr(self.run, 'rawconfig', None) or self.run.config)
            self.metadata.update(source='/'.join(self.run.path), state=self.run.state, name=self.run.name)
        else:
            summary = Path(args.summary) if args.summary else self.root / 'wandb-summary.json'
            self.summary = flatten(read_json(summary)) if summary.exists() else {}
            self.config = load_config(args.config or self.root / 'config.yaml')
        self.charts = self.config.get('_wandb', {}).get('visualize', {})

    def rows(self):
        args = self.args
        if self.run:
            end = args.max_step if args.max_step is not None else self.run.lastHistoryStep + 1
            self.metadata['snapshot_max_step_exclusive'] = end
            return self.run.scan_history(page_size=1000, min_step=args.min_step, max_step=end)
        if not args.history:
            return iter(())
        path = Path(args.history)
        if path.suffix == '.csv':
            def csv_rows():
                with path.open(newline='', encoding='utf-8') as handle:
                    for row in csv.DictReader(handle):
                        parsed = {}
                        for key, value in row.items():
                            if value in ('', None):
                                continue
                            try:
                                parsed[key] = json.loads(value)
                            except (ValueError, TypeError):
                                parsed[key] = value
                        yield parsed
            return csv_rows()
        if path.suffix in ('.jsonl', '.ndjson'):
            def json_rows():
                with path.open(encoding='utf-8') as handle:
                    for line in handle:
                        if line.strip():
                            yield json.loads(line)
            return json_rows()
        data = read_json(path)
        return iter(data if isinstance(data, list) else data['history'])

    def scan(self, select):
        count = 0
        complete = True
        latest = {}
        target = self.cache / 'history.jsonl'
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('w', encoding='utf-8') as handle:
            for raw in self.rows():
                row = flatten(raw)
                step = row.get('_step')
                if number(step) and ((self.args.min_step is not None and step < self.args.min_step) or (self.args.max_step is not None and step >= self.args.max_step)):
                    continue
                if count >= self.args.max_rows:
                    complete = False
                    break
                kept = {k: v for k, v in row.items() if select(k) or k in ('_step', '_timestamp', self.args.x_key)}
                handle.write(json.dumps(kept, allow_nan=True) + '\n')
                self.history.append(kept)
                for key, value in kept.items():
                    if value is not None:
                        latest[key] = (value, step)
                count += 1
        self.latest = latest
        self.metadata.update(history='unsampled scan' if self.run else ('local export' if self.args.history else 'summary only'), rows=count, history_complete=complete, history_cache=str(target))
        return latest

    def file(self, ref):
        name = ref if isinstance(ref, str) else ref.get('path')
        artifact_path = ref.get('artifact_path') if isinstance(ref, dict) else None
        if name and self.active_root:
            local = safe_path(self.active_root, name)
            if local.is_file():
                return local
            if self.active_artifact:
                return Path(self.active_artifact.get_path(name).download(root=str(self.active_root)))
        if name:
            local = safe_path(self.root, name)
            if local.is_file():
                return local
            cached = safe_path(self.cache / 'files', name)
            if cached.is_file():
                return cached
        if name and self.run:
            safe_path(self.cache / 'files', name)
            downloaded = self.run.file(name).download(root=str(self.cache / 'files'), replace=True)
            return Path(downloaded.name)
        raise FileNotFoundError(f'Missing local file {name or artifact_path}; use --files-dir with original media, or --run for remote retrieval')

    def table(self, key, value):
        self.active_artifact = None
        self.active_root = None
        uri = value.get('artifact_path', '')
        entry = uri.split('://', 1)[-1].split('/', 1)[-1] if uri else None
        if key in self.artifact_dirs:
            self.active_root = Path(self.artifact_dirs[key]).resolve()
            entry = entry or key + '.table.json'
            data = read_json(safe_path(self.active_root, entry))
            self.metadata.setdefault('table_artifacts', []).append({'key': key, 'selection': 'explicit artifact directory', 'root': str(self.active_root), 'table_entry': entry})
        elif key in self.artifact_map:
            if not self.api:
                import wandb
                self.api = wandb.Api(timeout=60)
            self.active_artifact = self.api.artifact(self.artifact_map[key])
            entry = entry or key + '.table.json'
            self.active_root = self.cache / 'artifacts' / self.active_artifact.id.replace('/', '_')
            data = read_json(self.active_artifact.get_path(entry).download(root=str(self.active_root)))
            self.metadata.setdefault('table_artifacts', []).append({'key': key, 'selection': 'explicit artifact', 'artifact': self.artifact_map[key], 'table_entry': entry})
        else:
            data = value if 'columns' in value and 'data' in value else read_json(self.file(value))
            def placeholders(obj):
                if isinstance(obj, str):
                    return obj == 'Image'
                if isinstance(obj, list):
                    return any(placeholders(v) for v in obj)
                return False
            if self.run and entry and placeholders(data.get('data', [])) and self.args.min_step is None and self.args.max_step is None:
                if self.logged_artifacts is None:
                    self.logged_artifacts = [a for a in self.run.logged_artifacts() if a.type == 'run_table']
                candidates = [a for a in self.logged_artifacts if entry in a.manifest.entries]
                if candidates:
                    def version(artifact):
                        match = re.search(r':v(\d+)$', artifact.name)
                        return int(match.group(1)) if match else -1
                    chosen = max(candidates, key=lambda artifact: (getattr(artifact, 'created_at', '') or '', version(artifact)))
                    self.active_artifact = chosen
                    self.active_root = self.cache / 'artifacts' / chosen.id.replace('/', '_')
                    data = read_json(chosen.get_path(entry).download(root=str(self.active_root)))
                    self.metadata.setdefault('table_artifacts', []).append({'key': key, 'artifact': chosen.name, 'selection': 'latest logged artifact containing this table; not an exact history-step association'})
        if 'columns' not in data or 'data' not in data:
            raise ValueError('Expected a W&B table with columns and data; joined/partitioned tables need an exported flat table')
        return data

    def chart_specs(self):
        result = {}
        kinds = {'line': 'line', 'scatter': 'scatter', 'bar': 'bar', 'histogram': 'histogram', 'line_series': 'line', 'confusion_matrix': 'heatmap', 'roc': 'line', 'roc_curve': 'line', 'pr_curve': 'line', 'precision_recall': 'line', 'area-under-curve': 'line'}
        for key, entry in self.charts.items():
            panel = entry.get('panel_config', {})
            preset = panel.get('panelDefId', '')
            parts = preset.split('/')
            if len(parts) < 2 or parts[0] != 'wandb' or parts[1] not in kinds:
                continue
            fields = panel.get('fieldSettings', {})
            spec = {'kind': kinds[parts[1]], 'title': panel.get('stringSettings', {}).get('title') or key, 'preset': preset, 'logical_key': key}
            aliases = {'x': ('x', 'label', 'step', 'Actual', 'fpr', 'recall'), 'y': ('y', 'value', 'lineVal', 'Predicted', 'tpr', 'precision'), 'value': ('nPredictions', 'value'), 'group': ('lineKey', 'class')}
            for target, candidates in aliases.items():
                for candidate in candidates:
                    if candidate in fields:
                        spec[target] = fields[candidate]
                        break
            if spec['kind'] == 'histogram':
                spec['x'] = fields.get('value', fields.get('x'))
            table_key = key + '_table'
            def find_table(obj):
                if isinstance(obj, dict):
                    if obj.get('name') == 'tableKey':
                        return obj.get('value')
                    for child in obj.values():
                        found = find_table(child)
                        if found:
                            return found
                elif isinstance(obj, list):
                    for child in obj:
                        found = find_table(child)
                        if found:
                            return found
            table_key = find_table(panel.get('userQuery', {})) or table_key
            result[table_key] = spec
        return result
