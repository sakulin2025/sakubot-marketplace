"""GitHub transport for the SakuBot market. Never pass credentials to source repositories."""
import asyncio
import os
from pathlib import Path
import subprocess
import httpx

MARKET = 'sakulin2025/sakubot-marketplace'


def git(directory, *args, token=None):
    env = dict(PATH=os.environ['PATH'], GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='https', LC_ALL='C')
    if token:
        env.update(GIT_ASKPASS=str(Path(directory).parent / 'askpass'), SBP_TOKEN=token)
    try:
        result = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false',
                                 *args], cwd=directory, env=env, timeout=90, capture_output=True)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError('Git 操作失败或超时，请检查网络和路径') from None
    if result.returncode:
        raise ValueError(f'Git {args[0]} 失败，请检查仓库、分支及权限')
    return result.stdout.decode().strip()


class GitHub:
    def __init__(self, token):
        if not token or not token.isascii() or not token.isprintable():
            raise ValueError('请在插件设置中配置 GitHub 发布令牌')
        self.token = token

    async def request(self, path, *, body=None, optional=False, params=None):
        try:
            async with httpx.AsyncClient(base_url='https://api.github.com', timeout=25,
                                         headers={'Authorization': 'Bearer ' + self.token}) as client:
                response = await client.request('POST' if body is not None else 'GET', path,
                                                json=body, params=params)
                if optional and response.status_code == 404:
                    return None
                if not response.is_success:
                    raise ValueError(f'GitHub HTTP {response.status_code}，请检查授权、组织策略和分支状态')
                return response.json()
        except httpx.HTTPError:
            raise ValueError('GitHub 连接失败，请查询投稿状态后重试') from None

    async def identity(self):
        user = await self.request('/user')
        repo = await self.request('/repos/' + MARKET)
        return {'login': user['login'].lower(), 'account_id': user['id'],
                'direct': bool(repo.get('permissions', {}).get('push')), 'admin': bool(repo.get('permissions', {}).get('admin'))}

    async def fork(self, target):
        fork = await self.request('/repos/' + target, optional=True)
        if fork is None:
            await self.request('/repos/' + MARKET + '/forks', body={})
            for _ in range(10):
                await asyncio.sleep(2)
                fork = await self.request('/repos/' + target, optional=True)
                if fork:
                    break
        if not fork or fork.get('parent', {}).get('full_name', '').lower() != MARKET:
            raise ValueError('Fork 尚未就绪或同名仓库不属于此市场，请检查后重试')

    async def find(self, plan):
        owner = plan['target'].split('/')[0]
        rows = await self.request('/repos/' + MARKET + '/pulls',
                                  params={'head': owner + ':' + plan['branch'], 'base': 'main', 'state': 'all'})
        return next((pr for pr in rows if (pr['head'].get('repo') or {}).get('full_name','').lower() == plan['target']), None)

    async def status(self, number):
        pr = await self.request(f'/repos/{MARKET}/pulls/{number}')
        reviews = await self.request(f'/repos/{MARKET}/pulls/{number}/reviews')
        checks = await self.request(f"/repos/{MARKET}/commits/{pr['head']['sha']}/check-runs")
        return {'number': number, 'url': pr['html_url'], 'state': 'merged' if pr['merged'] else pr['state'],
                'reviews': [{'reviewer': (x.get('user') or {}).get('login'), 'state': x['state']} for x in reviews],
                'requested': [x['login'] for x in pr.get('requested_reviewers', [])],
                'checks': [{'name': x['name'], 'status': x['conclusion'] or x['status']} for x in checks['check_runs']]}

    def push(self, repo, plan):
        askpass = repo.parent / 'askpass'
        askpass.write_text('#!/bin/sh\ncase "$1" in *Username*) echo x-access-token;; *) printf "%s\\n" "$SBP_TOKEN";; esac\n')
        askpass.chmod(0o700)
        git(repo, 'push', 'https://github.com/' + plan['target'] + '.git',
            'HEAD:refs/heads/' + plan['branch'], token=self.token)
