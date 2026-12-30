"""Check the marketplace and execute the documented factory example offline."""

import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SWARM = ROOT / 'plugins/dynamic-swarm/skills/dynamic-swarm'


class PackageTests(unittest.TestCase):
    def test_actual_hub_is_current(self):
        subprocess.run([sys.executable, "-B", "hub.py", "check"], cwd=ROOT,
                       check=True, timeout=15, stdout=subprocess.PIPE)

    def test_discovery_and_relative_links(self):
        market = json.loads((ROOT / '.agents/plugins/marketplace.json').read_text(encoding='utf8'))
        self.assertEqual(market['name'], 'jonah-davis')
        names = [entry['name'] for entry in market['plugins']]
        self.assertTrue({'dynamic-swarm', 'screen-cv', 'asd-ste100-writing'} <= set(names))
        self.assertCountEqual(names, [p.name for p in (ROOT / 'plugins').iterdir() if p.is_dir()])
        docs = [ROOT / 'README.md']
        for entry in market['plugins']:
            name = entry['name']
            self.assertEqual(entry['source'], {'source': 'local', 'path': './plugins/' + name})
            folder = ROOT / entry['source']['path']
            manifest = json.loads((folder / 'plugin.json').read_text(encoding='utf8'))
            self.assertEqual(manifest['name'], name)
            skill = folder / 'skills' / name
            text = (skill / 'SKILL.md').read_text(encoding='utf8')
            self.assertTrue(text.startswith('---\n'))
            self.assertIn('\n---\n', text[4:])
            if (skill / 'agents/openai.yaml').exists():
                self.assertIn('$' + name, (skill / 'agents/openai.yaml').read_text(encoding='utf8'))
            docs.extend(skill.rglob('*.md'))
        for doc in docs:
            for url in re.findall(r'\]\(([^)]+)\)', doc.read_text(encoding='utf8')):
                if not url.startswith(('https://', '#')):
                    link = (doc.parent / url.split('#')[0]).resolve()
                    self.assertIn(ROOT, link.parents)
                    self.assertTrue(link.is_file(), f'Broken link in {doc.name}: {url}')

    def test_software_factory_example(self):
        source = (SWARM / 'references/software-factory.md').read_text(encoding='utf8')
        with tempfile.TemporaryDirectory() as tmp:
            def run(script, *args):
                return subprocess.run([sys.executable, '-B', str(SWARM / 'scripts' / script),
                                       'run.sqlite', *args], cwd=tmp, check=True, timeout=15,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True).stdout

            def cli(*args):
                return json.loads(run('swarm.py', *args))

            cli('init', 'Exercise the documented example', '--host-max-agents', '4')
            for line in source.splitlines():
                if line.startswith('python swarm.py run.sqlite queue '):
                    cli(*shlex.split(line)[3:])
            for jobs in [('parser', 'cases'), ('integrate',), ('verify',)]:
                wave = cli('propose', '--json')
                self.assertCountEqual([t['id'] for t in wave['selected']], jobs)
                for job in jobs:
                    cli('claim', wave['wave'], job)
                    cli('started', job, '/root/' + job)
                for job in jobs:
                    cli('settle', job, 'done', f'Checked {job}')
            cli('finish', 'done', 'Verified candidate')
            self.assertIn('Checked verify', run('swarm_view.py', '--agent', 'verify'))
            self.assertIn('Verified candidate', run('swarm_view.py'))


if __name__ == '__main__':
    unittest.main()
