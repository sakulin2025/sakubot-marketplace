"""Prepare an isolated PR from a clean Git snapshot. Only the selected package may change."""
import asyncio
import json
from pathlib import Path
import shutil
import tarfile
from packaging.version import Version
from .github import MARKET, git
from .validator import ID_RE, GITHUB_USER_RE, inspect_package


def snapshot(work, path, owner):
    root = Path(path)
    if not root.is_absolute() or not root.is_dir() or Path(git(root, 'rev-parse', '--show-toplevel')) != root.resolve():
        raise ValueError('请提供容器内独立 Git 仓库根目录的绝对路径')
    commit = git(root, 'rev-parse', 'HEAD')
    if git(root, 'status', '--porcelain'):
        raise ValueError('工作区不干净，请先提交更改')
    entries = git(root, 'ls-tree', '-r', '-z', commit).split('\0')
    for entry in filter(None, entries):
        filename = Path(entry.split('\t', 1)[1]).name
        if entry.startswith('160000 ') or filename in {'.env', 'id_rsa', 'id_ed25519'}:
            raise ValueError('快照包含子模块或敏感文件，请先检查')
    archive = work / 'snapshot.tar'
    git(root, 'archive', '--format=tar', '--output', str(archive), commit)
    source = work / 'snapshot'
    with tarfile.open(archive) as tar:
        if any(not (entry.isfile() or entry.isdir()) for entry in tar):
            raise ValueError('快照包含符号链接或特殊文件')
        tar.extractall(source, filter='data')
    try:
        name = json.loads((source / 'plugin.json').read_text(encoding='utf-8-sig'))['name']
    except (OSError, KeyError, TypeError, ValueError):
        raise ValueError('请检查仓库根目录的 plugin.json') from None
    if not isinstance(name, str) or not ID_RE.fullmatch(name):
        raise ValueError('插件短 ID 无效')
    meta = inspect_package(source, owner, name)
    return source, commit, name, meta


def prepare(work, path, identity, market_owned):
    login = identity['login']
    if not GITHUB_USER_RE.fullmatch(login) or (market_owned and not identity['admin']) or (login == 'root' and not market_owned):
        raise ValueError('root 命名空间仅供市场管理员使用')
    owner = 'root' if market_owned else login
    source, commit, name, meta = snapshot(work, path, owner)
    target = MARKET if identity['direct'] else login + '/' + MARKET.split('/')[1]
    branch = f"plugin/{owner}/{name}-{identity['account_id']}"
    repo = work / 'market'
    git(work, 'clone', '--quiet', '--single-branch', '--branch', 'main', 'https://github.com/' + MARKET + '.git', str(repo))
    base = git(repo, 'rev-parse', 'HEAD')
    relative = f'plugins/{owner}/{name}'
    dest = repo / relative
    if any(p.is_symlink() for p in (dest, dest.parent, dest.parent.parent)):
        raise ValueError('市场目录无效')
    previous = ''
    if dest.exists():
        previous = json.loads((dest / 'plugin.json').read_text())['version']
        if Version(meta['version']) <= Version(previous):
            raise ValueError('投稿版本必须高于市场 main 的 ' + previous)
        shutil.rmtree(dest)
    shutil.copytree(source, dest)
    git(repo, 'add', '-f', '--', relative)
    tree = git(repo, 'write-tree')
    changes = git(repo, '-c', 'core.quotePath=false', 'diff', '--cached', '--name-status',
                  '--no-renames', '--', relative).splitlines()
    if not changes:
        raise ValueError('没有待发布的更改')
    return {**identity, 'market': MARKET, 'target': target, 'branch': branch, 'base': base,
            'commit': commit, 'tree': tree, 'package_id': name + '@' + owner, 'directory': relative,
            'previous': previous, 'version': meta['version'], 'dependencies': meta['dependencies'],
            'page_mode': meta['page_mode'], 'has_custom_icon': bool(meta.get('icon_data')), 'changes': changes}


def commit_tree(repo, plan, head):
    parents = ['-p', plan['base']]
    if head:
        git(repo, 'fetch', 'https://github.com/' + plan['target'] + '.git', 'refs/heads/' + plan['branch'])
        if git(repo, 'rev-parse', 'FETCH_HEAD') != head:
            raise ValueError('投稿分支已变化，请重新预览')
        paths = git(repo, 'diff', '--name-only', '--no-renames', '-z', plan['base'] + '...FETCH_HEAD').strip('\0')
        if paths and any(not p.startswith(plan['directory'] + '/') for p in paths.split('\0')):
            raise ValueError('投稿分支包含其他目录的更改')
        if git(repo, 'rev-parse', 'FETCH_HEAD^{tree}') == plan['tree']:
            return False
        parents = ['-p', head, '-p', plan['base']]
    sha = git(repo, '-c', 'user.name=' + plan['login'], '-c',
              f"user.email={plan['account_id']}+{plan['login']}@users.noreply.github.com",
              'commit-tree', plan['tree'], *parents, '-m', title(plan))
    git(repo, 'update-ref', 'HEAD', sha)
    return True


def title(plan):
    return plan['package_id'] + ' v' + plan['version']


async def submit(api, work, plan):
    if not plan['direct']:
        await api.fork(plan['target'])
    pr = await api.find(plan)
    if pr and pr['state'] != 'open':
        raise ValueError('旧投稿已关闭，请重新预览后使用新分支')
    ref = await api.request('/repos/' + plan['target'] + '/git/ref/heads/' + plan['branch'], optional=True)
    head = ref['object']['sha'] if ref else ''
    if head != plan['head'] and (not ref or (await api.request(
            '/repos/' + plan['target'] + '/git/commits/' + head))['tree']['sha'] != plan['tree']):
        raise ValueError('投稿分支已变化，请重新预览')
    if pr and pr['user']['id'] != plan['account_id']:
        raise ValueError('不能更新其他用户的 PR')
    repo = work / 'market'
    if await asyncio.to_thread(commit_tree, repo, plan, head):
        await asyncio.to_thread(api.push, repo, plan)
    if not pr:
        prefix = '' if plan['direct'] else plan['login'] + ':'
        pr = await api.request('/repos/' + MARKET + '/pulls', body={
            'title': title(plan), 'head': prefix + plan['branch'], 'base': 'main',
            'body': 'Source commit: ' + plan['commit']})
    return {'url': pr['html_url'], 'number': pr['number'], 'branch': plan['branch']}
