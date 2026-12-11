"""Behavior checks for affected test selection and project detection."""
import json
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'scripts/gx-test-plan.py'


class TestExecutionContractTests(unittest.TestCase):
    def read(self, relative):
        return (ROOT / '.claude/skills' / relative).read_text(encoding='utf-8')

    def test_composite_hint_example_runs_once_from_repository_root(self):
        hints = self.read('gx-setup/references/project-type-hints.md')
        block = hints.split('## 복합 타입', 1)[1].split('```json', 1)[1].split('```', 1)[0]
        types = json.loads('{' + block.strip() + '}')
        spec = importlib.util.spec_from_file_location('test_plan_hint', HELPER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for name in ('build.gradle.kts', 'frontend/package.json'):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text('{}', encoding='utf-8')
            self.assertEqual([p['cwd'] for p in module.discover(root, types)], ['.'])


class SelectionEdgeTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('test_plan', HELPER)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def select(self, settings, changed):
        project = {'cwd': '.', 'settings': settings}
        return self.module.select_tests(self.root, project, changed, [], None, [])

    def test_empty_mapping_cannot_silently_skip_changed_code(self):
        command, scope, _ = self.select({'test': 'run-all', 'testSelection': {
            'mappings': [{'sources': ['src/A.java'], 'tests': []}]}}, ['src/A.java'])
        self.assertEqual((command, scope), ('run-all', ['*']))

    def test_unknown_java_template_falls_back_instead_of_leaving_placeholder(self):
        (self.root / 'ATest.java').write_text('class ATest {}', encoding='utf-8')
        command, scope, _ = self.select({'test': 'run-all',
            'focusedTest': 'custom --include={pattern}'}, ['ATest.java'])
        self.assertEqual((command, scope), ('run-all', ['*']))

    def test_builtin_related_runner_keeps_explicit_test_coverage(self):
        (self.root / 'package.json').write_text('{"scripts":{"test":"vitest"}}', encoding='utf-8')
        (self.root / 'A.test.js').write_text('test("A", () => {});', encoding='utf-8')
        command, scope, _ = self.select({'test': 'npm test'}, ['src/A.js', 'A.test.js'])
        self.assertEqual((command, scope), ('npm test', ['*']))

    def test_broad_source_mapping_preserves_changed_and_required_tests(self):
        (self.root / 'src').mkdir()
        for path in ('src/feature.test.js', 'src/smoke.test.js', 'required.test.js'):
            (self.root / path).write_text('test fixture', encoding='utf-8')
        settings = {'test': 'npm test', 'focusedTest': 'npm test -- {files}',
                    'testSelection': {'mappings': [
                        {'sources': ['src/**'], 'tests': ['src/smoke.test.js']}]}}
        command, scope, _ = self.module.select_tests(self.root,
            {'cwd': '.', 'settings': settings}, ['src/feature.test.js'],
            ['required.test.js'], None, [])
        self.assertEqual(scope, ['required.test.js', 'src/feature.test.js', 'src/smoke.test.js'])
        import shlex
        self.assertEqual(shlex.split(command), ['npm', 'test', '--',
            'required.test.js', 'src/feature.test.js', 'src/smoke.test.js'])

    def test_option_like_selected_test_remains_a_file_operand(self):
        import shlex
        filename = '--ignore=test_sensitive.py'
        (self.root / filename).write_text('def test_sensitive(): pass', encoding='utf-8')
        command, scope, _ = self.select({'test': 'pytest', 'focusedTest': 'pytest {files}',
            'testSelection': {'tests': ['-*']}}, [filename])
        self.assertEqual(scope, [filename])
        self.assertEqual(shlex.split(command), ['pytest', './--ignore=test_sensitive.py'])

    def test_external_test_symlinks_are_blocked_for_changed_required_and_mapped_tests(self):
        with tempfile.TemporaryDirectory() as external:
            target = Path(external) / 'outside.test.js'
            target.write_text('external test fixture', encoding='utf-8')
            try:
                (self.root / 'linked.test.js').symlink_to(target)
            except OSError as exc:
                self.skipTest(f'symlinks unavailable: {exc}')
            settings = {'test': 'all', 'focusedTest': 'runner {files}'}
            cases = [(['linked.test.js'], [], settings),
                     ([], ['linked.test.js'], settings),
                     (['src/a.js'], [], {**settings, 'testSelection': {'mappings': [
                         {'sources': ['src/a.js'], 'tests': ['linked.test.js']}]}})]
            for changed, required, config in cases:
                with self.subTest(changed=changed, required=required):
                    with self.assertRaisesRegex(ValueError, 'outside selected project'):
                        self.module.select_tests(self.root, {'cwd': '.', 'settings': config},
                                                 changed, required, None, [])

    def test_explicit_project_root_symlink_cannot_escape_repository(self):
        with tempfile.TemporaryDirectory() as external:
            target = Path(external)
            (target / 'package.json').write_text('{}', encoding='utf-8')
            try:
                (self.root / 'linked').symlink_to(target, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f'symlinks unavailable: {exc}')
            with self.assertRaisesRegex(ValueError, 'outside repository'):
                self.module.discover(self.root, {'node': {
                    'roots': ['linked'], 'detect': ['package.json'], 'test': 'npm test'}})

    def test_related_source_symlink_cannot_escape_selected_project(self):
        with tempfile.TemporaryDirectory() as external:
            target = Path(external) / 'source.js'
            target.write_text('external source fixture', encoding='utf-8')
            try:
                (self.root / 'source.js').symlink_to(target)
            except OSError as exc:
                self.skipTest(f'symlinks unavailable: {exc}')
            with self.assertRaisesRegex(ValueError, 'outside selected project'):
                self.select({'test': 'all', 'affectedTest': 'related {files}'}, ['source.js'])

    def test_changed_symlinks_are_checked_before_config_crosscutting_or_ignore(self):
        with tempfile.TemporaryDirectory() as external:
            target = Path(external) / 'external.js'
            target.write_text('external fixture', encoding='utf-8')
            try:
                for path in ('vite.config.js', 'source.js'):
                    (self.root / path).symlink_to(target)
            except OSError as exc:
                self.skipTest(f'symlinks unavailable: {exc}')
            for path, policy in [('vite.config.js', {}),
                                 ('source.js', {'crosscutting': ['source.js']}),
                                 ('source.js', {'ignore': ['source.js']})]:
                with self.subTest(path=path, policy=policy):
                    with self.assertRaisesRegex(ValueError, 'outside selected project'):
                        self.select({'test': 'all', 'testSelection': policy}, [path])

    def test_kotlin_mapping_uses_gradle_focused_selection(self):
        (self.root / 'LimitTest.kt').write_text('class LimitTest', encoding='utf-8')
        command, scope, _ = self.select({'test': './gradlew test',
            'focusedTest': './gradlew test --tests {pattern}',
            'testSelection': {'mappings': [
                {'sources': ['src/Limit.kt'], 'tests': ['LimitTest.kt']}]}
            }, ['src/Limit.kt'])
        self.assertEqual(scope, ['LimitTest.kt'])
        self.assertIn('--tests LimitTest', command)

    def test_explicit_independent_unaffected_project_is_not_executed(self):
        command, scope, reason = self.select({'test': 'run-all',
            'testSelection': {'independent': True}}, [])
        self.assertIsNone(command)
        self.assertEqual(scope, [])
        self.assertIn('independent', reason)

    def test_crosscutting_change_still_checks_independent_project(self):
        project = {'cwd': '.', 'settings': {'test': 'run-all',
                   'testSelection': {'independent': True}}}
        command, scope, _ = self.module.select_tests(self.root, project, [], [],
            'shared dependency changed', [])
        self.assertEqual((command, scope), ('run-all', ['*']))

    def test_typescript_configuration_forces_full_before_related_selection(self):
        command, scope, _ = self.select({'test': 'run-all',
            'affectedTest': 'related {files}'}, ['tsconfig.json', 'src/a.ts'])
        self.assertEqual((command, scope), ('run-all', ['*']))

    def test_changed_file_hint_cannot_hide_real_repository_changes(self):
        self.root.joinpath('package.json').write_text('{}', encoding='utf-8')
        self.root.joinpath('a.test.js').write_text('test a', encoding='utf-8')
        self.root.joinpath('b.test.js').write_text('test b', encoding='utf-8')
        config = self.root / 'settings.json'
        config.write_text(json.dumps({'projectTypes': {'node': {
            'detect': ['package.json'], 'test': 'run-all', 'focusedTest': 'run {files}',
            'testSelection': {'mappings': [
                {'sources': ['src/a.js'], 'tests': ['a.test.js']},
                {'sources': ['src/b.js'], 'tests': ['b.test.js']}]}}}}), encoding='utf-8')
        changes = self.root / 'changes.json'
        changes.write_text('["src/a.js"]', encoding='utf-8')
        args = type('Args', (), {'cwd': self.root, 'config': config, 'base': 'HEAD',
            'run_id': 'run-1', 'changed_file': changes, 'tests_file': None,
            'ownership_file': None, 'full': False, 'rerun_tests': False})()
        with mock.patch.object(self.module, 'changed_paths', return_value=['src/b.js']), \
             mock.patch.object(self.module, 'fingerprint', return_value='123:abcdef123456'):
            plan = self.module.plan(args)
        entry = next(item for item in plan['entries'] if item['kind'] == 'test')
        self.assertEqual(entry['scope'], ['a.test.js', 'b.test.js'])


class TestPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='gx tests 한글 ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        self.git('init', '-q', '-b', 'feat/test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')
        self.config = {'projectTypes': {'node': {
            'detect': ['package.json'], 'test': 'npm test', 'buildOnly': 'npm run build',
            'focusedTest': 'npm test -- {files}',
            'testSelection': {'mappings': [
                {'sources': ['src/login.js'], 'tests': ['tests/login.test.js']}]}}}}
        self.write('.claude/config.json', json.dumps(self.config))
        self.write('web/package.json', '{"scripts":{"test":"node --test"}}')
        self.write('web/src/login.js', 'export const login = true;')
        self.write('web/tests/login.test.js', 'test("login", () => {});')
        self.git('add', '-A')
        self.git('commit', '-qm', 'fixture')

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding='utf-8')
        return path

    def git(self, *args):
        return subprocess.run(['git', '-c', f'safe.directory={self.root.as_posix()}', *args],
                              cwd=self.root, env=self.env, check=True, capture_output=True).stdout

    def invoke(self, *args):
        return subprocess.run([sys.executable, str(HELPER), *args, '--cwd', str(self.root)],
                              env=self.env, capture_output=True, text=True, encoding='utf-8', errors='replace')

    def plan(self, changed, run='run-1'):
        paths = self.write('.dev/changed.json', json.dumps(changed))
        result = self.invoke('plan', '--base', 'HEAD', '--run-id', run, '--changed-file', str(paths))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def entries_for_tests(self, plan):
        return [entry for entry in plan['entries'] if entry['kind'] == 'test']

    def test_mapped_change_selects_related_tests(self):
        tests = self.entries_for_tests(self.plan(['web/src/login.js']))
        self.assertEqual(len(tests), 1)
        self.assertEqual(tests[0]['scope'], ['tests/login.test.js'])
        self.assertEqual(tests[0]['cwd'], 'web')
        self.assertNotEqual(tests[0]['command'], 'npm test')

    def test_unmapped_change_falls_back_without_ignoring_another_project(self):
        self.write('api/package.json', '{}')
        tests = self.entries_for_tests(self.plan(['web/src/login.js', 'api/src/unknown.js']))
        self.assertEqual({entry['cwd'] for entry in tests}, {'web', 'api'})
        self.assertEqual(next(e for e in tests if e['cwd'] == 'api')['scope'], ['*'])

    def test_root_dependency_change_runs_every_project(self):
        self.write('api/package.json', '{}')
        tests = self.entries_for_tests(self.plan(['package-lock.json']))
        self.assertEqual(len(tests), 2)
        self.assertTrue(all(e['scope'] == ['*'] for e in tests))

    def test_unowned_changed_symlink_cannot_hide_behind_global_fallback(self):
        with tempfile.TemporaryDirectory() as external:
            target = Path(external) / 'workspace.yaml'
            target.write_text('packages: [web]', encoding='utf-8')
            try:
                (self.root / 'pnpm-workspace.yaml').symlink_to(target)
            except OSError as exc:
                self.skipTest(f'symlinks unavailable: {exc}')
            result = self.invoke('plan', '--base', 'HEAD', '--run-id', 'run-1')
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn('outside repository', result.stderr)

    def test_explicit_full_request_overrides_mapped_selection(self):
        changed = self.write('.dev/changed.json', '["web/src/login.js"]')
        result = self.invoke('plan', '--base', 'HEAD', '--run-id', 'run-1',
                             '--changed-file', str(changed), '--full')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.entries_for_tests(json.loads(result.stdout))[0]['scope'], ['*'])

    def test_crosscutting_change_falls_back(self):
        self.config['projectTypes']['node']['testSelection']['crosscutting'] = ['src/shared/**']
        self.write('.claude/config.json', json.dumps(self.config))
        self.assertEqual(self.entries_for_tests(self.plan(['web/src/shared/auth.js']))[0]['scope'], ['*'])

    def test_approved_task_ownership_selects_focused_without_persistent_config_change(self):
        changed = self.write('.dev/changed.json', '["web/src/profile.js"]')
        owners = self.write('.dev/ownership.json', json.dumps([
            {'sources': ['web/src/profile.js'], 'tests': ['web/tests/login.test.js']}]))
        result = self.invoke('plan', '--base', 'HEAD', '--run-id', 'run-1',
                             '--changed-file', str(changed), '--ownership-file', str(owners))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.entries_for_tests(json.loads(result.stdout))[0]['scope'], ['tests/login.test.js'])

    def test_known_vitest_runner_uses_related_selection(self):
        self.write('web/package.json', '{"scripts":{"test":"vitest"}}')
        # The runner is part of the baseline; changing package.json itself requires full coverage.
        self.git('add', 'web/package.json')
        self.git('commit', '-qm', 'configure fixture runner')
        entry = self.entries_for_tests(self.plan(['web/src/unmapped.js']))[0]
        self.assertIn('related --run', entry['command'])
        self.assertEqual(entry['scope'], ['src/unmapped.js'])

    def test_deleted_mapped_test_forces_full_fallback(self):
        (self.root / 'web/tests/login.test.js').unlink()
        self.assertEqual(self.entries_for_tests(self.plan(['web/src/login.js']))[0]['scope'], ['*'])

    def test_gradle_build_is_explicitly_test_free(self):
        self.config['projectTypes']['java'] = {'detect': ['build.gradle'],
                                               'test': './gradlew test', 'build': './gradlew build'}
        self.write('.claude/config.json', json.dumps(self.config))
        self.write('api/build.gradle', '')
        builds = [e for e in self.plan(['api/src/A.java'])['entries'] if e['kind'] == 'build']
        self.assertIn('./gradlew build -x test testClasses', [e['command'] for e in builds])

    def test_gradle_cache_refresh_is_part_of_planned_test_command(self):
        self.config['projectTypes']['java'] = {'detect': ['build.gradle'],
                                               'test': './gradlew test', 'build': './gradlew build'}
        self.write('.claude/config.json', json.dumps(self.config))
        self.write('api/build.gradle', '')
        changed = self.write('.dev/changed.json', '["api/src/A.java"]')
        result = self.invoke('plan', '--base', 'HEAD', '--run-id', 'run-1',
                             '--changed-file', str(changed), '--rerun-tests')
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = self.entries_for_tests(json.loads(result.stdout))
        self.assertEqual(next(e for e in entries if e['cwd'] == 'api')['command'],
                         './gradlew test --rerun-tasks')
        self.assertEqual(next(e for e in entries if e['cwd'] == 'web')['command'], 'npm test')

    def test_unowned_change_and_missing_project_detection_fail_closed(self):
        tests = self.entries_for_tests(self.plan(['shared/auth.js']))
        self.assertTrue(all(e['scope'] == ['*'] for e in tests))
        (self.root / 'web/package.json').unlink()
        changed = self.write('.dev/changed.json', '["shared/auth.js"]')
        result = self.invoke('plan', '--base', 'HEAD', '--run-id', 'run-1', '--changed-file', str(changed))
        self.assertNotEqual(result.returncode, 0)

    def test_context_documents_do_not_widen_selection_but_stay_in_fingerprint(self):
        before = self.plan(['web/src/login.js'])
        self.write('context/auth/status.md', '| FR-1 | done |')
        after = self.plan(['web/src/login.js', 'context/auth/status.md'])
        self.assertNotIn('context/auth/status.md', after['changed'])
        self.assertEqual([e['scope'] for e in self.entries_for_tests(after)], [['tests/login.test.js']])
        # Same entry (command and scope) but a new tree fingerprint.
        self.assertEqual([e['id'] for e in before['entries']], [e['id'] for e in after['entries']])
        self.assertNotEqual(before['fingerprint'].split(':')[1], after['fingerprint'].split(':')[1])

    def test_context_code_files_still_select_tests(self):
        """L9: only gx-context Markdown is a selection-free document; code under context/ is a change."""
        plan = self.plan(['web/src/login.js', 'context/auth/status.md', 'context/tools/sync.js'])
        self.assertEqual(plan['changed'], ['context/tools/sync.js', 'web/src/login.js'])
        self.assertEqual([e['scope'] for e in self.entries_for_tests(plan)], [['*']])


class PathDetectTests(unittest.TestCase):
    """detect markers with '/' are repository-relative paths; the project runs in the marker directory."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location('test_plan', HELPER)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def write(self, name, value=''):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding='utf-8')

    def projects(self, types):
        return sorted((p['type'], p['cwd']) for p in self.module.discover(self.root, types))

    def test_single_path_marker_uses_its_directory_as_project_cwd(self):
        self.write('backend/build.gradle.kts')
        self.assertEqual(self.projects({'java-spring': {
            'detect': ['backend/build.gradle.kts'], 'test': './gradlew test'}}),
            [('java-spring', 'backend')])

    def test_multiple_path_marker_projects_are_all_detected(self):
        self.write('backend/build.gradle.kts')
        self.write('frontend/package.json', '{}')
        self.write('tools/frontend/package.json', '{}')
        self.assertEqual(self.projects({
            'java-spring': {'detect': ['backend/build.gradle.kts'], 'test': './gradlew test'},
            'node': {'detect': ['frontend/package.json'], 'test': 'pnpm test'}}),
            [('java-spring', 'backend'), ('node', 'frontend')])

    def test_name_and_double_star_markers_keep_matching_any_directory(self):
        self.write('package.json', '{}')
        self.write('web/package.json', '{}')
        for detect in (['package.json'], ['**/package.json']):
            with self.subTest(detect=detect):
                self.assertEqual(self.projects({'node': {'detect': detect, 'test': 'npm test'}}),
                                 [('node', '.'), ('node', 'web')])

    def test_explicit_root_runs_composite_command_from_repository_root(self):
        self.write('frontend/package.json', '{}')
        types = {'fullstack': {'roots': ['.'], 'detect': ['build.gradle.kts', 'frontend/package.json'],
                               'test': './gradlew test && pnpm --dir frontend test'}}
        self.assertEqual(self.projects(types), [('fullstack', '.')])
        types['fullstack']['roots'] = ['backend']
        self.write('backend/build.txt')
        with self.assertRaisesRegex(ValueError, 'not detected'):
            self.projects(types)

    # The real consumer layout: path markers with commands that cd into the same directory.
    KREB = {'java-spring': {'detect': ['backend/build.gradle.kts'],
                            'build': 'cd backend && ./gradlew build', 'test': 'cd backend && ./gradlew test',
                            'focusedTest': 'cd backend && ./gradlew test --tests {pattern}'},
            'node': {'detect': ['frontend/package.json'], 'build': 'cd frontend && pnpm build',
                     'test': 'cd frontend && pnpm test && pnpm lint',
                     'focusedTest': 'cd frontend && pnpm vitest run {files}'}}

    def kreb_fixture(self):
        self.write('backend/build.gradle.kts')
        self.write('backend/src/test/kotlin/LoginTest.kt', 'class LoginTest')
        self.write('frontend/package.json', '{"scripts":{"test":"vitest run"}}')
        self.write('frontend/src/cart.test.ts', 'test("cart", () => {})')

    def test_kreb_config_is_detected_in_each_marker_directory(self):
        self.kreb_fixture()
        self.assertEqual(self.projects(self.KREB), [('java-spring', 'backend'), ('node', 'frontend')])

    def test_kreb_plan_runs_stripped_commands_in_each_project_directory(self):
        self.kreb_fixture()
        types = json.loads(json.dumps(self.KREB))
        self.write('.claude/config.json', json.dumps({'projectTypes': types}))
        args = type('Args', (), {'cwd': self.root, 'config': None, 'base': 'HEAD', 'run_id': 'run-1',
                                 'changed_file': None, 'tests_file': None, 'ownership_file': None,
                                 'full': False, 'rerun_tests': False})()
        changed = ['backend/src/main/kotlin/Login.kt', 'context/auth/status.md']
        with mock.patch.object(self.module, 'changed_paths', return_value=changed), \
             mock.patch.object(self.module, 'fingerprint', return_value='123:abcdef123456'):
            # The frontend build is custom; the existing explicit test-free build rule still applies.
            with self.assertRaisesRegex(ValueError, 'buildOnly required'):
                self.module.plan(args)
            types['node']['buildOnly'] = 'cd frontend && pnpm build'
            self.write('.claude/config.json', json.dumps({'projectTypes': types}))
            plan = self.module.plan(args)
        commands = {(e['cwd'], e['kind']): e['command'] for e in plan['entries']}
        self.assertEqual(commands, {('backend', 'test'): './gradlew test',
                                    ('backend', 'build'): './gradlew build -x test testClasses',
                                    ('frontend', 'test'): 'pnpm test && pnpm lint',
                                    ('frontend', 'build'): 'pnpm build'})

    def test_same_directory_cd_forms_are_dropped_and_other_targets_are_configuration_errors(self):
        self.write('backend/build.gradle.kts')
        for command in ('cd backend && ./gradlew test', 'cd ./backend && ./gradlew test',
                        'cd "backend" && ./gradlew test', "cd 'backend/' && ./gradlew test"):
            with self.subTest(command=command):
                self.assertEqual(self.module.project_commands('backend', {'test': command})['test'],
                                 './gradlew test')
        for command in ('cd ../shared && ./gradlew test', 'cd api && ./gradlew test', 'cd backend; ./gradlew test'):
            with self.subTest(command=command):
                with self.assertRaisesRegex(ValueError, 'leaves project directory'):
                    self.module.project_commands('backend', {'test': command})
        root = {'test': 'cd backend && ./gradlew test'}
        self.assertEqual(self.module.project_commands('.', root), root)


if __name__ == '__main__':
    unittest.main()
