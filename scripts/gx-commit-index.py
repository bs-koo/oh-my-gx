#!/usr/bin/env python3
"""커밋 스킬의 인덱스 보존·제외·복구. stdin JSON만 받는다. 커밋은 commit 액션만 git commit -F로 실행한다."""
from contextlib import contextmanager
import fnmatch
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


# 런타임·시각화 산출물, 머신 로컬 stash 기록, 작업 브랜치 생성 전 보호 브랜치 결정 기록은 커밋하지 않는다.
# 질문 대기·모델 기록·로그·증거(dev-sharing.gitignore 런타임 항목)와 이전 버전이 남긴 위험 수용 토큰은 .gitignore 상태와 무관하게 뺀다.
# porcelain.now(리뷰 판정마다 새로 만드는 비교본)·reports의 태스크 diff 사본은 리뷰 직전에 다시 수집해 재개에 쓰지 않는다.
# .dev/worktrees 아래 Git 워크트리는 add -A가 gitlink로 담으므로 통째로 뺀다.
RUNTIME = ['.dev/*/ralph.lock', '.dev/*/iter-*.log', '.dev/*/auto-stash.txt', '.dev/architecture', '.dev/worktrees', '.dev/*/visual/*', '.dev/main/decisions.md', '.dev/master/decisions.md', '.dev/develop/decisions.md', '.dev/trunk/decisions.md', '.dev/*/pending-question.json', '.dev/*/answered-question.json', '.dev/*/.question-lock', '.dev/*/model-dispatches.jsonl', '.dev/*/discarded-question-*.json', '.dev/*/logs/*', '.dev/*/evidence/*', '.dev/*/verify-risk-accepted', '.dev/*/rgr-*-porcelain.now.txt', '.dev/*/reports/*-diff*.txt']
# GitHub은 50MiB 초과 파일에 경고하고 100MiB 초과 push를 거부한다. 이보다 큰 .dev 파일(실행 로그 등)은 커밋에서 빼고 알린다.
LARGE_DEV_FILE = 50 * 1024 * 1024
# commit 액션이 커밋하지 않는 브랜치(훅 G1과 같다). 저장소 commit 훅(포매터·린트)은 오래 걸릴 수 있다.
PROTECTED = ('main', 'master', 'develop')
COMMIT_TIMEOUT = 600


def git(root, *args, check=True, index=None, input_data=None, timeout=30):
    env = os.environ.copy()
    env['GIT_OPTIONAL_LOCKS'] = '0'
    # 사용자 환경의 pathspec 해석 변수가 RUNTIME glob과 :(literal) 의미를 바꾸지 않게 한다.
    for name in ('GIT_LITERAL_PATHSPECS', 'GIT_GLOB_PATHSPECS', 'GIT_NOGLOB_PATHSPECS', 'GIT_ICASE_PATHSPECS'):
        env.pop(name, None)
    options = ['-c', f'safe.directory={root.as_posix()}']
    if index is not None:
        env['GIT_INDEX_FILE'] = str(index)
        options += ['-c', 'core.splitIndex=false']
    proc = subprocess.run(['git', *options, *args], input=input_data,
                          cwd=root, capture_output=True, timeout=timeout, env=env)
    if check and proc.returncode:
        raise ValueError(proc.stderr.decode('utf-8', errors='replace').strip())
    return proc


def text(root, *args):
    return git(root, *args).stdout.decode('utf-8').strip()


def identity(root):
    head = git(root, 'rev-parse', '--verify', 'HEAD', check=False)
    branch = git(root, 'symbolic-ref', '-q', 'HEAD', check=False)
    return [head.stdout.decode('ascii').strip(), branch.stdout.decode('utf-8').strip()]


def index_bytes(index):
    if index.is_symlink():
        raise ValueError('index symlink은 지원하지 않습니다')
    return index.read_bytes() if index.exists() else None


def digest(value):
    return hashlib.sha256(value).hexdigest() if value is not None else None


def keep_time(path, mtime_ns):
    """index 사본에 원본 index 파일 시각을 둔다. 새 시각이면 Git이 그 초에 같은 크기로 고친 파일을 내용 비교 없이 깨끗하다고 본다(racy-git)."""
    os.utime(path, ns=(mtime_ns, mtime_ns))


def semantic_index(root, index):
    """stat/감시 캐시를 제외하고 blob·mode·stage·영구 플래그를 비교한다."""
    if index_bytes(index) is None:
        return None
    data = git(root, 'ls-files', '--stage', '--debug', '-z', index=index).stdout
    signature = hashlib.sha256()
    cursor = 0
    while cursor < len(data):
        end = data.index(b'\x00', cursor)
        debug = re.match(rb'  ctime: [^\n]*\n  mtime: [^\n]*\n  dev: [^\n]*\n'
                         rb'  uid: [^\n]*\n  size: [^\n]*\tflags: ([0-9a-fA-F]+)\n', data[end + 1:])
        if debug is None:
            raise ValueError('index debug 형식을 확인할 수 없습니다')
        # assume-unchanged, intent-to-add, skip-worktree는 stat 갱신과 구분한다.
        flags = int(debug.group(1), 16) & (0x8000 | 0x20000000 | 0x40000000)
        signature.update(data[cursor:end] + b'\x00' + flags.to_bytes(4, 'big'))
        cursor = end + 1 + debug.end()
    return signature.hexdigest()


def same_index(root, index, meta):
    return (digest(index_bytes(index)) == meta['expectedHash'] or
            semantic_index(root, index) == meta['expectedEntries'])


@contextmanager
def exclusive(path):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        yield fd
    finally:
        os.close(fd)
        path.unlink()


def save(snapshot, meta):
    temporary = snapshot / 'metadata.tmp'
    temporary.write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, snapshot / 'metadata.json')


def paths(value):
    if not isinstance(value, list) or any(not isinstance(p, str) or not p or '\x00' in p
                                          or Path(p).is_absolute() or '..' in Path(p).parts
                                          for p in value):
        raise ValueError('paths/excludes는 저장소 상대경로 배열이어야 합니다')
    return value


def candidates(root, head):
    staged = set(git(root, 'diff', '--cached', '--name-only', '--no-renames', '-z').stdout.decode('utf-8').split('\x00'))
    changed = (git(root, 'diff', '--name-only', '--no-renames', '-z', head).stdout.decode('utf-8').split('\x00')
               if head else list(staged) + git(root, 'diff', '--name-only', '-z').stdout.decode('utf-8').split('\x00'))
    untracked = git(root, 'ls-files', '--others', '--exclude-standard', '-z').stdout.decode('utf-8').split('\x00')
    return staged, changed, untracked


def dev_exclusions(root, candidate_paths, mode):
    """devArtifacts: local이면 .dev/plan.md 밖 .dev 경로, 모드와 무관하게 LARGE_DEV_FILE 초과 .dev 파일을 뺀다."""
    if mode not in (None, '', 'commit', 'local'):
        raise ValueError('devArtifacts는 commit 또는 local이어야 합니다')
    dev = sorted(p for p in set(candidate_paths) if p.startswith('.dev/'))
    local = [p for p in dev if mode == 'local' and p != '.dev/plan.md']
    large = [p for p in dev if (root / p).is_file() and (root / p).stat().st_size > LARGE_DEV_FILE]
    return local, large


def sensitive_patterns(root):
    config_path = root / '.claude/config.json'
    config = json.loads(config_path.read_text(encoding='utf-8-sig')) if config_path.is_file() else {}
    sensitive = config.get('sensitiveFilePatterns', [])
    if not isinstance(sensitive, list) or any(not isinstance(p, str) for p in sensitive):
        raise ValueError('sensitiveFilePatterns는 문자열 배열이어야 합니다')
    defaults_path = Path(__file__).resolve().parents[1] / '.claude/skills/gx-setup/references/config.template.json'
    defaults = json.loads(defaults_path.read_text(encoding='utf-8'))['sensitiveFilePatterns']
    return list(dict.fromkeys([*defaults, *sensitive]))


def is_sensitive(path, patterns):
    return any(fnmatch.fnmatchcase(path, pattern) or ('/' not in pattern and fnmatch.fnmatchcase(Path(path).name, pattern))
               for pattern in patterns)


def restore_uncommitted_staging(root, index, lock, snapshot, meta, current):
    """Restore the original staged versions of files omitted from the successful commit."""
    original = snapshot / 'original.index'
    if not original.is_file():
        return []
    before = meta['head'][0]
    staged = git(root, 'diff', '--cached', '--name-only', '--no-renames', '-z',
                 *([before] if before else []), index=original).stdout.split(b'\0')
    if not any(staged):
        return []
    if before:
        changes = git(root, 'diff', '--name-only', '--no-renames', '-z', before, current[0]).stdout
    else:
        changes = git(root, 'ls-tree', '-r', '--name-only', '-z', current[0]).stdout
    omitted = sorted(set(staged) - set(changes.split(b'\0')) - {b''})
    if not omitted:
        return []
    paths_to_restore = [path.decode('utf-8') for path in omitted]
    records = git(root, 'ls-files', '--stage', '-z', '--',
                  *(':(literal)' + path for path in paths_to_restore), index=original).stdout
    remove = b''.join(b'0 ' + b'0' * len(current[0]) + b'\t' + path + b'\0' for path in omitted)
    with exclusive(lock):
        if identity(root) != current or not same_index(root, index, meta):
            raise ValueError('커밋 뒤 HEAD/index가 외부에서 변경됐습니다. 기존 스테이징 사본을 보존합니다')
        with tempfile.TemporaryDirectory(prefix='reinstate-', dir=snapshot) as directory:
            replacement = Path(directory) / 'index'
            shutil.copyfile(index, replacement)
            keep_time(replacement, index.stat().st_mtime_ns)
            git(root, 'update-index', '-z', '--index-info', index=replacement, input_data=remove + records)
            if identity(root) != current:
                raise ValueError('스테이징 복구 중 HEAD가 외부에서 변경됐습니다. 기존 스테이징 사본을 보존합니다')
            os.replace(replacement, index)
    return paths_to_restore


def prepare(root, payload):
    """snapshot → stage → assert-excluded를 한 번에 한다. 민감 파일 후보는 allowSensitive에 없으면 뺀다.

    실패하면 index를 원래대로 두고 snapshot을 남기지 않는다. 되돌리기까지 실패하면 snapshot을 남기고 위치를 알린다. 커밋은 commit 액션이나 호출자의 git commit이 한다.
    """
    base = {'cwd': payload['cwd']}
    head = identity(root)[0]
    staged, changed, untracked = candidates(root, head)
    allowed = set(paths(payload.get('allowSensitive', [])))
    patterns = sensitive_patterns(root)
    sensitive = sorted(p for p in (set(changed + untracked) | staged) - {''}
                       if is_sensitive(p, patterns) and p not in allowed)
    excludes = paths(payload.get('excludes', []))
    excludes = excludes + [p for p in sensitive if p not in excludes]
    snapshot = run({**base, 'action': 'snapshot'})['snapshot']
    try:
        result = run({**base, 'action': 'stage', 'snapshot': snapshot, 'paths': payload.get('paths'),
                      'excludes': excludes, 'untrack': payload.get('untrack', []),
                      'devArtifacts': payload.get('devArtifacts')})
        run({**base, 'action': 'assert-excluded', 'snapshot': snapshot})
    except Exception:
        try:
            run({**base, 'action': 'restore', 'snapshot': snapshot})
        except Exception as failed:
            raise ValueError(f'스테이징을 되돌리지 못했습니다({failed}). 원래 index는 {snapshot}에 보존했습니다') from failed
        shutil.rmtree(snapshot, ignore_errors=True)
        raise
    return {**result, 'snapshot': snapshot, 'sensitiveExcluded': sensitive, 'files': staged_files(root, head)}


def staged_files(root, head):
    names = git(root, 'diff', '--cached', '--name-status', '--no-renames', '-z',
                *([head] if head else [])).stdout.decode('utf-8').split('\x00')
    return [{'status': names[i], 'path': names[i + 1]} for i in range(0, len(names) - 1, 2)]


def verify_target():
    spec = importlib.util.spec_from_file_location('gx_verify_target', Path(__file__).with_name('gx-verify-target.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def commit(root, payload):
    """prepare 스냅샷을 그대로 커밋한다: 보호 브랜치·제외·검증 게이트 확인 → git commit -F → finish.

    git commit은 저장소 루트에서 실행해 저장소 commit 훅이 평소대로 돈다. 커밋하지 않으면 스테이징은 prepare 상태로 둔다.
    이 하위 프로세스 커밋은 PreToolUse 훅이 보지 못하므로 위험 수용도 여기서 판정한다(Claude Code만).
    """
    value = payload.get('messageFile')
    message = Path(value) if isinstance(value, str) and value else None
    if message is None or not message.is_absolute() or not message.is_file():
        raise ValueError('messageFile은 존재하는 메시지 파일의 절대경로여야 합니다(Windows는 C:/…처럼 드라이브 문자가 있는 경로). '
                         '커밋하지 않았습니다')
    kept = '커밋하지 않았고 스테이징은 준비 상태로 두었습니다. restore로 되돌린 뒤'
    head, branch = identity(root)
    if not branch:
        raise ValueError(f'detached HEAD에서는 커밋하지 않습니다. {kept} 브랜치를 만들어 다시 준비하세요')
    if branch.removeprefix('refs/heads/') in PROTECTED:
        raise ValueError(f'{branch.removeprefix("refs/heads/")} 브랜치에는 커밋하지 않습니다. '
                         f'{kept} 작업 브랜치를 만들어 다시 준비하세요')
    base = {'cwd': payload['cwd'], 'snapshot': payload['snapshot']}
    # snapshot·HEAD·브랜치·index가 prepare 때와 같은지와 제외 경로를 함께 확인한다.
    run({**base, 'action': 'assert-excluded'})
    target = verify_target()
    try:
        checked = target.identity(root, 'index')
        gate = target.state_gate(root, checked)
    except subprocess.CalledProcessError as exc:
        raise ValueError('검증 상태를 확인하지 못했습니다: ' + (exc.stderr or str(exc)).strip()) from exc
    if gate not in ('passed', 'untracked', 'cancelled', 'required'):
        raise ValueError(f'{gate}: 작업 기록과 커밋 범위를 확인하세요. {kept} 다시 준비하세요')
    unverified = gate == 'required'
    # 병합 마무리 커밋의 검증 완화는 하네스마다 달라 훅이 판정한다. 미해결 충돌은 prepare가 이미 거부한다.
    if unverified and git(root, 'rev-parse', '-q', '--verify', 'MERGE_HEAD', check=False).returncode == 0:
        return {'committed': False, 'gate': gate, 'merging': True, 'snapshot': payload['snapshot'],
                'notice': '병합 마무리 커밋은 git commit -F로 직접 하세요(훅이 판정합니다)'}
    accepted = payload.get('acceptRisk') is True
    # Claude Code는 Bash 환경에 CLAUDECODE=1을 둔다. Codex 등에서는 위험 수용으로 검증을 건너뛰지 않는다.
    if unverified and (not accepted or os.environ.get('CLAUDECODE') != '1'):
        result = {'committed': False, 'gate': gate, 'snapshot': payload['snapshot'],
                  **target.required_reason(root, checked)}
        if accepted:
            result['notice'] = '위험 수용 커밋은 Claude Code에서만 합니다'
        return result
    files = staged_files(root, head)
    try:
        error = git(root, 'commit', '-F', str(message), check=False, input_data=b'',
                    timeout=COMMIT_TIMEOUT).stderr.decode('utf-8', errors='replace').strip()
    except subprocess.TimeoutExpired:
        error = f'git commit이 {COMMIT_TIMEOUT}초 안에 끝나지 않았습니다'
    current = identity(root)
    if current == [head, branch]:
        return {'committed': False, 'gate': gate, 'snapshot': payload['snapshot'], 'error': error}
    try:
        finished = run({**base, 'action': 'finish'})
        subject = text(root, 'log', '-1', '--format=%s', current[0])
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        # 커밋은 이미 생겼다. 어떤 실패든 SHA를 붙여 호출자가 restore로 되돌리려 하지 않게 한다.
        raise ValueError(f'커밋 {current[0]}을 만들었지만 마무리하지 못했습니다(restore하지 마세요): {exc}') from exc
    return {'committed': True, 'commit': current[0], 'subject': subject,
            'files': files, 'gate': gate, 'unverified': unverified,
            'restoredStaging': finished.get('restoredStaging', [])}


def preview(root, payload):
    excluded = paths(payload.get('excludes', []))
    sensitive = sensitive_patterns(root)
    head, branch = identity(root)
    staged, changed, untracked = candidates(root, head)
    local, large = dev_exclusions(root, (set(changed + untracked) | staged) - {''}, payload.get('devArtifacts'))
    rows = []
    for path in sorted((set(changed + untracked) | staged) - {''}):
        reasons = []
        if path in excluded:
            reasons.append('명시 제외')
        if any(path == pattern or path.startswith(pattern.rstrip('/') + '/') or fnmatch.fnmatchcase(path, pattern)
               for pattern in RUNTIME):
            reasons.append('runtime/시각화 산출물·보호 브랜치 결정 기록')
        if path in local:
            reasons.append('devArtifacts: local — .dev 작업 기록은 이 PC에만 둠')
        if path in large:
            reasons.append('50MiB 초과 .dev 파일')
        if is_sensitive(path, sensitive):
            reasons.append('민감 파일 후보 — 실제 커밋 시 기존 확인 절차 적용')
        if path not in changed and path not in untracked:
            reasons.append('작업 트리는 HEAD와 동일 — 전체 스테이징 시 해제 후보')
        rows.append({'path': path, 'included': not reasons, 'alreadyStaged': path in staged, 'reasons': reasons})
    return {'action': 'preview', 'root': str(root), 'branch': branch.removeprefix('refs/heads/'),
            'commitAllowed': False, 'notice': '파일 후보 조회이며 커밋 가능 판정이나 실행 승인이 아닙니다',
            'files': rows}


def run(payload):
    if any(os.environ.get(k) for k in ('GIT_INDEX_FILE', 'GIT_DIR', 'GIT_WORK_TREE')):
        raise ValueError('별도 Git 경로 환경변수가 있으면 index 변경 전에 중단합니다')
    root = Path(payload['cwd']).resolve()
    if not Path(payload['cwd']).is_absolute() or Path(text(root, 'rev-parse', '--show-toplevel')).resolve() != root:
        raise ValueError('cwd는 확인된 Git 루트 절대경로여야 합니다')
    if payload['action'] == 'preview':
        return preview(root, payload)
    if payload['action'] == 'prepare':
        return prepare(root, payload)
    if payload['action'] == 'commit':
        return commit(root, payload)
    if payload['action'] not in ('snapshot', 'stage', 'refresh-state', 'assert-excluded', 'restore', 'finish'):
        raise ValueError(f'알 수 없는 action입니다: {payload["action"]}')
    index = Path(text(root, 'rev-parse', '--git-path', 'index'))
    index = index if index.is_absolute() else root / index
    index = index.parent.resolve() / index.name
    lock = index.with_name(index.name + '.lock')
    base = index.parent / 'gx-index-snapshots'
    action = payload['action']
    if action == 'snapshot':
        # split index의 공유 파일을 GC/동시 Git 작업에서 보존할 수 없으므로 변경 전 차단한다.
        if text(root, 'rev-parse', '--shared-index-path'):
            raise ValueError('split index는 지원하지 않습니다. 기존 index를 보존하고 중단합니다')
        with exclusive(lock):
            original = index_bytes(index)
            base.mkdir(exist_ok=True)
            snapshot = Path(tempfile.mkdtemp(prefix='commit-', dir=base))
            if original is not None:
                (snapshot / 'original.index').write_bytes(original)
            meta = {'root': str(root), 'index': str(index), 'head': identity(root),
                    'originalHash': digest(original), 'expectedHash': digest(original),
                    'originalMtimeNs': index.stat().st_mtime_ns if original is not None else None,
                    'expectedEntries': semantic_index(root, index), 'excludes': []}
            save(snapshot, meta)
        return {'snapshot': str(snapshot), 'index': str(index)}
    snapshot = Path(payload['snapshot']).resolve()
    if snapshot.parent != base or not snapshot.name.startswith('commit-'):
        raise ValueError('현재 worktree의 관리되는 index snapshot 경로가 아닙니다')
    finished = False
    with exclusive(snapshot / 'operation.lock'):
        meta = json.loads((snapshot / 'metadata.json').read_text(encoding='utf-8'))
        if meta['root'] != str(root) or meta['index'] != str(index):
            raise ValueError('snapshot의 저장소/index가 다릅니다')
        if lock.exists():
            raise ValueError('index.lock이 있어 중단합니다. snapshot은 보존합니다')
        if action == 'finish':
            # 성공한 커밋 뒤에만 호출한다. 새로운 HEAD를 과거 snapshot으로 되돌리지 않는다.
            current = identity(root)
            if current[1] != meta['head'][1] or current[0] == meta['head'][0]:
                raise ValueError('같은 브랜치의 성공한 새 HEAD가 확인되지 않았습니다')
            parents = text(root, 'show', '-s', '--format=%P', current[0]).split()
            if (parents[0] if parents else '') != meta['head'][0]:
                raise ValueError('준비한 부모 커밋과 실제 커밋의 부모가 다릅니다. snapshot을 보존합니다')
            actual_tree = text(root, 'rev-parse', current[0] + '^{tree}')
            matches = actual_tree == meta.get('expectedTree')
            if 'expectedTree' not in meta:
                # 업데이트 전 준비한 snapshot에는 blob·mode를 포함하는 예상 index 서명이 있다.
                with tempfile.TemporaryDirectory(dir=snapshot) as directory:
                    committed_index = Path(directory) / 'index'
                    git(root, 'read-tree', actual_tree, index=committed_index)
                    matches = semantic_index(root, committed_index) == meta['expectedEntries']
                    if not matches:
                        # 커밋 트리는 assume-unchanged 등 index 플래그를 담지 않는다.
                        # 현재 index의 독립 사본이 저장된 서명과 일치할 때만 그 트리를 사용한다.
                        retained = index_bytes(index)
                        if retained is not None:
                            committed_index.write_bytes(retained)
                            if same_index(root, committed_index, meta):
                                expected = git(root, 'write-tree', index=committed_index).stdout.decode('ascii').strip()
                                matches = expected == actual_tree
            if not matches:
                (snapshot / 'unverified-commit').write_text(current[0] + '\n', encoding='ascii')
                raise ValueError('준비한 파일 트리와 실제 커밋이 다릅니다. push·PR을 중단하고 snapshot을 보존합니다')
            restored = restore_uncommitted_staging(root, index, lock, snapshot, meta, current)
            for name in ('original.index', 'metadata.json'):
                (snapshot / name).unlink(missing_ok=True)
            result = {'finished': True}
            if restored:
                result['restoredStaging'] = restored
            finished = True
        else:
            if identity(root) != meta['head']:
                raise ValueError('HEAD/브랜치가 변경됐습니다. index와 snapshot을 보존합니다')
            if not same_index(root, index, meta):
                raise ValueError('index가 외부에서 변경됐습니다. snapshot을 보존하고 중단합니다')
            if action in ('stage', 'refresh-state'):
                # 미해결 충돌 경로가 있으면 add -A가 충돌 표식이 든 파일을 해결된 것으로 스테이징한다. index를 바꾸기 전에 거부한다.
                if git(root, 'ls-files', '-u', '-z').stdout:
                    raise ValueError('미해결 병합 충돌 경로가 있습니다(git ls-files -u). 충돌을 해결하고 '
                                     'git add <경로>로 해결 표시한 뒤 다시 커밋하세요. index는 바꾸지 않았습니다')
                selected = payload.get('paths')
                if selected is not None:
                    selected = paths(selected)
                excluded = paths(payload.get('excludes', []))
                staged0, changed0, untracked0 = candidates(root, meta['head'][0])
                refresh = action == 'refresh-state'
                if refresh:
                    state = '.dev/' + meta['head'][1].removeprefix('refs/heads/').replace('/', '-') + '/state.md'
                    if state not in staged0:
                        return {'refreshed': False}
                    selected = [state]
                    excluded = meta['excludes']
                    local, large = [], []
                else:
                    local, large = dev_exclusions(root, (set(changed0 + untracked0) | staged0) - {''},
                                                  payload.get('devArtifacts'))
                # 명시 제외와 같은 경로로 다뤄 assert-excluded가 커밋 직전에 다시 확인한다.
                excluded = excluded + [p for p in local + large if p not in excluded]
                untrack = paths(payload.get('untrack', []))
                specs = [':(literal)' + p for p in excluded] + RUNTIME
                # add/reset/rm은 실제 index와 분리한다. 실패·중단 시 실제 선택은 그대로다.
                with tempfile.TemporaryDirectory(prefix='stage-', dir=snapshot) as directory:
                    temporary = Path(directory)
                    staged_index = temporary / 'index'
                    # 후보의 시작 bytes도 검증과 같은 lock 아래 읽는다. 외부 작성자의
                    # 일시적인 staged 상태를 후보에 섞어 복제하지 않는다.
                    with exclusive(lock):
                        if identity(root) != meta['head'] or not same_index(root, index, meta):
                            raise ValueError('staging 시작 전 HEAD/index가 변경됐습니다')
                        if text(root, 'rev-parse', '--shared-index-path'):
                            raise ValueError('split index는 staging 전에 중단합니다')
                        original = index_bytes(index)
                        if original is not None:
                            staged_index.write_bytes(original)
                            keep_time(staged_index, index.stat().st_mtime_ns)
                    if selected is None:
                        git(root, 'add', '-A', index=staged_index)
                    elif selected:
                        # 이미 `git rm`으로 staged된 삭제는 작업 트리와 index 어디에도 없어 add가 pathspec 오류를 낸다.
                        # HEAD에 있던 경로면 삭제가 이미 담긴 것이므로 add에서만 빼고, 어디에도 없던 경로는 그대로 오류로 둔다.
                        gone = [p for p in selected if not (root / p).exists()
                                and git(root, 'ls-files', '--error-unmatch', '--', ':(literal)' + p, check=False,
                                        index=staged_index).returncode
                                and meta['head'][0]
                                and git(root, 'cat-file', '-e', f"{meta['head'][0]}:{p}", check=False).returncode == 0]
                        present = [p for p in selected if p not in gone]
                        if present:
                            git(root, '--literal-pathspecs', 'add', '-A', '--', *present, index=staged_index)
                    if meta['head'][0]:
                        git(root, 'reset', '-q', meta['head'][0], '--', *specs, index=staged_index)
                    else:
                        git(root, 'rm', '-r', '-f', '--cached', '--ignore-unmatch', '--', *specs,
                            index=staged_index)
                    if untrack:
                        git(root, 'rm', '-r', '-f', '--cached', '--ignore-unmatch', '--',
                            *(':(literal)' + p for p in untrack), index=staged_index)
                    unstaged = []
                    if selected is not None and not refresh:
                        # 일부 범위 커밋이면 범위 밖에 이미 staged된 항목을 HEAD 기준으로 내린다(작업 파일은 보존).
                        scope = [p.rstrip('/') for p in selected]
                        unstaged = sorted(p for p in git(root, 'diff', '--cached', '--name-only', '--no-renames', '-z',
                                                         *([meta['head'][0]] if meta['head'][0] else []),
                                                         index=staged_index).stdout.decode('utf-8').split('\x00')
                                          if p and not any(p == s or p.startswith(s + '/') for s in scope))
                        if unstaged and meta['head'][0]:
                            git(root, 'reset', '-q', meta['head'][0], '--', *(':(literal)' + p for p in unstaged),
                                index=staged_index)
                        elif unstaged:
                            git(root, 'rm', '-r', '-f', '--cached', '--ignore-unmatch', '--',
                                *(':(literal)' + p for p in unstaged), index=staged_index)
                    assert_excluded(root, specs, index=staged_index, base=meta['head'][0])
                    # 검증 지문에서 제외하는 .dev도 실제 커밋에 포함되므로 전체 트리를 보존한다.
                    expected_tree = git(root, 'write-tree', index=staged_index).stdout.decode('ascii').strip()
                    candidate = index_bytes(staged_index)
                    next_meta = {**meta, 'expectedHash': digest(candidate),
                                 'expectedTree': expected_tree,
                                 'expectedEntries': semantic_index(root, staged_index), 'excludes': excluded}
                    # 실제 index.lock은 publish·metadata 확정 동안 유지한다. 중간의 외부
                    # staged 변경은 새 expected로 채택하지 않고 그대로 보존한다.
                    with exclusive(lock):
                        if identity(root) != meta['head'] or not same_index(root, index, meta):
                            raise ValueError('staging 도중 HEAD/index가 외부에서 변경됐습니다. 실제 index를 보존합니다')
                        before_publish = index_bytes(index)
                        rollback = temporary / 'before.index'
                        if before_publish is not None:
                            rollback.write_bytes(before_publish)
                            keep_time(rollback, index.stat().st_mtime_ns)
                        if candidate is None:
                            index.unlink(missing_ok=True)
                        else:
                            os.replace(staged_index, index)
                        try:
                            save(snapshot, next_meta)
                        except OSError:
                            # 다른 Git 작성자는 lock으로 막혀 있다. metadata 확정 실패도
                            # 이 publish 직전의 실제 index로 되돌린 뒤 실패를 보고한다.
                            if before_publish is None:
                                index.unlink(missing_ok=True)
                            else:
                                os.replace(rollback, index)
                            raise
                result = {'staged': True, 'unstaged': unstaged, 'devExcluded': local, 'largeExcluded': large}
                if refresh:
                    result['refreshed'] = True
            elif action == 'assert-excluded':
                assert_excluded(root, [':(literal)' + p for p in meta['excludes']] + RUNTIME,
                                base=meta['head'][0])
                result = {'excluded': True}
            elif action == 'restore':
                original_path = snapshot / 'original.index'
                original = index_bytes(original_path)
                if digest(original) != meta['originalHash']:
                    raise ValueError('원 index snapshot이 손상됐습니다. 복구하지 않습니다')
                # Git의 index.lock을 배타 확보한 뒤 같은 디렉터리에서 원자적으로 교체한다.
                with exclusive(lock):
                    if identity(root) != meta['head'] or not same_index(root, index, meta):
                        raise ValueError('복구 직전 HEAD/index가 변경됐습니다')
                    if original is None:
                        index.unlink(missing_ok=True)
                    else:
                        replacement = snapshot / 'restored.index'
                        with replacement.open('wb') as stream:
                            stream.write(original)
                            stream.flush()
                            os.fsync(stream.fileno())
                        # 이전 버전이 만든 스냅샷에는 시각이 없다. 있으면 스냅샷 시점 시각으로 되돌린다.
                        if meta.get('originalMtimeNs') is not None:
                            keep_time(replacement, meta['originalMtimeNs'])
                        # Windows에서는 열린 파일의 rename이 불가능하므로 닫힌 사본을 교체한다.
                        os.replace(replacement, index)
                meta['expectedHash'] = meta['originalHash']
                meta['expectedEntries'] = semantic_index(root, index)
                save(snapshot, meta)
                result = {'restored': True, 'snapshot': str(snapshot)}
            else:
                raise ValueError('알 수 없는 action')
    if finished:
        # operation.lock 해제 뒤 이 실행의 빈 snapshot 디렉터리만 지운다. 다른 실행의 snapshot은 건드리지 않는다.
        shutil.rmtree(snapshot, ignore_errors=True)
    return result


def assert_excluded(root, specs, index=None, base=None):
    if base == '':
        changed = git(root, 'ls-files', '--stage', '-z', '--', *specs, index=index).stdout
    else:
        revision = [base] if base is not None else []
        changed = git(root, 'diff', '--cached', '--name-only', '-z', *revision, '--', *specs, index=index).stdout
    if changed:
        raise ValueError('명시 제외/runtime 경로가 index에 남았습니다')


def main():
    try:
        result = run(json.loads(sys.stdin.buffer.read().decode('utf-8')))
        sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + '\n').encode('utf-8'))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        sys.stderr.buffer.write((str(exc) + '\n').encode('utf-8'))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
