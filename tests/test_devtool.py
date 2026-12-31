"""Offline tests with SakuBot and plugins/root on PYTHONPATH."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sbp_devtool import Extension, publisher
from sbp_devtool.github import git
from sakubot.store import Store

ROOT = Path(__file__).resolve().parents[1]


def local(repo, *args):
    return subprocess.check_output(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.test',
                                    *map(str, args)], cwd=repo, stderr=subprocess.PIPE).decode().strip()


class Submission(unittest.IsolatedAsyncioTestCase):
    def test_validator_matches_market(self):
        self.assertEqual((ROOT / 'scripts/validate_submission.py').read_bytes(),
                         (ROOT / 'plugins/root/sbp_devtool/validator.py').read_bytes())

    async def test_fork(self):
        await self.exercise(False)

    async def test_direct(self):
        await self.exercise(True)

    async def exercise(self, direct):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        upstream, source = root / 'market-main', root / 'source'
        upstream.mkdir()
        shutil.copytree(ROOT / 'plugins/root/sbp_devtool', source, ignore=shutil.ignore_patterns('__pycache__'))
        for path in (upstream, source):
            local(path, 'init', '-b', 'main')
            local(path, 'add', '.')
            local(path, 'commit', '--allow-empty', '-m', 'init')
        base = git(upstream, 'rev-parse', 'main')
        remote = upstream if direct else root / 'fork'
        def transport(repo, *args):
            if args[0] == 'clone':
                return local(repo, 'clone', upstream, args[-1])
            if args[0] == 'fetch':
                return local(repo, 'fetch', remote, args[-1])
            return git(repo, *args)

        store = Store(root)
        self.addCleanup(store.db.close)
        plugin = Extension(SimpleNamespace(store=store, config=SimpleNamespace(root=root)))
        plugin.skill_function = lambda *a, **kw: self.assertEqual(kw['audience'], 'main')
        plugin.setup()
        api = AsyncMock()
        plugin.client = lambda: api
        api.identity.return_value = dict(login='alice', account_id=7, direct=direct, admin=direct)
        api.find.return_value = None
        api.push = lambda repo, plan: local(repo, 'push', remote, 'HEAD:refs/heads/' + plan['branch'])
        def request(path, body=None, optional=False):
            if body:
                self.assertEqual(body['base'], 'main')
                api.find.return_value = dict(html_url='mock', number=1, user={'id': 7}, state='open')
                return api.find.return_value
            if not remote.exists():
                return None
            try:
                return {'object': {'sha': local(remote, 'rev-parse', path.split('/git/ref/')[1])}}
            except subprocess.CalledProcessError:
                return None
        api.request.side_effect = request
        api.fork.side_effect = lambda target: remote.exists() or local(root, 'clone', '--bare', upstream, remote)
        with patch.object(publisher, 'git', transport):
            if not direct:
                with self.assertRaises(ValueError):
                    await plugin.prepare(str(source), True)
            preview = await plugin.prepare(str(source), direct)
            self.assertEqual(preview['package_id'], 'sbp_devtool@' + ('root' if direct else 'alice'))
            with self.assertRaises(ValueError):
                await plugin.submit(preview['preview_id'], False)
            result = await plugin.submit(preview['preview_id'], True)
            stale = await plugin.prepare(str(source), direct)
            (source / 'README.md').write_text('updated')
            with self.assertRaises(ValueError):
                await plugin.prepare(str(source), direct)
            local(source, 'add', '.')
            local(source, 'commit', '-m', 'revision')
            with self.assertRaises(ValueError):
                await plugin.submit(stale['preview_id'], True)
            revision = await plugin.prepare(str(source), direct)
            self.assertEqual(result, await plugin.submit(revision['preview_id'], True))
            self.assertEqual(local(remote, 'show', result['branch'] + ':' + preview['directory'] + '/README.md'), 'updated')
            self.assertEqual(git(upstream, 'rev-parse', 'main'), base)

    async def test_custom_icon_preview_and_svg_rejection(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        upstream, source = root / 'market-main', root / 'source'
        upstream.mkdir()
        source.mkdir()
        (source / '__init__.py').write_text('from sakubot.plugin import Plugin\nclass Extension(Plugin):\n    name = "demo_icon"\n', encoding='utf-8', newline='\n')
        (source / 'plugin.json').write_text('{"name":"demo_icon","label":"Demo","version":"1.0.0","icon":"chat"}\n', encoding='utf-8', newline='\n')
        (source / 'icon.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/></svg>\n', encoding='utf-8', newline='\n')
        for path in (upstream, source):
            local(path, 'init', '-b', 'main')
            local(path, 'add', '.')
            local(path, 'commit', '--allow-empty', '-m', 'init')

        def transport(repo, *args):
            if args[0] == 'clone':
                return local(repo, 'clone', upstream, args[-1])
            return git(repo, *args)

        store = Store(root)
        self.addCleanup(store.db.close)
        plugin = Extension(SimpleNamespace(store=store, config=SimpleNamespace(root=root)))
        plugin.skill_function = lambda *a, **kw: None
        plugin.setup()
        api = AsyncMock()
        plugin.client = lambda: api
        api.identity.return_value = dict(login='alice', account_id=7, direct=False, admin=False)
        api.find.return_value = None
        api.request.return_value = None

        with patch.object(publisher, 'git', transport):
            preview = await plugin.prepare(str(source), False)
            self.assertTrue(preview['has_custom_icon'])
            self.assertIn('A\tplugins/alice/demo_icon/icon.svg', preview['changes'])

            (source / 'icon.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>\n', encoding='utf-8', newline='\n')
            local(source, 'add', '.')
            local(source, 'commit', '-m', 'unsafe svg')
            with self.assertRaises(ValueError):
                await plugin.prepare(str(source), False)
