#!/usr/bin/env python3
"""Safely merge explicit setup choices into a project's GX config (.claude/config.json).

Objects merge recursively and keep keys the updates do not mention.
Arrays and other values are replaced as a whole, so send the complete array.
Replacing an existing object with a non-object value is rejected.
Without a config file the result starts from --template, or from the
updates alone when --template is omitted. Pass --updates - to read the
updates JSON from standard input.

With --missing-only, values already in the config are kept and only unset
paths are filled: a key that is absent, null, or an empty string (the
template's unset placeholder). Objects are still merged path by path;
existing arrays and other set values are left as they are.
"""
import argparse
import json
import os
from pathlib import Path
import tempfile
import sys


def reject_constant(value):
    raise ValueError(f'non-JSON number: {value}')


def load_object(text, source):
    value = json.loads(text, parse_constant=reject_constant)
    if not isinstance(value, dict):
        raise ValueError(f'JSON object required: {source}')
    return value


def read_object(path):
    return load_object(Path(path).read_text(encoding='utf-8-sig'), path)


def unset(value):
    return value is None or value == ''


def merge(base, updates, path='', missing_only=False):
    result = dict(base)
    for key, value in updates.items():
        name = f'{path}.{key}' if path else key
        if isinstance(result.get(key), dict):
            if not isinstance(value, dict):
                raise ValueError(f'object field cannot be replaced by a non-object: {name}')
            result[key] = merge(result[key], value, name, missing_only)
        elif not missing_only or unset(result.get(key)):
            result[key] = value
    return result


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def update_config(cwd, template, updates_file, missing_only=False):
    root = Path(cwd).resolve()
    if not root.is_dir():
        raise ValueError(f'project directory does not exist: {root}')
    config = root / '.claude/config.json'
    existing = config.is_file()
    if updates_file == '-':
        updates = load_object(sys.stdin.buffer.read().decode('utf-8-sig'), 'stdin')
    else:
        updates = read_object(updates_file)
    if existing:
        base = read_object(config)
    else:
        base = read_object(template) if template else {}
    merged = merge(base, updates, missing_only=missing_only)
    if not existing or canonical(base) != canonical(merged):
        rendered = json.dumps(merged, ensure_ascii=False, indent=2,
                              allow_nan=False) + '\n'
        # Validate serialization before touching the target directory.
        json.loads(rendered, parse_constant=reject_constant)
        config.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            fd, name = tempfile.mkstemp(prefix='.config-', suffix='.tmp', dir=config.parent)
            temporary = Path(name)
            with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
                stream.write(rendered)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, config)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    if canonical(read_object(config)) != canonical(merged):
        raise ValueError(f'config verification failed: {config}')
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--cwd', required=True, type=Path)
    parser.add_argument('--template', type=Path,
                        help='template used only when the project has no config file')
    parser.add_argument('--updates', required=True,
                        help='UTF-8 JSON object file, or - for standard input')
    parser.add_argument('--missing-only', action='store_true',
                        help='keep values already set; fill only absent, null or empty-string paths')
    args = parser.parse_args()
    try:
        config = update_config(args.cwd, args.template, args.updates, args.missing_only)
    except (OSError, UnicodeError, ValueError, TypeError, RecursionError) as exc:
        sys.stderr.buffer.write(f'config update failed: {exc}\n'.encode('utf-8'))
        return 1
    sys.stdout.buffer.write((str(config) + '\n').encode('utf-8'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
