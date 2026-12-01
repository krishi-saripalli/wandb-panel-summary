import base64
import hashlib
import json
import math
import shutil
import textwrap
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from wandb_source import number, read_json


def slug(key):
    import re
    return re.sub(r'[^a-zA-Z0-9_.-]+', '-', key).strip('-.')[:100] + '-' + hashlib.sha256(key.encode()).hexdigest()[:8]


def font(size):
    try:
        return ImageFont.truetype('DejaVuSans.ttf', size)
    except OSError:
        return ImageFont.load_default()


def array(value):
    if isinstance(value, dict) and 'bdata' in value:
        data = np.frombuffer(base64.b64decode(value['bdata']), dtype=value['dtype'])
        if value.get('shape'):
            shape = tuple(int(x) for x in str(value['shape']).split(','))
            data = data.reshape(shape)
        return data
    return np.asarray(value)


class Renderer:
    def __init__(self, args, source, output):
        self.args, self.source, self.output = args, source, Path(output)
        self.panels = []
        self.skipped = []
        self.notes = []
        self.artifacts = self.output / 'panels'
        self.artifacts.mkdir(parents=True, exist_ok=True)

    def record(self, key, path, kind, **extra):
        with Image.open(path) as image:
            dimensions = list(image.size)
        panel = dict(key=key, kind=kind, png=str(path), dimensions=dimensions, **extra)
        self.panels.append(panel)
        return panel

    def skip(self, key, reason):
        self.skipped.append(dict(key=key, reason=str(reason)))

    def figure(self, title):
        fig, ax = plt.subplots(figsize=(self.args.panel_width / self.args.dpi, self.args.panel_height / self.args.dpi), dpi=self.args.dpi)
        ax.set_title('\n'.join(textwrap.wrap(title, 80)), fontsize=11)
        ax.grid(alpha=0.2)
        return fig, ax

    def save(self, key, fig, kind):
        path = self.artifacts / (slug(key) + '.png')
        try:
            fig.tight_layout()
            fig.savefig(path, dpi=self.args.dpi, facecolor='white')
            svg = path.with_suffix('.svg')
            fig.savefig(svg, facecolor='white')
            return self.record(key, path, kind, svg=str(svg))
        finally:
            plt.close(fig)

    def scalar(self, key, points):
        fig, ax = self.figure(key)
        ax.plot([p[0] for p in points], [p[1] for p in points], linewidth=1.3, marker='.' if len(points) < 5 else None)
        ax.set_xlabel(self.args.x_key)
        ax.set_ylabel(key)
        return self.save(key, fig, 'scalar-history')

    def image(self, key, value):
        original = self.source.file(value)
        target = self.artifacts / (slug(key) + '-original' + original.suffix.lower())
        shutil.copy2(original, target)
        png = self.artifacts / (slug(key) + '.png')
        with Image.open(original) as image:
            ImageOps.exif_transpose(image).convert('RGB').save(png)
        panel = self.record(key, png, 'image', original=str(target))
        if isinstance(value, dict) and value.get('caption'):
            panel['caption'] = value['caption']
        if isinstance(value, dict) and any(k in value for k in ('masks', 'boxes')):
            self.notes.append({'key': key, 'note': 'Base image exported; logged boxes/masks require a separate overlay renderer.'})
        return panel

    def histogram(self, key, value):
        values = value['values']
        if 'bins' in value:
            bins = value['bins']
        else:
            packed = value['packedBins']
            if packed['count'] != len(values):
                raise ValueError('Packed histogram bin count differs from counts')
            bins = packed['min'] + packed['size'] * np.arange(packed['count'] + 1)
        if len(bins) != len(values) + 1:
            raise ValueError('Histogram bin edges must have one more element than counts')
        fig, ax = self.figure(key)
        ax.bar(bins[:-1], values, width=np.diff(bins), align='edge')
        ax.set_ylabel('Count')
        return self.save(key, fig, 'histogram-latest')

    def plotly(self, key, value):
        data = read_json(self.source.file(value))
        if self.args.plotly_engine != 'matplotlib':
            try:
                import plotly.io as pio
                fig = pio.from_json(json.dumps(data))
                path = self.artifacts / (slug(key) + '.png')
                fig.write_image(str(path), width=self.args.panel_width, height=self.args.panel_height, scale=1)
                return self.record(key, path, 'plotly-native')
            except Exception as exc:
                if self.args.plotly_engine == 'native':
                    raise RuntimeError('Plotly export needs plotly, kaleido and a compatible Chrome installation') from exc
                self.notes.append({'key': key, 'note': 'Used Matplotlib reconstruction of supported traces; install plotly+kaleido+Chrome for native styling.'})
        fig, ax = self.figure(key)
        try:
            for trace in data.get('data', []):
                kind = trace.get('type', 'scatter')
                if kind not in ('scatter', 'scattergl', 'bar', 'histogram', 'heatmap', 'image'):
                    raise ValueError(f'Plotly trace {kind} needs the native export engine')
                if trace.get('xaxis', 'x') != 'x' or trace.get('yaxis', 'y') != 'y':
                    raise ValueError('Plotly subplots need the native export engine')
                if trace.get('visible') in (False, 'legendonly'):
                    continue
                x, y = array(trace.get('x', [])), array(trace.get('y', []))
                label = trace.get('name')
                if kind in ('scatter', 'scattergl'):
                    if trace.get('fill', 'none') != 'none' or trace.get('error_x') or trace.get('error_y'):
                        raise ValueError('Plotly fills/error bars need the native export engine')
                    if len(x) == 0:
                        x = np.arange(len(y))
                    mode = trace.get('mode', 'lines')
                    if 'text' in mode:
                        raise ValueError('Plotly text traces need the native export engine')
                    ax.plot(x, y, label=label, linestyle='-' if 'lines' in mode else 'None', marker='o' if 'markers' in mode else None, markersize=4)
                elif kind == 'bar':
                    if data.get('layout', {}).get('barmode', 'group') not in ('group',):
                        raise ValueError('Stacked Plotly bars need the native export engine')
                    if len(data.get('data', [])) > 1:
                        raise ValueError('Multiple Plotly bar traces need the native export engine')
                    ax.barh(y, x, label=label) if trace.get('orientation') == 'h' else ax.bar(x, y, label=label)
                elif kind == 'histogram':
                    ax.hist(x, bins=trace.get('nbinsx', 30), label=label)
                else:
                    image = ax.imshow(array(trace['z']), aspect='auto', origin='upper')
                    if kind == 'heatmap':
                        fig.colorbar(image, ax=ax)
            layout = data.get('layout', {})
            for name, setter in [('xaxis', ax.set_xlabel), ('yaxis', ax.set_ylabel)]:
                axis = layout.get(name, {})
                title = axis.get('title', {})
                setter(title.get('text', '') if isinstance(title, dict) else title)
                if axis.get('type') == 'log':
                    (ax.set_xscale if name == 'xaxis' else ax.set_yscale)('log')
                if axis.get('tickformat') in ('.0%', '.1%', '%'):
                    from matplotlib.ticker import PercentFormatter
                    (ax.xaxis if name == 'xaxis' else ax.yaxis).set_major_formatter(PercentFormatter(1))
            if ax.get_legend_handles_labels()[0]:
                ax.legend(fontsize=8)
            return self.save(key, fig, 'plotly-reconstructed')
        except Exception:
            plt.close(fig)
            raise

    def chart(self, key, table, spec):
        columns, rows = table['columns'], table['data']
        def col(name):
            if name not in columns:
                raise ValueError(f'Column {name!r} absent from {columns}')
            return columns.index(name)
        kind = spec['kind']
        xi = col(spec['x'])
        yi = col(spec['y']) if kind != 'histogram' else None
        fig, ax = self.figure(spec.get('title', key))
        try:
            if kind == 'heatmap':
                vi = col(spec.get('value', 'value'))
                xs = list(dict.fromkeys(str(row[xi]) for row in rows))
                ys = list(dict.fromkeys(str(row[yi]) for row in rows))
                matrix = np.zeros((len(ys), len(xs)))
                for row in rows:
                    matrix[ys.index(str(row[yi])), xs.index(str(row[xi]))] += row[vi]
                im = ax.imshow(matrix, aspect='auto')
                ax.set_xticks(range(len(xs)), xs, rotation=45, ha='right')
                ax.set_yticks(range(len(ys)), ys)
                fig.colorbar(im, ax=ax)
            else:
                groups = defaultdict(list)
                gi = col(spec['group']) if spec.get('group') else None
                for row in rows:
                    groups[str(row[gi]) if gi is not None else ''].append(row)
                for group, group_rows in groups.items():
                    x = [r[xi] for r in group_rows]
                    y = [r[yi] for r in group_rows] if yi is not None else None
                    if kind == 'line':
                        ax.plot(x, y, marker='.', label=group or None)
                    elif kind == 'scatter':
                        ax.scatter(x, y, s=12, label=group or None)
                    elif kind == 'bar':
                        if len(groups) > 1:
                            raise ValueError('Grouped bars need separate explicit panels')
                        ax.bar([str(v) for v in x], y)
                    elif kind == 'histogram':
                        ax.hist(x, bins=spec.get('bins', 30), label=group or None)
                    else:
                        raise ValueError(f'Unsupported table chart kind: {kind}')
                if gi is not None:
                    ax.legend(fontsize=8)
            ax.set_xlabel(spec['x'])
            ax.set_ylabel(spec.get('y', 'Count'))
            return self.save(key, fig, f'table-{kind}')
        except Exception:
            plt.close(fig)
            raise

    def table(self, key, value, spec=None):
        table = self.source.table(key, value)
        if spec:
            self.chart(key, table, spec)
        columns, rows = table['columns'], table['data']
        limit = self.args.table_rows
        if len(rows) > limit:
            self.notes.append({'key': key, 'note': f'Table preview shows first {limit} of {len(rows)} rows; pass --table-rows to expand.'})
        shown = rows[:limit]
        simple_columns = [i for i in range(len(columns)) if not any(isinstance(row[i], (dict, list)) for row in shown)]
        if simple_columns:
            fig, ax = self.figure(f'{key} (first {len(shown)}/{len(rows)} rows)')
            ax.axis('off')
            width = max(10, min(40, 100 // len(simple_columns)))
            def cell_text(value):
                text = f'{value:.6g}' if number(value) else str(value)
                lines = textwrap.wrap(text, width)
                return '\n'.join(lines[:3]) + ('…' if len(lines) > 3 else '')
            texts = [[cell_text(row[i]) for i in simple_columns] for row in shown]
            artist = ax.table(cellText=texts, colLabels=[columns[i] for i in simple_columns], loc='center', cellLoc='left')
            artist.auto_set_font_size(False)
            artist.set_fontsize(max(5, min(9, 85 / max(1, len(simple_columns)))))
            artist.scale(1, 3.6)
            fig.tight_layout()
            fig.canvas.draw()
            canvas_renderer = fig.canvas.get_renderer()
            for cell in artist.get_celld().values():
                text_artist = cell.get_text()
                available_width = cell.get_window_extent(canvas_renderer).width * (1 - 2 * cell.PAD)
                lines = []
                for line in text_artist.get_text().split('\n'):
                    while len(line) > 1 and canvas_renderer.get_text_width_height_descent(line, text_artist.get_fontproperties(), False)[0] > available_width:
                        line = line[:-2] + '…'
                    lines.append(line)
                text_artist.set_text('\n'.join(lines))
                text_artist.set_clip_on(True)
                text_artist.set_clip_path(cell)
            self.save(key + '/table', fig, 'table-preview')
        count = 0
        omitted = 0
        missing = 0
        def media(cell, label):
            nonlocal count, omitted, missing
            if isinstance(cell, list):
                for i, item in enumerate(cell):
                    media(item, f'{label}/{i}')
            elif isinstance(cell, dict) and cell.get('_type') == 'image-file':
                if count >= self.args.max_media:
                    omitted += 1
                    return
                count += 1
                try:
                    self.image(label, cell)
                except Exception as exc:
                    self.skip(label, exc)
            elif cell == 'Image':
                missing += 1
        for ri, row in enumerate(shown):
            for ci, cell in enumerate(row):
                media(cell, f'{key}/row-{ri}/{columns[ci]}')
        if omitted:
            self.notes.append({'key': key, 'note': f'Omitted {omitted} images after --max-media={self.args.max_media}.'})
        if missing:
            self.skip(key + '/embedded-images', f'{missing} cells are literal Image placeholders in the run-file table. Supply the corresponding artifact table and media via --artifact-dir, or use --run to resolve them.')
        if not rows:
            self.skip(key, 'Empty table')

    def media(self, key, value, spec=None):
        if isinstance(value, list):
            for i, item in enumerate(value[:self.args.max_media]):
                self.media(f'{key}/{i}', item)
            if len(value) > self.args.max_media:
                self.notes.append({'key': key, 'note': f'List limited to {self.args.max_media} items.'})
            return
        if not isinstance(value, dict):
            self.skip(key, f'Unsupported value {type(value).__name__}')
            return
        kind = value.get('_type', '')
        if kind == 'image-file':
            self.image(key, value)
        elif kind == 'images/separated':
            names = value.get('filenames', [])
            if not names and value.get('count') == 1 and value.get('path'):
                names = [value['path']]
            if not names:
                raise ValueError('Image batch has no filenames; use original media files')
            self.media(key, [{'_type': 'image-file', 'path': p} for p in names])
        elif kind == 'histogram':
            self.histogram(key, value)
        elif kind == 'plotly-file':
            self.plotly(key, value)
        elif kind in ('table-file', 'table') or ('columns' in value and 'data' in value):
            self.table(key, value, spec)
        else:
            self.skip(key, f'Unsupported W&B type {kind or "object"}; keep original data and add a renderer or an explicit table spec')

    def grids(self, title):
        if not self.panels:
            return []
        paths = []
        per_page = self.args.page_size
        for page, start in enumerate(range(0, len(self.panels), per_page), 1):
            panels = self.panels[start:start + per_page]
            columns = min(self.args.columns, len(panels))
            rows = math.ceil(len(panels) / columns)
            cw, ch = self.args.tile_width, self.args.tile_height
            canvas = Image.new('RGB', (columns * cw, 90 + rows * ch), '#e8edf3')
            draw = ImageDraw.Draw(canvas)
            draw.text((20, 12), title[:150], fill='#12243a', font=font(23))
            draw.text((20, 49), f'Page {page} | {start + 1}-{start + len(panels)} of {len(self.panels)} panels | full-resolution files in panels/', fill='#39495a', font=font(16))
            for i, panel in enumerate(panels):
                x, y = i % columns * cw, 90 + i // columns * ch
                draw.rectangle((x + 6, y + 6, x + cw - 6, y + ch - 6), fill='white')
                label = '\n'.join(textwrap.wrap(panel['key'], max(16, cw // 10))[:2])
                draw.text((x + 14, y + 12), label, fill='#12243a', font=font(17))
                with Image.open(panel['png']) as original:
                    image = original.convert('RGB')
                    available = ch - (125 if panel.get('caption') else 85)
                    image.thumbnail((cw - 28, available), Image.Resampling.LANCZOS)
                    canvas.paste(image, (x + (cw - image.width) // 2, y + 65 + (available - image.height) // 2))
                if panel.get('caption'):
                    caption = '\n'.join(textwrap.wrap(panel['caption'], max(15, cw // 9))[:2])
                    draw.text((x + 14, y + ch - 46), caption, fill='#39495a', font=font(14))
                panel['collage_page'] = page
            path = self.output / f'collage-{page:03d}.png'
            canvas.save(path)
            paths.append(str(path))
            canvas.close()
        return paths
