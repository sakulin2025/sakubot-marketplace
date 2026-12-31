import asyncio
from pathlib import Path
import tempfile
import time
import uuid
from sakubot.plugin import Plugin
from .github import GitHub
from . import publisher


class Extension(Plugin):
    name = 'sbp_devtool'

    def setup(self):
        self.config = self.configure({'token': ''}, secrets=('token',))
        self.lock = asyncio.Lock()
        self.previews = {}
        for handler in (self.account, self.prepare, self.submit, self.status):
            self.skill_function(handler, skill='publish', audience='main')

    def client(self):
        return GitHub(self.config['token'].strip())

    async def account(self):
        """检查发布账号和目标仓库的写入、管理权限。"""
        return await self.client().identity()

    async def prepare(self, path: str, market_owned: bool = False):
        """预检插件并生成 15 分钟有效的预览，尚不推送。
        Args:
            path: 容器内独立插件 Git 仓库根目录的绝对路径
            market_owned: 仅仓库管理员向 root 投稿时开启
        """
        api = self.client()
        identity = await api.identity()
        with tempfile.TemporaryDirectory() as work:
            plan = await asyncio.to_thread(publisher.prepare, Path(work), path, identity, market_owned)
        # Reuse a branch for revisions of an open PR, never reuse a merged or closed one.
        plan['branch'] += '-' + uuid.uuid4().hex[:12]
        key = plan['package_id'] + ':' + str(plan['account_id'])
        previous = self.state.get('branch:' + key)
        if previous:
            pr = await api.find({**plan, 'branch': previous})
            if not pr or pr['state'] == 'open':
                plan['branch'] = previous
        ref = await api.request('/repos/' + plan['target'] + '/git/ref/heads/' + plan['branch'], optional=True)
        plan['head'] = ref['object']['sha'] if ref else ''
        now = time.monotonic()
        self.previews = {k:v for k,v in self.previews.items() if v[0] > now}
        preview_id = uuid.uuid4().hex
        self.previews[preview_id] = (now + 900, path, market_owned, plan, key)
        return {**plan, 'preview_id': preview_id}

    async def submit(self, preview_id: str, confirm: bool):
        """用户确认预览后提交，创建或更新同一 PR，不合并。"""
        async with self.lock:
            saved = self.previews.get(preview_id)
            if not confirm or not saved or saved[0] <= time.monotonic():
                raise ValueError('请先预检并确认有效预览')
            _, path, market_owned, plan, key = saved
            api = self.client()
            with tempfile.TemporaryDirectory() as work:
                fresh = await asyncio.to_thread(publisher.prepare, Path(work), path, await api.identity(), market_owned)
                if any(fresh[k] != plan[k] for k in fresh if k != 'branch'):
                    raise ValueError('账号、源码或市场发生变化，请重新预览')
                self.state.set('branch:' + key, plan['branch'])
                result = await publisher.submit(api, Path(work), plan)
            self.previews.pop(preview_id, None)
            return result

    async def status(self, number: int):
        """按 GitHub PR 编号查询投稿状态、审核和 CI。"""
        if number <= 0:
            raise ValueError('PR 编号无效')
        return await self.client().status(number)
