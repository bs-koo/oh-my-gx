#!/usr/bin/env python3
"""Plan affected tests for the current changes; never execute commands."""
import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

EXCLUDED = {'.git', '.dev', 'node_modules', '.gradle', 'build', 'dist', '.venv', '__pycache__'}
DEPENDENCIES = {'package.json', 'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml',
                'bun.lock', 'bun.lockb', 'build.gradle', 'build.gradle.kts',
                'settings.gradle', 'settings.gradle.kts', 'gradle.properties',
                'pom.xml', 'requirements.txt', 'pyproject.toml', 'poetry.lock',
                'uv.lock', 'go.mod', 'go.sum', 'Cargo.toml', 'Cargo.lock'}


def selection_excluded(path):
    """Pipeline records and gx-context Markdown under context/; code kept in context/ still selects tests."""
    return path.startswith('.dev/') or bool(re.fullmatch(r'context/.+\.md', path))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def git(root, *args):
    return subprocess.run(['git', '-c', f'safe.directory={root.as_posix()}', *args],
                          cwd=root, check=True, capture_output=True).stdout


def fingerprint(root):
    spec = importlib.util.spec_from_file_location('gx_fingerprint',
                                                Path(__file__).with_name('codex-fingerprint.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.fingerprint(root)


def relative(value):
    path = str(value).replace('\\', '/')
    if not path or path.startswith('/') or re.match(r'^[A-Za-z]:', path) or '..' in path.split('/'):
        raise ValueError(f'expected repository-relative path: {value!r}')
    return path.removeprefix('./').rstrip('/') or '.'


def matches(path, patterns):
    return any(fnmatch.fnmatchcase(path, pattern) or
               (pattern.startswith('**/') and fnmatch.fnmatchcase(path, pattern[3:]))
               for pattern in patterns)


def file_operands(files):
    return shlex.join('./' + path if path.startswith('-') else path for path in files)


def path_pattern(pattern):
    return '/' in pattern.removeprefix('**/')


def detected(path, patterns):
    """File-name markers match any directory; markers containing '/' are repository-relative paths."""
    return any(matches(path if path_pattern(p) else path.rsplit('/', 1)[-1], [p]) for p in patterns)


def walk(root, start):
    for directory, folders, names in os.walk(start):
        folders[:] = sorted(f for f in folders if f not in EXCLUDED and not Path(directory, f).is_symlink())
        yield from (Path(directory, name).relative_to(root).as_posix() for name in sorted(names))


def has_marker(root, directory, patterns):
    """A name marker sits directly in the project root; a path marker may sit anywhere under it."""
    base = root.resolve()
    folder = (base / directory).resolve()
    if any(detected(file.name, [p for p in patterns if not path_pattern(p)])
           for file in folder.iterdir() if file.is_file()):
        return True
    paths = [p for p in patterns if path_pattern(p)]
    return bool(paths) and any(detected(path, paths) for path in walk(base, folder))


CD_PREFIX = re.compile(r'\s*cd\s+(?:"([^"]+)"|\'([^\']+)\'|([^\s;&|]+))\s*&&\s*(\S.*)', re.DOTALL)


def project_commands(directory, settings):
    """Commands run in the detected project directory, so a leading cd into that same directory is dropped."""
    if directory == '.':
        return settings
    result = dict(settings)
    for field in ('test', 'focusedTest', 'affectedTest', 'buildOnly', 'build'):
        command = settings.get(field)
        if not isinstance(command, str) or not re.match(r'\s*cd\s', command):
            continue
        found = CD_PREFIX.fullmatch(command)
        target = next((part for part in found.groups()[:3] if part), '') if found else ''
        if target.replace('\\', '/').removeprefix('./').rstrip('/') != directory:
            raise ValueError(f'{field} leaves project directory {directory!r}: run it from that directory, '
                             f'or set roots ["."] to run it from the repository root: {command}')
        result[field] = found.group(4)
    return result


def discover(root, types):
    files = list(walk(root, root))
    projects = []
    for name, settings in types.items():
        explicit = settings.get('roots')
        roots = {relative(path) for path in explicit} if explicit is not None else {
            str(Path(file).parent).replace('\\', '/') for file in files
            if detected(file, settings.get('detect', []))}
        for directory in sorted(roots):
            folder = (root / directory).resolve()
            if not folder.is_relative_to(root):
                raise ValueError(f'project root is outside repository: {name}:{directory}')
            if not folder.is_dir() or not has_marker(root, directory, settings.get('detect', [])):
                if explicit is not None:
                    raise ValueError(f'configured project root not detected: {name}:{directory}')
                continue
            projects.append({'type': name, 'cwd': directory, 'settings': settings})
    if not projects:
        raise ValueError('no project types detected; verification is blocked')
    return projects


def under(path, directory):
    return directory == '.' or path == directory or path.startswith(directory + '/')


def local(path, directory):
    return path if directory == '.' else path[len(directory) + 1:]


def configuration_path(path):
    name = Path(path).name
    return (name in DEPENDENCIES or
            name in {'.npmrc', '.yarnrc', '.yarnrc.yml', '.babelrc', '.babelrc.json',
                     '.swcrc', '.browserslistrc', 'pytest.ini', 'setup.cfg', 'tox.ini'} or
            bool(re.fullmatch(r'(?:tsconfig|jsconfig)(?:\.[^/]+)?\.json', name)) or
            bool(re.search(r'(^|/)([^/]*[.]config[.][^/]+|conftest[.]py|gradlew(?:[.]bat)?)$', path)))


def changed_paths(root, base):
    # Includes committed branch work, index/worktree edits, deletions and untracked files.
    value = git(root, 'diff', '--name-only', '--no-renames', '-z', f'{base}...HEAD')
    value += git(root, 'diff', '--name-only', '--no-renames', '-z', 'HEAD')
    value += git(root, 'ls-files', '--others', '--exclude-standard', '-z')
    return sorted({relative(p.decode('utf-8')) for p in value.split(b'\0') if p})


def build_command(settings):
    if settings.get('buildOnly'):
        return settings['buildOnly']
    command = settings.get('build', '').strip()
    if not command:
        return None
    # Only this exact known command is safely converted. Custom builds must declare buildOnly.
    if command in ('./gradlew build', 'gradlew build', 'gradlew.bat build'):
        return command + ' -x test testClasses'
    raise ValueError('buildOnly required for custom build command (test-free execution must be explicit)')


def select_tests(root, project, paths, task_tests, global_reason, ownership):
    settings, directory = project['settings'], project['cwd']
    folder = (root / directory).resolve()
    policy = settings.get('testSelection', {})
    changed = sorted({local(path, directory) for path in paths if under(path, directory)})
    required = {local(path, directory) for path in task_tests if under(path, directory)}
    full_reason = global_reason
    selected, related = set(required), set()
    mappings = list(policy.get('mappings', []))
    for rule in ownership:
        sources = [local(p, directory) for p in rule['sources'] if under(p, directory)]
        owned_tests = [local(p, directory) for p in rule['tests'] if under(p, directory)]
        if sources and owned_tests and len(owned_tests) == len(rule['tests']):
            mappings.append({'sources': sources, 'tests': owned_tests})
    for path in changed:
        if not (folder / path).resolve().is_relative_to(folder):
            raise ValueError(f'test selection path is outside selected project: {directory}:{path}')
        if configuration_path(path) or matches(path, policy.get('crosscutting', [])):
            full_reason = 'dependency/config/crosscutting change'
            continue
        if matches(path, policy.get('ignore', [])):
            continue
        mapped = [rule for rule in mappings if matches(path, rule['sources'])]
        covered = bool(mapped and any(rule.get('tests') for rule in mapped))
        if covered:
            selected.update(test for rule in mapped for test in rule['tests'])
        if matches(path, policy.get('tests', ['**/test_*.py', '**/*_test.py', '**/*.test.*',
                                            '**/*.spec.*', '**/*Test.java', '**/*Tests.java',
                                            '**/*Test.kt', '**/*Tests.kt'])):
            selected.add(path)
        elif not covered:
            related.add(path)
    for path in selected | related:
        if not (folder / path).resolve().is_relative_to(folder):
            raise ValueError(f'test selection path is outside selected project: {directory}:{path}')
    if any(not (root / directory / path).is_file() for path in selected):
        full_reason = 'mapped/required test missing or deleted'
    if related and not full_reason:
        if settings.get('affectedTest'):
            template = settings['affectedTest']
        else:
            package = root / directory / 'package.json'
            script = read_json(package).get('scripts', {}).get('test', '') if package.is_file() else ''
            # Only a simple recognized script has known forwarding semantics.
            if selected:
                # A related-source invocation cannot certify separately required tests.
                template = None
            elif re.fullmatch(r'vitest(?:\s+run)?', script.strip()):
                template = 'npm test -- related --run {files}'
            elif re.fullmatch(r'jest', script.strip()):
                template = 'npm test -- --runInBand --findRelatedTests {files}'
            else:
                template = None
        if template and '{files}' in template:
            files = sorted(related | selected)
            return template.replace('{files}', file_operands(files)), files, 'affected runner'
        full_reason = 'unmapped changed file or unsupported affected runner'
    if not full_reason and not changed and not required and policy.get('independent') is True:
        return None, [], 'unaffected independent project'
    if full_reason or not changed and not required:
        return settings.get('test'), ['*'], full_reason or 'unaffected detected project; conservative full coverage'
    if selected:
        template = settings.get('focusedTest', '')
        files = sorted(selected)
        if '{files}' in template:
            return template.replace('{files}', file_operands(files)), files, 'mapped/changed tests'
        if '--tests {pattern}' in template and all(path.endswith(('.java', '.kt')) for path in files):
            patterns = ' '.join('--tests ' + shlex.quote(Path(path).stem) for path in files)
            return template.replace('--tests {pattern}', patterns), files, 'mapped/changed tests'
        return settings.get('test'), ['*'], 'focused template unsupported'
    # Explicit ignore is the only path to an empty selection, and is visible in the plan.
    return None, [], 'all changes explicitly ignored by project policy'


def plan(args):
    root = args.cwd.resolve()
    config_path = (args.config or root / '.claude/config.json').resolve()
    config = read_json(config_path)
    projects = discover(root, config.get('projectTypes', {}))
    for project in projects:
        project['settings'] = project_commands(project['cwd'], project['settings'])
    # Pipeline records and root context/ documents do not select tests; context/ stays in the fingerprint.
    paths = sorted({relative(p) for p in (changed_paths(root, args.base) +
                                         (read_json(args.changed_file) if args.changed_file else []))
                    if not selection_excluded(relative(p))})
    tests = sorted({relative(p) for p in read_json(args.tests_file)}) if args.tests_file else []
    for path in set(paths) | set(tests):
        if not (root / path).resolve().is_relative_to(root):
            raise ValueError(f'changed/required path is outside repository: {path}')
    ownership = read_json(args.ownership_file) if args.ownership_file else []
    for rule in ownership:
        rule['sources'] = [relative(p) for p in rule['sources']]
        rule['tests'] = [relative(p) for p in rule['tests']]
    unknown = [p for p in paths + tests if not any(under(p, x['cwd']) for x in projects)]
    global_reason = 'unowned changed/test path: ' + ', '.join(unknown) if unknown else None
    if '.claude/config.json' in paths or any(configuration_path(p) and
                                          not any(p == x['cwd'] + '/' + Path(p).name for x in projects)
                                          for p in paths):
        global_reason = 'shared dependency or validation configuration changed'
    if args.full:
        global_reason = 'explicit full regression requested'
    entries, skipped = [], []
    for project in projects:
        settings = project['settings']
        command, scope, reason = select_tests(root, project, paths, tests, global_reason, ownership)
        if command is None and scope:
            raise ValueError(f"test command missing: {project['type']}:{project['cwd']}")
        if command is None:
            skipped.append({'project': project['cwd'], 'reason': reason})
            continue
        for kind, cmd, selected, why in [('test', command, scope, reason),
                                         ('build', build_command(settings), ['build'], 'explicit test-free build')]:
            if not cmd:
                continue
            if kind == 'test' and args.rerun_tests:
                words = shlex.split(cmd)
                if (words and words[0] in ('./gradlew', 'gradlew', 'gradlew.bat') and
                        any(word.rsplit(':', 1)[-1] == 'test' for word in words[1:]) and
                        '--rerun-tasks' not in words):
                    cmd += ' --rerun-tasks'
            entry = {'project': f"{project['type']}:{project['cwd']}", 'type': project['type'],
                     'cwd': project['cwd'], 'kind': kind, 'command': cmd, 'scope': selected, 'reason': why}
            entry['id'] = digest({k: v for k, v in entry.items() if k != 'reason'})[:16]
            entries.append(entry)
    return {'version': 1, 'runId': args.run_id, 'root': str(root), 'fingerprint': fingerprint(root),
            'configPath': str(config_path), 'configHash': digest(config), 'base': args.base,
            'changed': paths, 'rerunTests': args.rerun_tests, 'entries': entries, 'skipped': skipped}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='action', required=True)
    planning = subs.add_parser('plan')
    planning.add_argument('--base', required=True)
    planning.add_argument('--run-id', required=True)
    planning.add_argument('--config', type=Path)
    planning.add_argument('--changed-file', type=Path)
    planning.add_argument('--tests-file', type=Path)
    planning.add_argument('--ownership-file', type=Path)
    planning.add_argument('--full', action='store_true')
    planning.add_argument('--rerun-tests', action='store_true')
    planning.add_argument('--cwd', required=True, type=Path)
    args = parser.parse_args()
    try:
        result = plan(args)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.stderr.buffer.write(f'test plan blocked: {exc}\n'.encode('utf-8'))
        return 1
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
