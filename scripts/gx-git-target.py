#!/usr/bin/env python3
"""훅이 넘긴 Bash 명령에서 실제로 실행되는 git commit·git push·svn commit을 찾는다. 명령은 실행하지 않는다.

stdout에 한 줄에 하나씩 쓴다.
  commit <종류> <브랜치> <경로>  그 저장소에서 실행되는 git commit
  probe <종류> <브랜치> <경로>   커밋이 될 수 있는 흔적(python -c 문자열, 변수로 쓴 하위 명령 등)이 있어 그 위치를 대신
                                 검사한다. Git 저장소가 아니면 훅이 건너뛴다.
  force-push <근거>              실행되는 git push의 강제 옵션·+refspec·강제 설정(-c remote.<이름>.mirror 등)
  svn-commit                     실행되는 svn commit/ci
종류  index    인덱스만 담는다.
      worktree -a·--all·경로 지정·--include·--only·--patch·--pathspec-from-file, 또는 같은 명령 앞의 전체 add(git add -A)로
               작업 트리 내용을 담는다.
      both     같은 명령 앞의 일부 add로 인덱스와 작업 트리 내용이 섞인다 — 둘 다 검증 기록과 같아야 한다.
      unknown  같은 명령 앞의 다른 git 명령(rm·reset·checkout·stash 등)이 커밋할 트리를 바꿀 수 있다.
브랜치 -       커밋 전에 브랜치를 바꾸지 않는다.
       :이름   같은 명령 앞에서 &&로만 이어진 전환 — 전환이 성공해야 커밋이 실행된다.
       ?이름   전환된 브랜치 또는 현재 브랜치(전환과 커밋 사이에 ;·||·줄바꿈 등이 있다).
       ?       바뀐 브랜치를 확정할 수 없다.
echo·grep·gh 같은 데이터 명령의 인자와 heredoc 본문은 출력·검색될 뿐 실행되지 않으므로 보지 않는다. 그 출력이 셸·eval·실행
위치로 들어가면(echo … | bash, eval "$(echo …)", $(echo git) commit) 명령으로 다시 판정한다.
종료 코드 0 판정함, 1 판정할 수 없음(첫 줄이 원인 — 훅이 deny 사유로 쓴다), 3 Python 3.10 미만(훅이 다른 인터프리터를 찾는다).
"""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


UNCLOSED = '따옴표·괄호·명령 치환이 닫히지 않아 명령을 해석할 수 없습니다'
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh', 'ash'}
PROTECTED = {'main', 'master', 'develop'}
# 실행 파일 앞에 붙어도 실행 위치를 바꾸지 않는 접두어
PREFIXES = {'{', '!', 'command', 'builtin', 'exec', 'time', 'nohup', 'if', 'then', 'elif', 'else', 'while', 'until', 'do'}
# 뒤 명령을 실행하는 래퍼: (값을 다음 단어로 받는 옵션, 실행 위치를 바꾸는 옵션, 실행 파일 앞의 위치 인자 수)
WRAPPERS = {
    'env': ({'-u', '--unset', '-C', '--chdir', '-S', '--split-string'}, {'-C', '--chdir'}, 0),
    'sudo': ({'-u', '--user', '-g', '--group', '-C', '--close-from', '-D', '--chdir', '-h', '--host', '-p', '--prompt',
              '-r', '--role', '-t', '--type', '-U', '--other-user', '-T', '--command-timeout'}, {'-D', '--chdir'}, 0),
    'doas': ({'-u', '-C'}, set(), 0),
    'timeout': ({'-s', '--signal', '-k', '--kill-after'}, set(), 1),
    'nice': ({'-n', '--adjustment'}, set(), 0),
    'ionice': ({'-c', '--class', '-n', '--classdata', '-p', '--pid'}, set(), 0),
    'stdbuf': ({'-i', '-o', '-e', '--input', '--output', '--error'}, set(), 0),
    'nohup': (set(), set(), 0),
    'winpty': (set(), set(), 0),
    'xargs': ({'-a', '--arg-file', '-d', '--delimiter', '-E', '-I', '-L', '-n', '--max-args', '-P', '--max-procs', '-s',
               '--max-chars', '--process-slot-var'}, set(), 0),
}
# rtk <하위 명령> <명령>: 이 하위 명령들은 뒤 명령을 그대로 실행한다. 나머지(rtk git·rtk grep 등)는 그 이름의 명령이다.
RTK_WRAPPERS = {'proxy', 'err', 'summary', 'test'}
# 인자·heredoc을 출력하거나 검색할 뿐 실행하지 않는 명령 — 그 안의 "git commit"·강제 푸시 글자는 데이터다.
DATA_COMMANDS = {'echo', 'printf', 'grep', 'egrep', 'fgrep', 'rg', 'ag', 'ack', 'gh', 'cat', 'head', 'tail', 'less',
                 'more', 'wc', 'sort', 'uniq', 'cut', 'tr', 'tee', 'jq', 'yq', 'sed', 'awk', 'test', '['}
# 명령 치환의 출력을 글자 그대로 예측할 수 있는 데이터 명령
OUTPUT_COMMANDS = {'echo', 'printf', 'cat'}
SAFE_GIT_FLAGS = {'--no-pager', '-P', '-p', '--paginate', '--literal-pathspecs', '--glob-pathspecs',
                  '--noglob-pathspecs', '--icase-pathspecs', '--no-optional-locks', '--no-replace-objects'}
# 값을 다음 단어로 받는 전역 옵션
GIT_VALUE_OPTIONS = {'--git-dir', '--work-tree', '--namespace', '--super-prefix', '--config-env', '--attr-source'}
ASSIGNMENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')
GIT_ENV = 'GIT_* 환경변수'
TOPLEVEL = '$(git rev-parse --show-toplevel)'
# 해석하지 못한 문자열(python -c 등) 안의 흔적: git·svn 단어 뒤 같은 줄의 하위 명령 단어.
# 경로 조각(.git/·D:/git/)은 실행 파일 이름이 아니므로 git·svn 앞에 . / \ 가 붙으면 보지 않는다.
TRACE = re.compile(r'(?<![\w./\\-])git(?:\.exe)?\b[^\n]*?(?<![\w-])commit(?![\w-])')
PUSH_TRACE = re.compile(r'(?<![\w./\\-])git(?:\.exe)?\b[^\n]*?(?<![\w-])push(?![\w-])([^\n]*)')
FORCE_TRACE = re.compile(r'(?<![\w-])(?:--force[\w-]*|--mirror|-[A-Za-z0-9]*f[A-Za-z0-9]*)(?![\w-])'
                         r'|(?<![\w+-])\+[\w./:*@^~{}-]')
SVN_TRACE = re.compile(r'(?<![\w./\\-])svn(?:\.exe)?\b[^\n]*?(?<![\w-])(?:commit|ci)(?![\w-])')
# 스크립트 언어 문자열은 프로그램을 실행하는 호출이 있을 때만 흔적으로 본다(print('git commit')은 출력이다).
SCRIPT_INTERPRETERS = re.compile(r'(?:python|pypy)[0-9.]*w?|py|node(?:js)?|deno|bun|perl|ruby|php|lua(?:jit)?|rscript'
                                 r'|tclsh|osascript|ts-node|tsx|groovy')
EXEC_API = re.compile(r'system\s*\(|subprocess|popen|check_output|check_call|\.run\s*\(|exec[a-z]*\s*\(|spawn'
                      r'|child_process|execa|runtime|processbuilder|shell_exec|passthru|proc_open|`|\bqx\b|%x|open3'
                      r'|start-process|invoke-expression|\biex\b|os\.exec|pty\.', re.I)
# 문자열 안에서 실행 위치를 바꾸는 흔적(cd·Set-Location·os.chdir·git -C 등)
LOCATION_TRACE = re.compile(r'(?<![\w-])(?:cd|chdir|pushd|popd|sl|set-location|push-location|pop-location)(?![\w-])'
                            r'|chdir\s*\(|\bcwd\s*[=:]|--git-dir|--work-tree|git_dir|git_work_tree', re.I)
LOCATION_C = re.compile(r'(?<![\w-])-C(?![\w-])')
# 스크립트 파일·모듈(-m)을 실행하는 인터프리터의 표준 입력은 그 프로그램이 읽는 데이터다(gx-commit-index.py의 JSON 등).
SCRIPT_SUFFIXES = ('.py', '.pyw', '.js', '.mjs', '.cjs', '.ts', '.rb', '.pl', '.php', '.ps1', '.lua')
CODE_OPTIONS = {'-c', '-e', '-E', '--eval', '-p', '--print', '-r', '-Command', '-command', '-EncodedCommand'}
# git push 강제 옵션(앞부분 약어 포함)과 값을 다음 단어로 받는 긴 옵션
PUSH_FORCE = ('force', 'force-with-lease', 'force-if-includes', 'mirror')
PUSH_VALUE = ('repo', 'receive-pack', 'exec', 'push-option')
# git commit 긴 옵션과 값을 받는 방식(True: 다음 단어 또는 =, None: =로만, False: 값 없음) — 약어를 풀 때 쓴다.
COMMIT_OPTIONS = {
    'all': False, 'include': False, 'only': False, 'interactive': False, 'patch': False,
    'pathspec-from-file': True, 'pathspec-file-nul': False,
    'file': True, 'message': True, 'reuse-message': True, 'reedit-message': True, 'fixup': True, 'squash': True,
    'author': True, 'date': True, 'template': True, 'cleanup': True, 'trailer': True,
    'gpg-sign': None, 'untracked-files': None,
    'quiet': False, 'verbose': False, 'dry-run': False, 'short': False, 'branch': False, 'ahead-behind': False,
    'porcelain': False, 'long': False, 'null': False, 'amend': False, 'no-post-rewrite': False,
    'reset-author': False, 'signoff': False, 'edit': False, 'status': False, 'no-verify': False, 'verify': False,
    'allow-empty': False, 'allow-empty-message': False,
}
# 인덱스 밖의 작업 트리 내용을 커밋에 더하는 옵션
COMMIT_WORKTREE = {'all', 'include', 'only', 'interactive', 'patch', 'pathspec-from-file'}
COMMIT_WORKTREE_SHORT = set('aiop')
COMMIT_VALUE_SHORT = set('mFcCt')   # 값을 붙여 쓰거나 다음 단어로 받는다
COMMIT_ATTACHED_SHORT = set('Su')   # 값을 붙여 쓸 때만 받는다
ADD_OPTIONS = ('all', 'no-ignore-removal', 'ignore-removal', 'no-all', 'dry-run', 'verbose', 'force', 'interactive',
               'patch', 'edit', 'update', 'intent-to-add', 'refresh', 'ignore-errors', 'ignore-missing', 'renormalize',
               'no-warn-embedded-repo', 'sparse', 'chmod', 'pathspec-from-file', 'pathspec-file-nul')
# 같은 명령에서 commit 앞에 오면 커밋할 트리(인덱스·작업 트리)를 바꿀 수 있는 git 하위 명령
INDEX_CHANGING = {'rm', 'mv', 'restore', 'reset', 'stash', 'apply', 'am', 'update-index', 'read-tree', 'merge', 'pull',
                  'cherry-pick', 'revert', 'rebase', 'clean', 'checkout-index', 'sparse-checkout', 'submodule',
                  'mergetool', 'bisect'}
SVN_COMMIT = {'commit', 'ci'}
SVN_VALUE_OPTIONS = {'-m', '--message', '-F', '--file', '-r', '--revision', '-c', '--change', '-l', '--limit',
                     '-x', '--extensions', '--username', '--password', '--config-dir', '--config-option', '--depth',
                     '--set-depth', '--targets', '--encoding', '--with-revprop', '--changelist', '--cl', '--search',
                     '--search-and', '--diff-cmd', '--native-eol', '--editor-cmd', '--accept', '--show-item'}
ANSI_C = {'a': '\a', 'b': '\b', 'e': '\x1b', 'E': '\x1b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v',
          '\\': '\\', "'": "'", '"': '"', '?': '?'}


class ParseError(ValueError):
    """셸 문법으로 명령을 나누지 못했다."""


def ansi_c(text, i):
    """$'…'의 i(여는 따옴표 다음)부터 bash 규칙으로 푼 글자와 닫는 따옴표 다음 위치를 돌려준다."""
    out, n = [], len(text)
    while i < n and text[i] != "'":
        if text[i] != '\\' or i + 1 >= n:
            out.append(text[i])
            i += 1
            continue
        escape = text[i + 1]
        digits = re.match({'x': r'[0-9A-Fa-f]{1,2}', 'u': r'[0-9A-Fa-f]{1,4}', 'U': r'[0-9A-Fa-f]{1,8}'}
                          .get(escape, r'(?!)'), text[i + 2:])
        octal = re.match(r'[0-7]{1,3}', text[i + 1:])
        if digits:
            code = int(digits.group(0), 16)
            out.append(chr(code) if code <= 0x10FFFF else '?')
            i += 2 + len(digits.group(0))
        elif octal:
            out.append(chr(int(octal.group(0), 8) & 0xFF))
            i += 1 + len(octal.group(0))
        elif escape == 'c' and i + 2 < n:
            out.append(chr(ord(text[i + 2]) & 0x1F))
            i += 3
        else:
            out.append(ANSI_C.get(escape, '\\' + escape))
            i += 2
    if i >= n:
        raise ParseError(UNCLOSED)
    return ''.join(out), i + 1


def lex(text, i=0, nested=False):
    """셸 규칙으로 단어·연산자를 나눈다. nested면 짝이 맞는 ')'에서 멈추고 그 위치를 함께 돌려준다.

    항목: ('w', 값, 리터럴, 치환 명령들) · ('redir', 'file'|'here', 값, 리터럴, 치환 명령들) · ('op', 연산자)
    · ('group', 서브셸 명령) · ('doc', heredoc 본문 줄, 본문 치환 실행 여부)
    값은 치환을 원문대로 담고, 리터럴은 치환을 뺀 글자만 담는다(흔적 검사용). 리다이렉션 대상과 here-string은
    명령 인자가 아니다(`git commit -m x 2>&1`의 1을 경로로 보지 않는다). `#`로 시작하는 단어부터 줄 끝까지는 주석이다.
    """
    items, heredocs, n = [], [], len(text)
    word = None
    redirect = None

    def add(chars, literal=True):
        nonlocal word
        word = word or ([], [], [])
        word[0].append(chars)
        if literal:
            word[1].append(chars)

    def flush():
        nonlocal word, redirect
        if word is not None:
            entry = (''.join(word[0]), ''.join(word[1]), word[2])
            items.append(('redir', redirect, *entry) if redirect else ('w', *entry))
            redirect = None
        word = None

    def operator(entry):
        nonlocal redirect
        flush()
        redirect = None
        items.append(entry)

    def substitute(i):
        # i의 $( 또는 `부터 치환 하나를 단어에 원문으로 붙이고 끝 다음 위치를 돌려준다.
        if text[i] == '`':
            j = i + 1
            while j < n and text[j] != '`':
                j += 2 if text[j] == '\\' else 1
            if j >= n:
                raise ParseError(UNCLOSED)
            inner = text[i + 1:j]
        else:
            j = lex(text, i + 2, True)[1]
            inner = text[i + 2:j]
        add(text[i:j + 1], literal=False)
        word[2].append(inner)
        return j + 1

    while i < n:
        c = text[i]
        if c in ' \t\r':
            flush()
            i += 1
        elif c == '#' and word is None:
            while i < n and text[i] != '\n':
                i += 1
        elif c == '\\':
            if text[i + 1:i + 2] != '\n':
                add(text[i + 1:i + 2])
            i += 2
        elif text.startswith("$'", i):
            # ANSI-C 따옴표: 역슬래시로 쓴 \'·\x67 같은 글자를 bash처럼 푼다.
            chars, i = ansi_c(text, i + 2)
            add(chars)
        elif text.startswith('$"', i):
            i += 1  # 로캘 문자열은 큰따옴표와 같다
        elif c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                raise ParseError(UNCLOSED)
            add(text[i + 1:j])
            i = j + 1
        elif c == '"':
            add('')
            i += 1
            while True:
                if i >= n:
                    raise ParseError(UNCLOSED)
                c = text[i]
                if c == '"':
                    i += 1
                    break
                if c == '\\' and text[i + 1:i + 2] in ('$', '`', '"', '\\', '\n'):
                    if text[i + 1] != '\n':
                        add(text[i + 1])
                    i += 2
                elif c == '`' or text.startswith('$(', i):
                    i = substitute(i)
                else:
                    add(c)
                    i += 1
        elif c == '`' or text.startswith('$(', i):
            i = substitute(i)
        elif c == ')' and nested:
            flush()
            return items, i
        elif c == '(':
            j = lex(text, i + 1, True)[1]
            operator(('group', text[i + 1:j]))
            i = j + 1
        elif c == '\n':
            operator(('op', c))
            i = skip_heredocs(text, i + 1, heredocs)
        elif c in ';&|' and not text.startswith('&>', i):
            op = text[i:i + 2] if text[i:i + 2] in ('&&', '||', ';;', '|&') else c
            operator(('op', op))
            i += len(op)
        elif c in '<>&':
            # 리다이렉션. 바로 앞의 fd 숫자는 인자가 아니다. 다음 단어는 대상 파일(here-string이면 표준 입력 글자)이다.
            if word is not None and ''.join(word[0]).isdigit():
                word = None
            flush()
            if text.startswith('<<<', i):
                i += 3
                redirect = 'here'
            elif text.startswith('<<', i):
                strip = text.startswith('<<-', i)
                i, delimiter, quoted = read_delimiter(text, i + (3 if strip else 2))
                body = []
                # 따옴표 없는 구분자의 본문은 명령 치환이 실행된다 — 그 표시를 함께 둔다.
                items.append(('doc', body, not quoted))
                heredocs.append((delimiter, strip, body))
            else:
                j = i + 1 if c == '&' else i
                while j < n and text[j] in '<>':
                    j += 1
                i = j + 1 if c != '&' and j < n and text[j] in '&|' else j
                redirect = 'file'
        else:
            add(c)
            i += 1
    if nested:
        raise ParseError(UNCLOSED)
    flush()
    return items, i


def read_delimiter(text, i):
    """heredoc 구분자 단어를 따옴표를 벗겨 읽는다. 따옴표·역슬래시가 있었는지(본문 확장 없음)도 돌려준다."""
    n = len(text)
    while i < n and text[i] in ' \t':
        i += 1
    start, out, quoted = i, [], False
    while i < n and text[i] not in ' \t\r\n;&|()<>':
        c = text[i]
        if c in '\'"':
            j = text.find(c, i + 1)
            if j < 0:
                raise ParseError(UNCLOSED)
            out.append(text[i + 1:j])
            quoted = True
            i = j + 1
        else:
            if c == '\\':
                quoted = True
                i += 1
            out.append(text[i:i + 1])
            i += 1
    if i == start:
        raise ParseError('heredoc(<<) 구분자가 없어 명령을 해석할 수 없습니다')
    return i, ''.join(out), quoted


def expanded_substitutions(body):
    """따옴표 없는 구분자의 heredoc 본문에서 실행되는 명령 치환($(…)·`…`)을 찾는다."""
    found, i, n = [], 0, len(body)
    while i < n:
        if body[i] == '\\':
            i += 2
        elif body.startswith('$(', i):
            j = lex(body, i + 2, True)[1]
            found.append(body[i + 2:j])
            i = j + 1
        elif body[i] == '`':
            j = i + 1
            while j < n and body[j] != '`':
                j += 2 if body[j] == '\\' else 1
            if j >= n:
                raise ParseError(UNCLOSED)
            found.append(body[i + 1:j])
            i = j + 1
        else:
            i += 1
    return found


def skip_heredocs(text, i, heredocs):
    """줄바꿈 다음 위치 i부터 대기 중인 heredoc 본문을 각 항목에 담고, 본문 뒤 위치를 돌려준다."""
    for delimiter, strip, body in heredocs:
        while i < len(text):
            end = text.find('\n', i)
            end = len(text) if end < 0 else end
            line, i = text[i:end], end + 1
            mark = line.rstrip('\r')
            if (mark.lstrip('\t') if strip else mark) == delimiter:
                break
            body.append(line)
    heredocs.clear()
    return min(i, len(text))


def name(word):
    """실행 파일 이름 — 경로·.exe·대소문자를 무시한다."""
    base = word.replace('\\', '/').rsplit('/', 1)[-1].lower()
    return base[:-4] if base.endswith('.exe') else base


def executable_index(values, k=0):
    """접두어·변수 대입·rtk 래퍼(rtk proxy·err·summary·test)를 건너뛴 위치. 셸 내장 명령(cd·export)은 여기서 찾는다."""
    while k < len(values):
        if values[k] in PREFIXES or ASSIGNMENT.match(values[k]):
            k += 1
        elif name(values[k]) == 'rtk':
            k += 2 if k + 1 < len(values) and name(values[k + 1]) in RTK_WRAPPERS else 1
        else:
            break
    return k


def unwrap(values, k, cwd):
    """접두어·대입·rtk·래퍼(env·timeout·nice·xargs 등)와 그 옵션을 건너뛴 실제 실행 파일 위치.

    git·svn·파이프 앞 명령이 모두 이 규칙 하나로 실행 파일을 찾는다.
    (위치, 실행 위치, 정보)를 돌려준다. env -C·sudo -D는 실행 위치를 바꾼다(확정하지 못하면 이유 문자열).
    정보: 'xargs'(xargs로 실행하면 치환 글자 — -I가 없으면 ''), 'git_env'(GIT_* 대입이 붙었으면 True).
    """
    info = {}
    while k < len(values):
        start, k = k, executable_index(values, k)
        if any(ASSIGNMENT.match(value) and value.startswith('GIT_') for value in values[start:k]):
            info['git_env'] = True
        if k >= len(values):
            break
        exe = name(values[k])
        if exe not in WRAPPERS:
            break
        options, chdir, positionals = WRAPPERS[exe]
        if exe == 'xargs':
            info['xargs'] = ''
        k += 1
        while k < len(values):
            value = values[k]
            if value == '--':
                k += 1
                break
            if exe == 'env' and ASSIGNMENT.match(value):
                info['git_env'] = info.get('git_env') or value.startswith('GIT_')
                k += 1
                continue
            if value.startswith('-') and value != '-':
                key = value.split('=', 1)[0] if value.startswith('--') else value[:2]
                if key in options:
                    if value.startswith('--') and '=' in value:
                        argument, used = value.split('=', 1)[1], 1
                    elif not value.startswith('--') and len(value) > 2:
                        argument, used = value[2:], 1
                    else:
                        argument, used = (values[k + 1] if k + 1 < len(values) else ''), 2
                    if key in chdir:
                        result = directory(argument, cwd)
                        cwd = result if isinstance(result, Path) else f'{exe} {key} 대상을 확정할 수 없습니다 — {result}'
                    if exe == 'xargs' and key == '-I':
                        info['xargs'] = argument
                    k += used
                    continue
                if exe == 'xargs' and (value.startswith('-i') or value.startswith('--replace')):
                    replace = value.split('=', 1)[1] if '=' in value else value[2:] if value.startswith('-i') else ''
                    info['xargs'] = replace or '{}'
                k += 1
                continue
            if positionals:
                positionals -= 1
                k += 1
                continue
            break
    return k, cwd, info


def stdin_texts(items):
    """명령이 표준 입력으로 받는 글자: heredoc 본문과 here-string."""
    texts = []
    for item in items:
        if item[0] == 'doc':
            texts.append('\n'.join(item[1]))
        elif item[0] == 'redir' and item[1] == 'here':
            texts.append(item[2])
    return texts


def predicted_output(text):
    """명령 치환 안이 echo·printf·cat(heredoc·here-string)뿐이면 그 출력이 될 글자. 알 수 없으면 None."""
    try:
        items = lex(text)[0]
    except ParseError:
        return None
    if any(item[0] in ('op', 'group') for item in items):
        return None
    words = [item for item in items if item[0] == 'w']
    if not words or name(words[0][1]) not in OUTPUT_COMMANDS:
        return None
    exe, args = name(words[0][1]), [w[2] for w in words[1:]]
    if exe == 'echo':
        while args and re.fullmatch(r'-[neE]+', args[0]):
            args = args[1:]
    if exe == 'cat' and args:
        return None  # 파일 내용은 알 수 없다
    return ' '.join(args + stdin_texts(items))


def repo_top(path):
    """경로가 속한 작업 트리의 맨 위(.git 파일·폴더가 있는 곳). 저장소가 아니면 None."""
    for parent in (path, *path.parents):
        if (parent / '.git').exists():
            return parent
    return None


def expand_known(value, current):
    """bash가 확정적으로 푸는 ~·$HOME·$(git rev-parse --show-toplevel)을 푼다."""
    home = os.environ.get('HOME') or os.path.expanduser('~')
    if value == '~' or value.startswith('~/'):
        value = home + value[1:]
    for token in ('${HOME}', '$HOME'):
        if value == token or value.startswith(token + '/'):
            value = home + value[len(token):]
            break
    if (value == TOPLEVEL or value.startswith(TOPLEVEL + '/')) and isinstance(current, Path):
        top = repo_top(current)
        if top is not None:
            value = top.as_posix() + value[len(TOPLEVEL):]
    return value


def directory(value, current):
    """cd·git -C 값을 경로로 바꾼다. 확정할 수 없으면 그 이유(str)를 돌려준다(commit일 때만 차단)."""
    value = expand_known(value, current)
    if any(c in value for c in ('$', '`', '\n', '\r', '\x00')):
        return f'동적 경로({value[:60]})는 확정할 수 없습니다'
    if os.name == 'nt' and re.match(r'^/[a-zA-Z]/', value):
        value = value[1] + ':' + value[2:]
    path = Path(value)
    if not path.is_absolute():
        if isinstance(current, str):
            return current
        path = current / path
    path = path.resolve()
    return path if path.is_dir() else f'디렉터리가 없습니다({value[:80]})'


def change_directory(command, args, cwd):
    """cd·pushd 뒤 위치를 돌려준다. 확정할 수 없으면 이유(str)."""
    operands = [a for a in args if a not in ('-L', '-P', '-e', '-@', '--')]
    if command == 'popd' or len(operands) != 1 or operands[0] == '-':
        return f'{command} 이동 위치를 확정할 수 없습니다'
    result = directory(operands[0], cwd)
    return result if isinstance(result, Path) else f'{command} 대상을 확정할 수 없습니다 — {result}'


def git_subcommand(values, start, cwd):
    """values[start]에서 실행되는 git의 (하위 명령 위치, 대상 위치, 저장소 위치를 바꾸는 옵션, -c 설정)을 돌려준다.

    하위 명령이 없으면 None. 대상 위치를 확정하지 못하면 그 이유(str)가 대상 자리에 온다(commit일 때만 차단).
    -c 설정 키는 소문자로 담는다(alias.<이름>·remote.<이름>.push를 볼 때 쓴다).
    """
    target, override, config, i = cwd, '', {}, start + 1
    while i < len(values):
        value = values[i]
        if not value.startswith('-'):
            return i, target, override, config
        if value.startswith(('-C', '-c')):
            if len(value) == 2:
                i += 1
                if i >= len(values):
                    raise ValueError(f'git {value} 값이 없습니다')
            argument = values[i] if len(value) == 2 else value[2:]
            if value.startswith('-C'):
                result = directory(argument, target)
                target = result if isinstance(result, Path) else f'git -C 대상을 확정할 수 없습니다 — {result}'
            else:
                key, equal, setting = argument.partition('=')
                config[key.lower()] = setting if equal else 'true'
                if key.lower().startswith(('core.worktree', 'include')):
                    override = override or '-c ' + key
        elif value not in SAFE_GIT_FLAGS:
            override = override or value.split('=', 1)[0]
            if value in GIT_VALUE_OPTIONS:
                i += 1
        i += 1
    return None


def long_option(text, options):
    """긴 옵션 이름(앞부분 약어 허용)을 options의 정식 이름으로 푼다. 없거나 모호하면 ''(git도 거부한다)."""
    if text in options:
        return text
    matches = [option for option in options if option.startswith(text)]
    return matches[0] if text and len(matches) == 1 else ''


def commit_kind(args):
    """git commit 인자가 인덱스만 담으면 'index', 작업 트리 내용을 더 담으면 'worktree'."""
    i, options = 0, True
    while i < len(args):
        value = args[i]
        i += 1
        if options and value == '--':
            options = False
        elif options and value.startswith('--'):
            option = long_option(value[2:].split('=', 1)[0], COMMIT_OPTIONS)
            if option in COMMIT_WORKTREE:
                return 'worktree'
            if COMMIT_OPTIONS.get(option) is True and '=' not in value:
                i += 1
        elif options and value.startswith('-') and value != '-':
            for position, letter in enumerate(value[1:], 1):
                if letter in COMMIT_WORKTREE_SHORT:
                    return 'worktree'
                if letter in COMMIT_VALUE_SHORT or letter in COMMIT_ATTACHED_SHORT:
                    if letter in COMMIT_VALUE_SHORT and position == len(value) - 1:
                        i += 1
                    break
        else:
            return 'worktree'  # 경로 지정
    return 'index'


def force_push(args):
    """git push 인자의 강제 푸시 근거(--force·--force-with-lease·--force-if-includes·--mirror·-f 묶음·+refspec)."""
    i, options = 0, True
    while i < len(args):
        value = args[i]
        i += 1
        if options and value == '--':
            options = False
        elif options and value.startswith('--'):
            option = value[2:].split('=', 1)[0]
            # 약어도 git이 받는다(--mir). 모호한 약어는 git이 거부하므로 막아도 잃는 것이 없다.
            if option and not option.startswith('no-') and any(n.startswith(option) for n in PUSH_FORCE):
                return value
            if option and '=' not in value and any(n.startswith(option) for n in PUSH_VALUE):
                i += 1
        elif options and value.startswith('-') and value != '-':
            for position, letter in enumerate(value[1:], 1):
                if letter == 'f':
                    return value
                if letter == 'o':  # -o <push-option>: 나머지 글자나 다음 단어가 값이다
                    if position == len(value) - 1:
                        i += 1
                    break
        elif value.startswith('+'):
            return value
    return ''


def config_force(config):
    """-c로 준 설정이 강제 푸시가 되는 근거(remote.<이름>.mirror=true, remote.<이름>.push=+…)."""
    for key, value in config.items():
        if re.fullmatch(r'remote\..+\.mirror', key) and value.lower() in ('true', 'yes', 'on', '1'):
            return '-c ' + key
        if re.fullmatch(r'remote\..+\.push', key) and value.startswith('+'):
            return '-c ' + key
    return ''


def is_top_path(path, target, top):
    """git add 경로가 작업 트리 전체인가(:/ 또는 맨 위 폴더)."""
    if path in (':/', ':/:', ':(top)', ':(top).'):
        return True
    if top is None:
        return False
    resolved = directory(path, target)
    return isinstance(resolved, Path) and resolved == top


def add_event(args, target):
    """git add 인자로 인덱스 변화를 분류한다: 작업 트리 전체(add-full)·일부(add-part)·다른 방식(change)·없음(None)."""
    full = partial = dry = other = False
    paths, i, options = [], 0, True
    while i < len(args):
        value = args[i]
        i += 1
        if options and value == '--':
            options = False
        elif options and value.startswith('--'):
            option = long_option(value[2:].split('=', 1)[0], ADD_OPTIONS)
            if option in ('all', 'no-ignore-removal'):
                full = True
            elif option == 'dry-run':
                dry = True
            elif option in ('force', 'renormalize', 'chmod', 'intent-to-add'):
                other = True
            elif option in ('update', 'patch', 'interactive', 'edit', 'no-all', 'ignore-removal', 'sparse',
                            'pathspec-from-file'):
                partial = True
                if option == 'pathspec-from-file' and '=' not in value:
                    i += 1
        elif options and value.startswith('-') and value != '-':
            letters = set(value[1:])
            full = full or 'A' in letters
            dry = dry or 'n' in letters
            other = other or bool(letters & set('fN'))
            partial = partial or bool(letters & set('upie'))
        else:
            paths.append(value)
    if dry:
        return None
    if other:
        return ('change',)
    top = repo_top(target) if isinstance(target, Path) else None
    if paths and not all(is_top_path(path, target, top) for path in paths):
        return ('add-part',)
    if partial:
        return ('add-part',)
    if full or paths:
        return ('add-full',)
    return None  # 인자 없는 git add는 아무것도 더하지 않는다


def known_branch(target, branch):
    """브랜치(로컬 또는 원격 추적)가 있는가. 확인하지 못하면 False(경로 checkout으로 본다)."""
    if not isinstance(target, Path):
        return False
    top = repo_top(target) or target
    try:
        result = subprocess.run(['git', '-c', f'safe.directory={top.as_posix()}', '-C', str(target), 'for-each-ref',
                                 '--count=1', '--format=x', f'refs/heads/{branch}', f'refs/remotes/*/{branch}'],
                                capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and bool(result.stdout.strip())


def tracked_name(value):
    """-t·--track으로 원격 추적 브랜치에서 만들 로컬 브랜치 이름(origin/main → main)."""
    return value.split('/', 1)[1] if '/' in value else value


def switch_event(sub, args, target):
    """checkout·switch 인자로 바뀌는 브랜치를 찾는다. 경로 checkout이면 트리 변화(change)다.

    ('branch', 이름, 트리 유지)를 돌려준다. 시작점 없이 새 브랜치를 만들면 인덱스·작업 트리가 그대로다.
    """
    create, detach, track, paths, positional = None, False, False, False, []
    creating = ('-b', '-B', '--orphan') if sub == 'checkout' else ('-c', '-C', '--create', '--force-create', '--orphan')
    i = 0
    while i < len(args):
        value = args[i]
        i += 1
        if value == '--':
            paths = sub == 'checkout'
            break
        if value in creating:
            create = args[i] if i < len(args) else '?'
            i += 1
        elif value.startswith('--') and value.split('=', 1)[0] in creating and '=' in value:
            create = value.split('=', 1)[1]
        elif not value.startswith('--') and value[:2] in creating and len(value) > 2:
            create = value[2:]
        elif value in ('--detach', '-d') and (sub == 'switch' or value == '--detach'):
            detach = True
        elif value in ('-t', '--track') or value.startswith('--track='):
            track = True
        elif value in ('-p', '--patch', '--ours', '--theirs', '--pathspec-from-file') and sub == 'checkout':
            paths = True
        elif value.startswith('-') and value != '-':
            continue
        else:
            positional.append(value)
    if create:
        return ('branch', create, not positional)
    if detach:
        return ('branch', '?', False)
    if paths or not positional or (sub == 'checkout' and len(positional) > 1):
        return ('change',) if sub == 'checkout' else ('branch', '?', False)
    branch = positional[0]
    if branch == '-' or branch.startswith('@{'):
        return ('branch', '?', False)
    if track:
        return ('branch', tracked_name(branch), False)
    if sub == 'switch' or branch in PROTECTED or known_branch(target, branch):
        return ('branch', branch, False)
    return ('change',)  # 같은 이름의 브랜치가 없으면 경로 checkout이다


def branch_event(sub, args, target):
    """commit 앞의 git 하위 명령이 커밋할 트리·브랜치를 바꾸는 방식. 바꾸지 않으면 None."""
    if sub in ('add', 'stage'):
        return add_event(args, target)
    if sub in ('checkout', 'switch'):
        return switch_event(sub, args, target)
    names = [a for a in args if not a.startswith('-')]
    if sub == 'branch' and any(a in ('-m', '-M', '--move') for a in args):
        if len(names) == 1:
            return ('branch', names[0], True)
        return ('branch-maybe', names[-1]) if names else None  # 현재 브랜치를 바꿨는지는 알 수 없다
    if sub == 'symbolic-ref' and names[:1] == ['HEAD']:
        if any(a in ('-d', '--delete') for a in args):
            return ('branch', '?', True)
        if len(names) == 2:
            ref = names[1]
            return ('branch', ref[len('refs/heads/'):] if ref.startswith('refs/heads/') else '?', True)
    if sub == 'init' and not names:
        return ('init',)
    if sub in INDEX_CHANGING:
        return ('change',)
    return None


def svn_subcommand(args):
    """svn 인자의 첫 하위 명령(옵션과 그 값을 건너뛴다)."""
    i = 0
    while i < len(args):
        value = args[i]
        if value == '--':
            return args[i + 1] if i + 1 < len(args) else ''
        if not value.startswith('-'):
            return value
        i += 2 if value in SVN_VALUE_OPTIONS else 1
    return ''


def dynamic(text):
    """변수·명령 치환이 든 단어(실행해 봐야 값을 안다)."""
    return '$' in text or '`' in text


class Scan:
    def __init__(self, origin):
        self.origin = origin
        self.lines = {}  # 출력 줄 → 처음 나온 순서
        # 실행 순서대로 쌓는 (저장소 키, 사건, 끊김 수). 키 '*'는 위치를 모르는 사건이다.
        self.events = []
        # &&가 아닌 연산자(;·||·|·&·줄바꿈)를 지난 횟수 — 같으면 앞 명령이 성공해야 뒤 명령이 실행된다.
        self.breaks = 0
        self.guessing = 0  # 변수로 쓴 실행 파일을 git이라고 가정하는 중이면 커밋도 probe로 낸다

    def emit(self, line):
        self.lines.setdefault(line, len(self.lines))

    def record(self, target, event):
        key = '*' if isinstance(target, str) else (repo_top(target) or target)
        self.events.append((key, event, self.breaks))

    def commit(self, tag, kind, target):
        """같은 명령의 앞선 사건(add·checkout 등)을 반영해 commit·probe 줄을 낸다."""
        key = repo_top(target) or target
        branch, kinds = '-', set()
        for event_key, event, breaks in self.events:
            if event_key not in (key, '*'):
                continue
            if event[0] == 'branch':
                branch = '?' if event[1] == '?' else (':' if breaks == self.breaks else '?') + event[1]
                if not event[2]:
                    kinds.add('change')  # 다른 브랜치로 옮기면 인덱스·작업 트리도 바뀐다
            elif event[0] == 'branch-maybe':
                branch = '?' + event[1]
            else:
                kinds.add(event[0])
        if self.guessing or ('init' in kinds and repo_top(target) is None):
            tag = 'probe'  # 가정한 실행 파일의 커밋, 같은 명령에서 새로 만드는 저장소의 첫 커밋
        if 'change' in kinds:
            kind = 'unknown'
        elif 'add-part' in kinds and kind == 'index':
            kind = 'both'
        elif 'add-full' in kinds:
            kind = 'worktree'
        self.emit(f'{tag} {kind} {branch} {target.as_posix()}')

    def run(self, text, cwd, env, depth=0):
        """cwd는 Path 또는 확정하지 못한 이유(str), env는 대상을 바꾸는 GIT_* 환경 표식('' = 없음)."""
        if depth > 8:
            raise ValueError('중첩된 셸 명령이 너무 깊어 해석하지 않습니다')
        segment, upstream = [], None
        for item in lex(text)[0] + [('op', None)]:
            if item[0] != 'op':
                segment.append(item)
                continue
            if segment:
                cwd, env = self.command(segment, cwd, env, depth, upstream)
            if item[1] is not None and item[1] != '&&':
                self.breaks += 1
            # 파이프 뒤 명령은 앞 명령의 출력을 표준 입력으로 받는다(echo … | bash).
            upstream = segment if item[1] in ('|', '|&') and segment else None
            segment = []

    def command(self, items, cwd, env, depth, upstream=None):
        # 서브셸·명령 치환(따옴표 없는 heredoc 본문 포함)은 지금 위치에서 따로 실행된다. 그 안의 cd는 바깥에 남지 않는다.
        # 치환 안의 줄바꿈·;는 바깥 명령의 실행 조건이 아니다 — 커밋 메시지 heredoc이 앞의 브랜치 전환을 불확실하게 만들지 않게
        # 끊김 수를 되돌린다. 서브셸은 종료 코드가 바깥 &&에 이어지므로 그대로 센다.
        for item in items:
            if item[0] == 'group':
                self.run(item[1], cwd, env, depth + 1)
                continue
            if item[0] in ('w', 'redir'):
                inners = item[-1]
            elif item[0] == 'doc' and item[2]:
                inners = expanded_substitutions('\n'.join(item[1]))
            else:
                continue
            for inner in inners:
                breaks = self.breaks
                self.run(inner, cwd, env, depth + 1)
                self.breaks = breaks
        words = [item for item in items if item[0] == 'w']
        values = [w[1] for w in words]
        k = executable_index(values)
        local = env or (GIT_ENV if any(ASSIGNMENT.match(v) and v.startswith('GIT_') for v in values[:k]) else '')
        if k >= len(values):
            return cwd, local  # 대입만 있는 명령은 이후 명령의 환경에 남을 수 있다
        first, args = name(values[k]), values[k + 1:]
        if first in ('cd', 'pushd', 'popd'):
            return change_directory(first, args, cwd), env
        if first in ('export', 'declare', 'typeset', 'readonly', 'local'):
            return cwd, env or (GIT_ENV if any(a.startswith('GIT_') for a in args) else '')
        k, run_cwd, info = unwrap(values, k, cwd)
        if info.get('git_env'):
            local = local or GIT_ENV
        if k < len(values):
            self.invoke(words, k, run_cwd, local, depth, upstream, items, info)
        return cwd, env

    def invoke(self, words, k, cwd, env, depth, upstream, items, info):
        values = [w[1] for w in words]
        exe, args = name(values[k]), values[k + 1:]
        if dynamic(values[k]):
            self.speculate(words, k, cwd, env, depth, upstream, items)
            return
        if exe in DATA_COMMANDS:
            return  # 인자·heredoc은 출력·검색될 뿐 실행되지 않는다
        if exe in SHELLS:
            self.shell(args, items, cwd, env, depth, upstream)
            return
        if exe == 'eval':
            self.run(' '.join(args), cwd, env, depth + 1)
            return
        if exe == 'svn':
            if svn_subcommand(args) in SVN_COMMIT:
                self.emit('svn-commit')
            return  # 다른 하위 명령의 인자는 데이터다
        if exe == 'git':
            self.git(values, k, cwd, env, depth, upstream, info)
            return
        # git·svn을 인자로 넘겨 실행하는 명령(스크립트·알 수 없는 래퍼): 뒤 단어의 git·svn을 실행되는 것으로 본다.
        git = next((j for j in range(k + 1, len(values)) if name(values[j]) == 'git'), None)
        if git is not None:
            override = GIT_ENV if any(ASSIGNMENT.match(v) and v.startswith('GIT_') for v in values[k:git]) else ''
            self.git(values, git, cwd, env or override, depth, upstream, {})
        svn = next((j for j in range(k + 1, len(values)) if name(values[j]) == 'svn'), None)
        if svn is not None and svn_subcommand(values[svn + 1:]) in SVN_COMMIT:
            self.emit('svn-commit')
        self.opaque(exe, words[k:], items, cwd, upstream)

    def opaque(self, exe, words, items, cwd, upstream):
        """git·svn을 직접 실행하지 않는 명령(python -c 등): 해석하지 못한 문자열·표준 입력·파이프 입력의 흔적을 본다."""
        args = [w[1] for w in words[1:]]
        stdin = [] if stdin_is_data(args) else stdin_texts(items) + (piped_texts(upstream) if upstream else [])
        if SCRIPT_INTERPRETERS.fullmatch(exe):
            # 스크립트 언어: 코드 인자와 표준 입력 코드만 본다. 스크립트 파일에 넘긴 한 단어 인자는 그 프로그램의 데이터다.
            code = [words[i + 1][2] for i in range(1, len(words) - 1) if words[i][1] in CODE_OPTIONS]
            self.trace(code + stdin, cwd, require_exec=True)
            return
        self.trace([w[2] for w in words] + stdin, cwd)

    def speculate(self, words, k, cwd, env, depth, upstream, items):
        """실행 파일 자리가 변수·치환이다. echo·printf·cat 치환이면 그 출력으로, 아니면 git·svn·셸이라고 가정해 다시 본다."""
        word, rest = words[k], [w[1] for w in words[k + 1:]]
        tail = ' '.join(shlex.quote(value) for value in rest)
        outputs = [predicted_output(inner) for inner in word[3]]
        if word[3] and None not in outputs:
            head = word[1]
            for inner, output in zip(word[3], outputs):
                head = head.replace('$(' + inner + ')', output).replace('`' + inner + '`', output)
            self.script(head + ' ' + tail, cwd, env, depth + 1)
            return
        self.guessing += 1
        try:
            self.script('git ' + tail, cwd, env, depth + 1)
            if 'svn' in word[1].lower():
                self.script('svn ' + tail, cwd, env, depth + 1)
            try:
                self.shell(rest, items, cwd, env, depth, upstream)
            except ParseError:
                pass  # 셸이 아니었을 수 있는 가정이다
        finally:
            self.guessing -= 1
        self.trace([w[2] for w in words[k:]], cwd)

    def git(self, values, start, cwd, env, depth, upstream, info):
        found = git_subcommand(values, start, cwd)
        replace = info.get('xargs')
        if replace is not None and (found is None or (replace and any(replace in v for v in values[start + 1:]))):
            self.xargs_git(values[start:], cwd, env, depth, upstream, replace)
            return
        if found is None:
            return
        index, target, option, config = found
        sub, rest = values[index], values[index + 1:]
        if dynamic(sub):
            # 하위 명령이 변수·치환이다: 강제 옵션이 있으면 막고, 커밋이 될 수 있는 위치로 검사한다.
            evidence = force_push(rest)
            if evidence:
                self.emit('force-push ' + evidence)
            if isinstance(target, str):
                raise ValueError(target)
            self.commit('probe', 'unknown', target)
            return
        alias = config.get('alias.' + sub.lower())
        if alias is not None:
            tail = ' '.join(shlex.quote(value) for value in rest)
            expanded = alias[1:] if alias.startswith('!') else 'git ' + alias
            self.script(expanded + ' ' + tail, target, env, depth + 1)
            return
        if sub == 'commit':
            override = env or option
            if override:
                raise ValueError(f'Git 저장소 위치를 바꾸는 {override}와 결합한 commit은 대상을 확정할 수 없습니다')
            if isinstance(target, str):
                raise ValueError(target)
            self.commit('commit', commit_kind(rest), target)
            return
        if sub == 'push':
            evidence = force_push(rest) or config_force(config)
            if evidence:
                self.emit('force-push ' + evidence)
            return
        event = branch_event(sub, rest, target)
        if event:
            self.record(target, event)

    def xargs_git(self, command, cwd, env, depth, upstream, replace):
        """xargs가 표준 입력으로 git 인자를 채운다. 파이프 입력을 알면 채운 명령으로, 모르면 커밋 위치로 본다."""
        piped = piped_texts(upstream) if upstream else []
        if not piped:
            evidence = force_push(command[1:])
            if evidence:
                self.emit('force-push ' + evidence)
            if isinstance(cwd, str):
                raise ValueError(cwd)
            self.commit('probe', 'unknown', cwd)
            return
        quoted = ' '.join(shlex.quote(value) for value in command)
        for text in piped:
            if replace:
                for line in text.splitlines() or ['']:
                    self.script(quoted.replace(replace, line), cwd, env, depth + 1)
            else:
                self.script(quoted + ' ' + text, cwd, env, depth + 1)

    def trace(self, texts, cwd, require_exec=False):
        for text in texts:
            if require_exec and not EXEC_API.search(text):
                continue
            if TRACE.search(text):
                if LOCATION_TRACE.search(text) or LOCATION_C.search(text):
                    raise ValueError('실행 위치를 바꾸는 문자열 안의 git commit은 대상을 확정할 수 없습니다')
                self.commit('probe', 'worktree', cwd if isinstance(cwd, Path) else self.origin)
            for match in PUSH_TRACE.finditer(text):
                force = FORCE_TRACE.search(match.group(1))
                if force:
                    self.emit('force-push ' + force.group(0))
            if SVN_TRACE.search(text):
                self.emit('svn-commit')

    def script(self, text, cwd, env, depth):
        """셸이 표준 입력으로 읽는 글자를 명령으로 판정한다. 셸 문법으로 나눌 수 없으면 흔적만 본다."""
        try:
            self.run(text, cwd, env, depth)
        except ParseError:
            self.trace([text], cwd)

    def shell(self, args, items, cwd, env, depth, upstream):
        """bash/sh -c 스크립트나 표준 입력(heredoc·here-string·파이프)을 같은 위치의 명령으로 다시 판정한다."""
        j, script, stdin = 0, False, False
        while j < len(args) and args[j][:1] in ('-', '+') and args[j] not in ('-', '--'):
            if args[j] in ('-o', '+o', '-O', '+O'):
                j += 1
            elif not args[j].startswith('--'):
                script = script or 'c' in args[j]
                stdin = stdin or 's' in args[j]
            j += 1
        if j < len(args) and args[j] in ('-', '--'):
            j += 1
        if script:
            if j < len(args):
                self.run(args[j], cwd, env, depth + 1)
        elif stdin or j >= len(args):
            for text in stdin_texts(items) or (piped_texts(upstream) if upstream else []):
                self.script(text, cwd, env, depth + 1)


def stdin_is_data(args):
    """스크립트 파일(.py 등)이나 -m 모듈을 실행하면 표준 입력은 코드가 아니라 그 프로그램의 입력이다."""
    if any(value in CODE_OPTIONS for value in args):
        return False
    return '-m' in args or any(value.lower().endswith(SCRIPT_SUFFIXES) for value in args)


def piped_texts(items):
    """파이프 앞 명령이 내보낼 수 있는 글자: 실행 파일 뒤 인자를 이은 글자와 그 명령의 heredoc·here-string.

    실행 파일은 git·svn과 같은 unwrap 규칙으로 찾는다(rtk err·timeout·env 뒤의 echo도 그 echo의 인자만 본다).
    """
    words = [item for item in items if item[0] == 'w']
    k = unwrap([w[1] for w in words], 0, '파이프 앞 명령의 실행 위치는 쓰지 않는다')[0]
    arguments = ' '.join(w[2] for w in words[k + 1:])
    return ([arguments] if arguments else []) + stdin_texts(items)


def scan(payload):
    command = payload['tool_input']['command']
    if not isinstance(command, str):
        raise ValueError('command는 문자열이어야 합니다')
    origin = Path(payload.get('cwd') or os.getcwd()).resolve()
    result = Scan(origin)
    result.run(command, origin, '')
    return list(result.lines)


def main():
    if sys.version_info < (3, 10):
        return 3  # 훅이 다음 인터프리터를 찾는다
    try:
        lines = scan(json.loads(sys.stdin.buffer.read().decode('utf-8')))
        sys.stdout.buffer.write(''.join(line + '\n' for line in lines).encode('utf-8'))
        return 0
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        message = str(exc)
    except Exception as exc:  # noqa: BLE001 — 해석 도우미 결함도 통과가 아니라 차단 사유가 된다
        message = f'명령 해석 도우미 오류({type(exc).__name__})'
    message = message.replace('\n', ' ').strip() or '명령을 해석하지 못했습니다'
    sys.stdout.buffer.write((message + '\n').encode('utf-8'))
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
