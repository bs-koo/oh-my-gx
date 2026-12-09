#!/usr/bin/env python3
"""Pin the Git tree that will be tested, committed, or pushed."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def load_helper(filename):
    spec = importlib.util.spec_from_file_location(filename[:-3], Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GIT = load_helper('codex-fingerprint.py')
WORK = load_helper('gx-work.py')
TARGETS = ('worktree', 'index', 'head')
SESSION_PREFIX = 'gx-verification-'
GX_PIPELINES = {'gx-tdd', 'gx-dev', 'gx-ralph'}
LEGACY_PHASES = {'setup', 'requirements', 'design', 'implement', 'review', 'complete'}


def git(root, *args):
    return GIT.git(root, os.environ.copy(), *args)


def identity(root, target, entries=None):
    try:
        commit = git(root, 'rev-parse', '--verify', 'HEAD')
    except subprocess.CalledProcessError:
        if target == 'head':
            raise
        branch = git(root, 'symbolic-ref', '--short', 'HEAD')
        commit = ''
    else:
        branch = git(root, 'rev-parse', '--abbrev-ref', 'HEAD')
    tree = GIT.tree_digest(root, target, commit=commit, entries=entries)
    short_commit = commit[:12] or '0000000'
    return {'target': target, 'commit': commit, 'branch': branch, 'tree': tree,
            'fingerprint': f'{short_commit}:{tree[:12]}'}


def state_gate(root, snapshot):
    if snapshot['branch'] == 'HEAD':
        return 'detached'
    if snapshot['target'] == 'head':
        directory = Path(git(root, 'rev-parse', '--git-path', 'gx-index-snapshots'))
        for marker in (root / directory).glob('commit-*/unverified-commit'):
            commit = marker.read_text(encoding='ascii').strip()
            if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', commit):
                raise ValueError('커밋 불일치 기록을 확인할 수 없습니다')
            try:
                # 교체한 뒤 GC까지 끝난 커밋은 더 이상 현재 이력에 포함될 수 없다.
                git(root, 'rev-parse', '--verify', '--quiet', commit + '^{commit}')
                git(root, 'merge-base', '--is-ancestor', commit, snapshot['commit'])
            except subprocess.CalledProcessError as exc:
                if exc.returncode != 1:
                    raise
            else:
                return 'commit-mismatch'
    state = root / '.dev' / snapshot['branch'].replace('/', '-') / 'state.md'
    if (state.parent / 'ralph.lock').exists():
        return 'retired'
    if not state.is_file():
        return 'untracked'
    if not state.resolve().is_relative_to(root):
        raise ValueError('작업 기록이 프로젝트 바깥을 가리킵니다')
    fields = {}
    parsed = WORK.state_fields(state, fields)
    pipelines = fields.get('pipeline', [])
    statuses = fields.get('status', [])
    legacy_phase = not pipelines and bool(LEGACY_PHASES.intersection(fields.get('phase', [])))
    if not GX_PIPELINES.intersection(pipelines) and not legacy_phase:
        return 'untracked'
    owners = fields.get('branch', [])
    if len(pipelines) > 1 or len(statuses) > 1 or len(owners) > 1:
        return 'migration-required'
    if not WORK.owns_state(snapshot['branch'], owners[0] if owners else None,
                           lambda: git(root, 'for-each-ref', '--format=%(refname:lstrip=2)', 'refs/heads').splitlines()):
        return 'migration-required'
    if not statuses or statuses[0] not in ('in_progress', 'completed', 'cancelled'):
        return 'migration-required'
    active = statuses == ['in_progress']
    if active and ('gx-ralph' in pipelines or re.search(r'\bralph\b', parsed.get('flags', ''), re.I)):
        return 'retired'
    if ('closed' in fields.get('scope-status', []) or
            '범위 종료 확인' in fields.get('current-step', [])):
        return 'closed'
    if pipelines != ['gx-tdd']:
        if active:
            return 'migration-required'
        return 'untracked'
    if statuses == ['cancelled']:
        return 'cancelled'
    recorded_full = fields.get('verify-tree')
    recorded = fields.get('verify-fingerprint', [''])
    matches = len(recorded) == 1 and bool(re.fullmatch(r'[0-9a-f]+:[0-9a-f]{12}', recorded[0]))
    matches = matches and recorded[0].endswith(':' + snapshot['tree'][:12])
    if recorded_full is not None:
        matches = matches and recorded_full == [snapshot['tree']]
    if statuses[0] in ('in_progress', 'completed') and matches and fields.get('verify-status') == ['passed']:
        return 'passed'
    return 'required'


def checkout(source, directory, snapshot, entries):
    git(source, 'clone', '--quiet', '--shared', '--no-checkout', '--', str(source), str(directory))
    if snapshot['commit']:
        git(directory, 'update-ref', '--no-deref', 'HEAD', snapshot['commit'])
    if snapshot['target'] == 'head':
        git(directory, 'read-tree', '--reset', '-u', snapshot['commit'])
    else:
        GIT.load_index(directory, os.environ.copy(), entries)
        git(directory, 'checkout-index', '--all', '--force')


def check_checkout(directory, snapshot):
    checked = identity(directory, 'worktree')
    if checked['tree'] != snapshot['tree'] or checked['commit'] != snapshot['commit']:
        raise ValueError('검증 실행 위치의 코드가 선택한 대상과 다릅니다')


def start(root, target):
    entries = GIT.index_entries(root) if target == 'index' else None
    snapshot = identity(root, target, entries)
    require_current_scope(root, snapshot)
    session = Path(tempfile.mkdtemp(prefix=SESSION_PREFIX)).resolve()
    try:
        directory = root
        if target != 'worktree' and (GIT.tree_digest(root) != snapshot['tree'] or
                                     GIT.tree_digest(root, 'index') != snapshot['tree']):
            directory = session / 'checkout'
            checkout(root, directory, snapshot, entries)
            check_checkout(directory, snapshot)
            if identity(root, target) != snapshot:
                raise ValueError('검증 시작 중 대상이 변경됐습니다')
        saved = {'source': str(root), 'isolated': directory != root, **snapshot}
        (session / 'target.json').write_text(json.dumps(saved), encoding='utf-8')
    except BaseException:
        shutil.rmtree(session)
        raise
    return {**snapshot, 'session': str(session), 'directory': str(directory)}


def require_current_scope(root, snapshot):
    gate = state_gate(root, snapshot)
    if gate in ('migration-required', 'commit-mismatch'):
        raise ValueError(f'{gate}: 작업 기록과 커밋 범위를 확인한 뒤 검증하세요')


def load_session(root, location):
    session = location.resolve(strict=True)
    temp_root = Path(tempfile.gettempdir()).resolve()
    if session.parent != temp_root or not session.name.startswith(SESSION_PREFIX):
        raise ValueError('관리되는 검증 세션 디렉터리가 아닙니다')
    metadata = session / 'target.json'
    if metadata.is_symlink():
        raise ValueError('검증 세션 기록이 링크입니다')
    saved = json.loads(metadata.read_text(encoding='utf-8'))
    if saved.pop('source') != str(root):
        raise ValueError('다른 저장소의 검증 세션입니다')
    directory = session / 'checkout' if saved.pop('isolated') else root
    if directory != root and directory.resolve() != directory:
        raise ValueError('검증 실행 위치가 링크입니다')
    return session, directory, saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cwd', required=True, type=Path)
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('start', 'check'):
        commands.add_parser(action).add_argument('--target', choices=TARGETS, required=True)
    for action in ('finish', 'close'):
        commands.add_parser(action).add_argument('--session', required=True, type=Path)
    args = parser.parse_args()
    try:
        root = args.cwd.resolve(strict=True)
        if Path(git(root, 'rev-parse', '--show-toplevel')).resolve() != root:
            raise ValueError('--cwd에 프로젝트 루트를 지정하세요')
        if any(os.environ.get(key) for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE')):
            raise ValueError('별도 Git 경로 환경변수가 설정된 상태에서는 검증하지 않습니다')
        if args.action == 'check':
            result = identity(root, args.target)
            result['gate'] = state_gate(root, result)
        elif args.action == 'start':
            result = start(root, args.target)
        else:
            session, directory, result = load_session(root, args.session)
            if args.action == 'finish':
                if identity(root, result['target']) != result:
                    raise ValueError('검증이 끝나기 전에 대상이 변경됐습니다. 다시 검증하세요')
                require_current_scope(root, result)
                if result['target'] != 'worktree':
                    check_checkout(directory, result)
            else:
                shutil.rmtree(session)
                result = {'closed': True}
        sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + '\n').encode('utf-8'))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        details = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else None
        if isinstance(details, bytes):
            details = details.decode('utf-8', errors='replace')
        sys.stderr.buffer.write(((details or str(exc)).strip() + '\n').encode('utf-8'))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
