#!/usr/bin/env python3
"""Pin the Git tree that will be tested, committed, or pushed."""
import argparse
import hashlib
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
NOT_IN_TARGET_LIMIT = 50
CHANGED_LIMIT = 20


def git(root, *args):
    return GIT.git(root, os.environ.copy(), *args)


def worktree_status(root):
    """작업 트리 상태 (XY, 경로) 목록. .dev는 빼고, index 갱신을 쓰지 않는다(GIT_OPTIONAL_LOCKS=0)."""
    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}
    output = subprocess.run(['git', '-c', f'safe.directory={root.as_posix()}', 'status', '--porcelain=v1', '-z',
                             '--untracked-files=all', '--no-renames', '--ignore-submodules=dirty'],
                            cwd=root, env=env, capture_output=True, check=True, timeout=180).stdout
    entries = []
    for item in output.decode('utf-8', errors='replace').split('\0'):
        path = item[3:]
        if path and path != '.dev' and not path.startswith('.dev/'):
            entries.append((item[:2], path))
    return entries


def required_reason(root, snapshot):
    """작업 트리 검증은 통과했는데 대상이 required면, 대상에 없는 작업 트리 경로로 재검증 이유를 알린다."""
    try:
        declared = {}
        WORK.state_fields(root / '.dev' / snapshot['branch'].replace('/', '-') / 'state.md', declared)
        # 통과 기록이 없으면 작업 트리 전체를 읽는 지문 계산을 하지 않는다.
        if declared.get('verify-status') != ['passed'] or state_gate(root, identity(root, 'worktree')) != 'passed':
            return {'worktreeVerified': False}
        # index 대상은 작업 트리가 index와 다른 경로, head 대상은 HEAD와 다른 경로(스테이징 포함)다.
        paths = sorted(path for xy, path in worktree_status(root) if snapshot['target'] == 'head' or xy[1] != ' ')
    except (OSError, ValueError, subprocess.SubprocessError):
        # 설명은 보조 정보다. 계산하지 못해도 gate 판정은 그대로 돌려준다.
        return {}
    if not paths:
        # assume-unchanged·skip-worktree처럼 status에 보이지 않는 차이는 빠진 파일로 설명할 수 없다.
        return {'worktreeVerified': False}
    return {'worktreeVerified': True, 'notInTarget': paths[:NOT_IN_TARGET_LIMIT],
            'notInTargetTruncated': len(paths) > NOT_IN_TARGET_LIMIT}


def file_digest(path):
    """큰 파일도 메모리에 한 번에 올리지 않도록 나눠 읽어 해시한다."""
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def worktree_changes(root):
    """작업 트리에서 index와 다른 경로와 무시되지 않은 새 파일의 내용 해시(.dev 제외)."""
    changes = {}
    for xy, path in worktree_status(root):
        if xy[1] != ' ':
            try:
                changes[path] = file_digest(root / path)
            except OSError:
                changes[path] = None
    return changes


def changed_since(root, before):
    """검증 시작 뒤 새로 생기거나 바뀐 작업 트리 경로를 오류 문구용으로 만든다. 찾지 못하면 빈 문자열이다."""
    try:
        after = worktree_changes(root)
        paths = sorted(p for p in before.keys() | after.keys() if before.get(p, False) != after.get(p, False))
        untracked = {path for xy, path in worktree_status(root) if xy == '??'} if paths else set()
    except (OSError, subprocess.SubprocessError):
        return ''
    shown = paths[:CHANGED_LIMIT]
    created = [p for p in shown if p not in before and p in untracked]
    changed = [p for p in shown if p not in created]
    parts = [f'{label}: {", ".join(names)}' for label, names in (('새 파일', created), ('변경', changed)) if names]
    if len(paths) > len(shown):
        parts.append(f'외 {len(paths) - len(shown)}개')
    return '; '.join(parts)


def changed_error(message, fallback, directory, before):
    """검증 중 새로 생기거나 바뀐 경로를 찾으면 오류 문구에 붙인다. 못 찾으면 기존 문구를 쓴다."""
    detail = changed_since(directory, before) if before is not None else ''
    if detail:
        return ValueError(f'{message}({detail}). 테스트가 만든 산출물이면 .gitignore에 넣거나 지운 뒤 다시 검증하세요')
    return ValueError(message + fallback)


def current_branch(root, born):
    """현재 브랜치 이름. detached HEAD면 'HEAD'.

    짧은 이름(symbolic-ref --short·rev-parse --abbrev-ref)은 같은 이름의 태그가 있으면 heads/<브랜치>가 되어
    작업 기록(.dev/<브랜치>)과 보호 브랜치를 알아보지 못한다 — 전체 이름에서 refs/heads/를 뗀다. 첫 커밋 전이면 symbolic-ref로 읽는다.
    """
    ref = git(root, 'rev-parse', '--symbolic-full-name', 'HEAD') if born else git(root, 'symbolic-ref', '-q', 'HEAD')
    return ref[len('refs/heads/'):] if ref.startswith('refs/heads/') else 'HEAD'


def identity(root, target, entries=None):
    try:
        commit = git(root, 'rev-parse', '--verify', 'HEAD')
    except subprocess.CalledProcessError:
        if target == 'head':
            raise
        commit = ''
    branch = current_branch(root, bool(commit))
    tree = GIT.tree_digest(root, target, commit=commit, entries=entries)
    short_commit = commit[:12] or '0000000'
    return {'target': target, 'commit': commit, 'branch': branch, 'tree': tree,
            'fingerprint': f'{short_commit}:{tree[:12]}'}


def unverified_commits(root, head):
    """준비한 트리와 달랐던 커밋(스냅샷의 unverified-commit 표식) 중 지금 이력에 든 것과 그 표식 파일."""
    directory = Path(git(root, 'rev-parse', '--git-path', 'gx-index-snapshots'))
    found = []
    for marker in sorted((root / directory).glob('commit-*/unverified-commit')):
        commit = marker.read_text(encoding='ascii').strip()
        if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', commit):
            raise ValueError('커밋 불일치 기록을 확인할 수 없습니다')
        try:
            # 교체한 뒤 GC까지 끝난 커밋은 더 이상 현재 이력에 포함될 수 없다.
            git(root, 'rev-parse', '--verify', '--quiet', commit + '^{commit}')
            git(root, 'merge-base', '--is-ancestor', commit, head)
        except subprocess.CalledProcessError as exc:
            if exc.returncode != 1:
                raise
        else:
            found.append({'commit': commit, 'marker': str(marker)})
    return found


def state_gate(root, snapshot):
    if snapshot['branch'] == 'HEAD':
        return 'detached'
    if snapshot['target'] == 'head' and unverified_commits(root, snapshot['commit']):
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
        # finish가 대상·실행 위치 변경으로 실패할 때 검증 중 생기거나 바뀐 경로를 알리는 기준이다. 새 임시 체크아웃은 변경이 없다.
        saved['changes'] = worktree_changes(root) if directory == root else {}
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
        command = commands.add_parser(action)
        command.add_argument('--target', choices=TARGETS, required=True)
        if action == 'check':
            # 다시 검증해야 하는 이유는 사람에게 보여 줄 때만 계산한다. 훅은 gate·tree·fingerprint만 읽는다.
            command.add_argument('--explain', action='store_true')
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
            if args.explain and result['gate'] == 'required' and args.target != 'worktree':
                result.update(required_reason(root, result))
            elif result['gate'] == 'commit-mismatch':
                # 사용자가 커밋을 확인하고 유지하기로 하면 지울 표식이다.
                result['unverifiedCommits'] = unverified_commits(root, result['commit'])
        elif args.action == 'start':
            result = start(root, args.target)
        else:
            session, directory, result = load_session(root, args.session)
            before = result.pop('changes', None)
            if args.action == 'finish':
                if identity(root, result['target']) != result:
                    # index·head 대상이 바뀐 것은 스테이징·커밋 때문이라 작업 트리 경로를 붙이지 않는다.
                    raise changed_error('검증이 끝나기 전에 대상이 변경됐습니다', '. 다시 검증하세요', root,
                                        before if result['target'] == 'worktree' else None)
                require_current_scope(root, result)
                if result['target'] != 'worktree':
                    try:
                        check_checkout(directory, result)
                    except ValueError as exc:
                        raise changed_error(str(exc), '', directory, before) from exc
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
