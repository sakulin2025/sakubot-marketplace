#!/usr/bin/env python3
"""Helpers for cross-author plugin update approval and PR notifications."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

APPROVAL_COMMENT_MARKER = '<!-- sakubot-author-approval -->'
APPROVAL_LABEL = 'awaiting-author-approval'
_DECISION_STATES = frozenset({'APPROVED', 'CHANGES_REQUESTED', 'DISMISSED'})


def load_json_items(path: Path) -> list[dict]:
    """Load a JSON list or concatenated JSON lists produced by `gh api --paginate`."""
    text = path.read_text(encoding='utf-8').strip()
    if not text:
        return []
    decoder = json.JSONDecoder()
    items: list[dict] = []
    pos = 0
    length = len(text)
    while pos < length:
        while pos < length and text[pos].isspace():
            pos += 1
        if pos >= length:
            break
        obj, pos = decoder.raw_decode(text, pos)
        if isinstance(obj, list):
            items.extend(entry for entry in obj if isinstance(entry, dict))
        elif isinstance(obj, dict):
            items.append(obj)
        else:
            raise ValueError('JSON 内容必须是数组或对象')
    return items


def collect_plugin_targets(paths: list[str]) -> dict[str, list[str]]:
    """Group changed `plugins/<owner>/<plugin_id>/...` paths by lowercase owner."""
    grouped: dict[str, set[str]] = {}
    for raw in paths:
        path = (raw or '').strip()
        if not path:
            continue
        parts = path.split('/')
        if len(parts) < 4 or parts[0] != 'plugins':
            continue
        owner = parts[1].lower()
        plugin_id = parts[2]
        if owner and plugin_id:
            grouped.setdefault(owner, set()).add(plugin_id)
    return {owner: sorted(plugins) for owner, plugins in sorted(grouped.items())}


def foreign_owner_plugins(
    owner_plugins: dict[str, list[str]],
    actor: str,
    *,
    admin: bool = False,
) -> dict[str, list[str]]:
    """Return non-root plugin owners that differ from the PR author."""
    own = {actor.lower()} - {'root'}
    if admin:
        own.add('root')
    return {
        owner: list(plugins)
        for owner, plugins in sorted(owner_plugins.items())
        if owner not in own and owner != 'root'
    }


def resolve_approved_owners(reviews: list[dict], head_sha: str) -> set[str]:
    """Return lowercase GitHub logins whose latest decision is APPROVED on `head_sha`."""
    target_sha = (head_sha or '').strip()
    if not target_sha:
        return set()

    ordered = sorted(
        (
            (
                str(review.get('submitted_at') or ''),
                int(review.get('id') or 0) if str(review.get('id') or '').isdigit() else 0,
                idx,
                review,
            )
            for idx, review in enumerate(reviews)
            if isinstance(review, dict)
        ),
        key=lambda item: (item[0], item[1], item[2]),
    )

    latest_by_user: dict[str, tuple[str, str]] = {}
    for _, _, _, review in ordered:
        state = str(review.get('state') or '').upper()
        if state not in _DECISION_STATES:
            continue
        user = review.get('user')
        if not isinstance(user, dict):
            continue
        if str(user.get('type') or '').lower() == 'bot':
            continue
        login = str(user.get('login') or '').strip().lower()
        if not login or login.endswith('[bot]'):
            continue
        commit_id = str(review.get('commit_id') or '').strip()
        latest_by_user[login] = (state, commit_id)

    return {
        login
        for login, (state, commit_id) in latest_by_user.items()
        if state == 'APPROVED' and commit_id == target_sha and login != 'root'
    }


def render_approval_comment(
    pr_author: str,
    head_sha: str,
    owner_plugins: dict[str, list[str]],
    approved_owners: set[str],
) -> str:
    """Render a deterministic PR comment for cross-author approval notifications."""
    short_sha = (head_sha or '').strip()[:12] or 'unknown'
    approved = {owner.lower() for owner in approved_owners}
    pending = {owner: plugins for owner, plugins in sorted(owner_plugins.items()) if owner not in approved}
    confirmed = {owner: plugins for owner, plugins in sorted(owner_plugins.items()) if owner in approved}

    lines = [APPROVAL_COMMENT_MARKER]
    if pending:
        lines.append('### 等待插件原作者确认')
        lines.append('')
        lines.append(
            f'本 PR 由 `@{pr_author}` 提交，涉及他人名下的已有插件更新。'
            f'请以下插件作者审查当前提交（`{short_sha}`），确认无误后在 **Files changed → Review changes** 中选择 **Approve**：'
        )
        lines.append('')
        for owner, plugins in pending.items():
            pkg_list = '、'.join(f'`{plugin}@{owner}`' for plugin in plugins)
            lines.append(f'- @{owner}：{pkg_list}')
        if confirmed:
            lines.append('')
            lines.append('已确认当前提交的作者：')
            for owner, plugins in confirmed.items():
                pkg_list = '、'.join(f'`{plugin}@{owner}`' for plugin in plugins)
                lines.append(f'- `@{owner}`（已确认）：{pkg_list}')
        lines.append('')
        lines.append(
            '> 说明：确认仅对当前最新提交生效；若后续推送新提交，需由作者重新 Approve。'
            '所有相关作者确认后，将自动重新运行主校验流程，最终由市场维护者合并发布。'
        )
    else:
        lines.append('### 插件原作者已确认当前提交')
        lines.append('')
        lines.append(f'本 PR 当前提交（`{short_sha}`）已获得所有相关插件作者的 Approve 确认：')
        lines.append('')
        for owner, plugins in confirmed.items():
            pkg_list = '、'.join(f'`{plugin}@{owner}`' for plugin in plugins)
            lines.append(f'- `@{owner}`：{pkg_list}')
        lines.append('')
        lines.append('已自动回归主校验流程，等待校验通过与市场维护者审核合并。若后续推送新提交，需重新确认。')

    return '\n'.join(lines) + '\n'


def build_notification_plan(
    paths: list[str],
    reviews: list[dict],
    actor: str,
    head_sha: str,
    *,
    admin: bool = False,
) -> dict:
    owner_plugins = foreign_owner_plugins(collect_plugin_targets(paths), actor, admin=admin)
    if not owner_plugins:
        return {
            'has_foreign': False,
            'foreign_owners': [],
            'pending_owners': [],
            'approved_owners': [],
            'all_approved': True,
            'label': APPROVAL_LABEL,
            'marker': APPROVAL_COMMENT_MARKER,
            'comment': '',
        }
    approved = resolve_approved_owners(reviews, head_sha) & set(owner_plugins)
    pending = sorted(set(owner_plugins) - approved)
    comment = render_approval_comment(actor, head_sha, owner_plugins, approved)
    return {
        'has_foreign': True,
        'foreign_owners': sorted(owner_plugins),
        'pending_owners': pending,
        'approved_owners': sorted(approved),
        'all_approved': not pending,
        'label': APPROVAL_LABEL,
        'marker': APPROVAL_COMMENT_MARKER,
        'comment': comment,
    }


def _main() -> None:
    parser = argparse.ArgumentParser(description='Evaluate cross-author plugin PR approvals.')
    sub = parser.add_subparsers(dest='command', required=True)

    plan_cmd = sub.add_parser('plan', help='Compute notification comment and label state for a PR')
    plan_cmd.add_argument('--files-file', type=Path, required=True)
    plan_cmd.add_argument('--reviews-file', type=Path, required=True)
    plan_cmd.add_argument('--actor', required=True)
    plan_cmd.add_argument('--head-sha', required=True)
    plan_cmd.add_argument('--admin', action='store_true')
    plan_cmd.add_argument('--output', type=Path)

    args = parser.parse_args()
    if args.command == 'plan':
        files_payload = load_json_items(args.files_file)
        paths = [str(item.get('filename') or '') for item in files_payload if isinstance(item, dict)]
        reviews = load_json_items(args.reviews_file)
        plan = build_notification_plan(paths, reviews, args.actor, args.head_sha, admin=args.admin)
        encoded = json.dumps(plan, ensure_ascii=False, indent=2) + '\n'
        if args.output:
            args.output.write_text(encoded, encoding='utf-8')
        else:
            print(encoded, end='')


if __name__ == '__main__':
    _main()
