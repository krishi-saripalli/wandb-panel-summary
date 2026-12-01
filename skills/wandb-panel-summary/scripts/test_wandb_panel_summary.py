import base64
import errno
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from wandb_panel_summary import ignore_output, selector
from wandb_render import Renderer, array
from wandb_source import Source, flatten, parse_run, safe_path


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wandb-panel-test-')
        self.root = Path(self.temp.name)
        self.args = SimpleNamespace(run=None, files_dir=str(self.root), summary=None, config=None, history=None, artifact=[], artifact_dir=[], min_step=None, max_step=None, max_rows=100, x_key='step', prefix=['train'], include=[], exclude=[], separator='/', panel_width=640, panel_height=400, dpi=100, plotly_engine='matplotlib', table_rows=2, max_media=3, page_size=2, columns=2, tile_width=320, tile_height=240)
        self.source = Source(self.args, self.root / 'data')
        self.renderer = Renderer(self.args, self.source, self.root / 'out')

    def tearDown(self):
        import matplotlib.pyplot as plt
        plt.close('all')
        try:
            self.temp.cleanup()
        except OSError as exc:
            if exc.errno != errno.ENOTEMPTY:
                raise
            time.sleep(0.1)
            self.temp.cleanup()

    def test_sparse_history_and_truncation(self):
        self.source.run = Mock(lastHistoryStep=4)
        self.source.run.scan_history.return_value = iter([{'_step': 0, 'step': 10, 'train/a': 2}, {'_step': 1, 'step': 20, 'train/b': 4}, {'_step': 2, 'step': 30, 'train/a': 1}])
        self.args.max_rows = 2
        latest = self.source.scan(selector(self.args))
        self.assertEqual(latest['train/a'], (2, 0))
        self.assertEqual(latest['train/b'], (4, 1))
        self.assertFalse(self.source.metadata['history_complete'])
        self.source.run.scan_history.assert_called_once_with(page_size=1000, min_step=None, max_step=5)

    def test_historical_interval(self):
        self.args.min_step = 1
        self.args.max_step = 3
        path = self.root / 'history.jsonl'
        path.write_text(''.join(json.dumps({'_step': i, 'step': i * 10, 'train/a': i}) + '\n' for i in range(4)))
        self.args.history = str(path)
        self.assertEqual(self.source.scan(selector(self.args))['train/a'], (2, 2))
        self.assertEqual(len(self.source.history), 2)

    def test_selection_and_path_boundaries(self):
        select = selector(self.args)
        self.assertTrue(select('train/loss'))
        self.assertFalse(select('training/loss'))
        self.assertFalse(select('val/loss'))
        self.assertFalse(select('step'))
        with self.assertRaises(ValueError):
            safe_path(self.root, '../escape')
        self.assertEqual(parse_run('https://wandb.ai/a/b/runs/c/workspace?x=1'), 'a/b/c')
        self.assertEqual(flatten({'train': {'a': 1}, 'train/h': {'_type': 'histogram', 'values': [1]}})['train/a'], 1)

    def test_histograms_and_vector_output(self):
        for name, value in [('standard', {'bins': [0, 1, 2], 'values': [2, 3]}), ('packed', {'packedBins': {'min': -1, 'size': 0.5, 'count': 2}, 'values': [2, 3]})]:
            panel = self.renderer.histogram(name, value)
            self.assertTrue(Path(panel['svg']).is_file())
            self.assertEqual(panel['dimensions'], [640, 400])
        with self.assertRaises(ValueError):
            self.renderer.histogram('invalid', {'bins': [0, 1], 'values': [1, 2]})

    def test_original_media_and_pagination(self):
        original = self.root / 'image.png'
        Image.new('RGB', (1003, 301), '#336699').save(original)
        panel = self.renderer.image('val/image', {'path': 'image.png'})
        self.assertEqual(panel['dimensions'], [1003, 301])
        self.assertEqual(Path(panel['original']).read_bytes(), original.read_bytes())
        self.renderer.scalar('train/a', [(0, 2), (1, 1)])
        self.renderer.scalar('train/b', [(0, 3), (1, 2)])
        pages = self.renderer.grids('test')
        self.assertEqual(len(pages), 2)
        with Image.open(pages[0]) as image:
            self.assertEqual(image.size, (640, 330))

    def test_plotly_typed_arrays_and_unsupported(self):
        data = np.array([1.5, 2.5], dtype='<f8')
        encoded = {'bdata': base64.b64encode(data.tobytes()).decode(), 'dtype': 'f8'}
        np.testing.assert_array_equal(array(encoded), data)
        path = self.root / 'plot.json'
        path.write_text(json.dumps({'data': [{'type': 'scatter', 'x': [0, 1], 'y': encoded, 'mode': 'lines+markers'}]}))
        panel = self.renderer.plotly('val/plot', {'path': path.name})
        self.assertEqual(panel['kind'], 'plotly-reconstructed')
        path.write_text(json.dumps({'data': [{'type': 'surface'}]}))
        with self.assertRaisesRegex(ValueError, 'native'):
            self.renderer.plotly('val/surface', {'path': path.name})

    def test_table_images_specs_and_omissions(self):
        Image.new('RGB', (27, 19), 'red').save(self.root / 'cell.png')
        table = {'columns': ['x', 'y', 'media'], 'data': [[i, i * 2, [{'_type': 'image-file', 'path': 'cell.png'}]] for i in range(3)]}
        self.renderer.table('val/table', table, {'kind': 'line', 'x': 'x', 'y': 'y'})
        self.assertEqual(len(self.renderer.panels), 4)
        self.assertTrue(any('first 2 of 3' in v['note'] for v in self.renderer.notes))
        self.assertEqual(self.renderer.skipped, [])
        self.renderer.table('val/placeholders', {'columns': ['photo'], 'data': [['Image']]})
        self.assertTrue(any('placeholders' in v['reason'] for v in self.renderer.skipped))

    def test_custom_chart_config(self):
        self.source.charts = {'val/pr': {'panel_config': {'panelDefId': 'wandb/area-under-curve/v0', 'fieldSettings': {'x': 'recall', 'y': 'precision', 'class': 'label'}, 'userQuery': {'args': [{'name': 'tableKey', 'value': 'Custom Chart Tables/val/pr_table'}]}}}}
        specs = self.source.chart_specs()
        self.assertEqual(specs['Custom Chart Tables/val/pr_table']['group'], 'label')
        self.assertEqual(specs['Custom Chart Tables/val/pr_table']['x'], 'recall')
        self.args.prefix = ['val']
        self.assertTrue(selector(self.args, {'Custom Chart Tables/val/pr_table': 'val/pr'})('Custom Chart Tables/val/pr_table'))

    def test_table_chart_types(self):
        table = {'columns': ['x', 'y', 'value'], 'data': [[0, 0, 2], [1, 1, 4]]}
        for kind in ['line', 'scatter', 'bar', 'histogram', 'heatmap']:
            panel = self.renderer.chart('val/' + kind, table, {'kind': kind, 'x': 'x', 'y': 'y', 'value': 'value'})
            self.assertEqual(panel['kind'], 'table-' + kind)

    def test_artifact_table_media(self):
        artifact_root = self.root / 'artifact'
        (artifact_root / 'val').mkdir(parents=True)
        (artifact_root / 'media').mkdir()
        Image.new('RGB', (41, 29), 'green').save(artifact_root / 'media' / 'photo.png')
        (artifact_root / 'val' / 'examples.table.json').write_text(json.dumps({'columns': ['picture'], 'data': [[{'_type': 'image-file', 'path': 'media/photo.png'}]]}))
        self.source.artifact_dirs['val/examples'] = str(artifact_root)
        self.renderer.table('val/examples', {'artifact_path': 'wandb-client-artifact://opaque/val/examples.table.json'})
        self.assertEqual(self.renderer.panels[0]['dimensions'], [41, 29])
        self.assertEqual(self.source.metadata['table_artifacts'][0]['root'], str(artifact_root))
        self.assertEqual(self.source.metadata['table_artifacts'][0]['table_entry'], 'val/examples.table.json')
        self.assertEqual(self.renderer.skipped, [])

    def test_table_text_fits_cells(self):
        self.args.panel_width = 1400
        self.args.panel_height = 875
        self.args.dpi = 200
        checked = []
        def inspect_table(key, fig, kind):
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
            for cell in fig.axes[0].tables[0].get_celld().values():
                text = cell.get_text()
                available = cell.get_window_extent(renderer).width * (1 - 2 * cell.PAD)
                for line in text.get_text().split('\n'):
                    width = renderer.get_text_width_height_descent(line, text.get_fontproperties(), False)[0]
                    self.assertLessEqual(width, available + 1)
                self.assertTrue(text.get_clip_on())
            checked.append(True)
        with patch.object(self.renderer, 'save', side_effect=inspect_table):
            self.renderer.table('val/example', {'columns': ['example', 'target_sparsity', 'prompt'], 'data': [[35845, 0.7, 'A man stands confidently at a well-set dining table, engaging in conversation. ' * 4]]})
        self.assertTrue(checked)

    def test_gitignore_and_cli(self):
        subprocess.run(['git', 'init', '--quiet', str(self.root)], check=True)
        ignore = self.root / '.gitignore'
        ignore.write_text('existing-rule\n')
        script = Path(__file__).with_name('wandb_panel_summary.py')
        history = self.root / 'h.jsonl'
        history.write_text('{"_step":0,"step":2,"train/a":5}\n{"_step":1,"step":4,"train/a":3}\n')
        command = [sys.executable, str(script), '--history', str(history), '--project-dir', str(self.root), '--prefix', 'train', '--x-key', 'step', '--panel-width', '640', '--panel-height', '400']
        discovered = subprocess.run(command + ['--list'], capture_output=True, text=True)
        self.assertEqual(discovered.returncode, 0, discovered.stderr)
        self.assertEqual(ignore.read_text(), 'existing-rule\n')
        self.assertFalse((self.root / 'wandb-visuals').exists())
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        manifest = json.loads(Path(output['manifest']).read_text())
        self.assertEqual(len(manifest['panels']), 1)
        self.assertEqual(manifest['source']['rows'], 2)
        self.assertEqual(ignore.read_text(), 'existing-rule\n/wandb-visuals/\n')
        ignore_output(self.root, self.root / 'wandb-visuals')
        self.assertEqual(ignore.read_text().count('/wandb-visuals/'), 1)
        checked = subprocess.run(['git', '-C', str(self.root), 'check-ignore', '--quiet', output['collages'][0]])
        self.assertEqual(checked.returncode, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
