#!/usr/bin/env python3
"""검증 전후 SVN 작업 사본의 리비전·변경 상태·내용을 대조한다."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


def svn(root, *args):
    proc = subprocess.run(['svn', *args], cwd=root, capture_output=True, check=True, timeout=90)
    return ET.fromstring(proc.stdout)


def fingerprint(root):
    entry = svn(root, 'info', '--xml', '--', '.').find('entry')
    if entry is None or Path(entry.findtext('wc-info/wcroot-abspath', '')).resolve() != root:
        raise ValueError('SVN 작업 사본 루트가 필요합니다')
    result = hashlib.sha256()

    def record(*parts):
        result.update(json.dumps(parts, ensure_ascii=True, separators=(',', ':')).encode('ascii') + b'\n')

    def content(path):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            record(relative, 'link', os.readlink(path))
        elif path.is_dir():
            record(relative, 'directory')
            for child in sorted(path.iterdir()):
                if child.name != '.svn':
                    content(child)
        elif path.is_file():
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(chunk)
            record(relative, 'file', digest.hexdigest())
        else:
            raise ValueError(f'변경 파일을 읽을 수 없습니다: {relative}')

    record(entry.findtext('repository/uuid'), entry.findtext('url'))
    status = svn(root, 'status', '--xml', '--verbose', '--ignore-externals', '--', '.')
    for item in sorted(status.findall('.//entry'), key=lambda node: node.attrib['path']):
        path = root / item.attrib['path']
        rel = path.relative_to(root)
        if rel.parts[:1] == ('.dev',):
            continue
        wc = item.find('wc-status')
        kind = wc.attrib['item']
        if kind == 'external' and path.is_dir() and not path.is_symlink():
            record(rel.as_posix(), 'external', fingerprint(path))
            continue
        if (kind in ('external', 'conflicted', 'obstructed', 'incomplete') or
                wc.get('tree-conflicted') == 'true' or wc.get('props') == 'conflicted'):
            raise ValueError(f'별도 검증이 필요한 SVN 경로: {rel} ({kind})')
        record(rel.as_posix(), sorted(wc.attrib.items()))
        target = str(rel) + '@'
        if wc.get('switched') == 'true' or wc.get('copied') == 'true':
            info = svn(root, 'info', '--xml', '--', target).find('entry')
            record(info.findtext('url'), info.findtext('wc-info/copy-from-url'), info.findtext('wc-info/copy-from-rev'))
        if kind in ('unversioned', 'modified', 'added', 'replaced'):
            # SVN은 새 디렉터리의 자식을 열거하지 않는다. 버전 관리 중인 디렉터리는 자식 행이 따로 있다.
            if kind == 'unversioned' or path.is_symlink() or not path.is_dir():
                content(path)
        if wc.get('props') == 'modified':
            props = svn(root, 'proplist', '--verbose', '--xml', '--', target)
            record(sorted(((p.attrib, p.text or '') for p in props.findall('.//property')),
                          key=lambda prop: prop[0]['name']))
    return 'svn-sha256:' + result.hexdigest()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cwd', type=Path, required=True)
    try:
        print(fingerprint(parser.parse_args().cwd.resolve()))
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
