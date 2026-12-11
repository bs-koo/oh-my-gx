#!/usr/bin/env python3
"""Render validated GX visualization IR as Korean self-contained HTML."""

from __future__ import annotations

import argparse
import hashlib
import html
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


BACKENDS = {"mermaid", "static"}
STATUS_LABELS = {
    "planned": "계획됨",
    "in_progress": "진행 중",
    "review": "검토 중",
    "verified": "검증됨",
    "blocked": "차단됨",
    "unknown": "확인 필요",
}
EVIDENCE_LABELS = {
    "artifact": "산출물 근거",
    "code": "코드 근거",
    "test": "테스트 근거",
    "command": "명령 근거",
    "design": "설계 근거",
    "inferred": "추정",
}
# 이번 변경 표시(설계서 §5.8.2). 노드 배지·Mermaid 라벨·관계 표·인덱스가 같은 단어를 쓴다.
CHANGE_LABELS = {"added": "신규", "changed": "변경"}
TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
TEMPLATE_TOKEN = re.compile(r"\{\{(TITLE|SUMMARY|CSS|MERMAID_SECTION|STATIC_CONTENT)\}\}")


def _viewer_module():
    spec = importlib.util.spec_from_file_location("gx_viewer_shell", Path(__file__).with_name("viewer_shell.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _validator_module():
    validator_path = Path(__file__).with_name("validate_ir.py")
    spec = importlib.util.spec_from_file_location("gx_visualize_validate_ir", validator_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"IR 검증기를 불러올 수 없습니다: {validator_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _escape(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _load_ir(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _sorted_nodes(ir: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(ir["nodes"], key=lambda node: node["id"])


def _sorted_edges(ir: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(ir["edges"], key=lambda edge: edge["id"])


def _status_badge(status: str) -> str:
    label = STATUS_LABELS.get(status, STATUS_LABELS["unknown"])
    return f'<span class="status status-{_escape(status)}">{_escape(label)}</span>'


def _change_badge(change: Any) -> str:
    label = CHANGE_LABELS.get(change) if isinstance(change, str) else None
    if label is None:
        return ""
    return f'<span class="change change-{_escape(change)}">{_escape(label)}</span>'


def _legend(nodes: list[dict[str, Any]], suppress_unknown_status: bool) -> str:
    # service 뷰는 코드 스캐너가 상태를 알아낼 방법이 없어 모든 노드가 구조적으로
    # unknown이다 - 그 뷰에서만 범례에서 뺀다. trace·progress·impact·sequence는
    # 사람이 상태를 채우는 뷰라 unknown이 "아직 확인 안 됨"이라는 신호이므로 그대로
    # 보여준다(suppress_unknown_status=False). 아무것도 쓰이지 않으면 범례 자체가
    # 의미 없으므로 섹션을 만들지 않는다.
    used = {node["status"] for node in nodes}
    if suppress_unknown_status:
        used = used - {"unknown"}
    if not used:
        return ""
    items = "".join(
        f'<li>{_status_badge(status)}</li>'
        for status in ("planned", "in_progress", "review", "verified", "blocked", "unknown")
        if status in used
    )
    return f'<section aria-labelledby="legend-title"><h2 id="legend-title">범례</h2><ul class="legend-list">{items}</ul></section>'


def _node_list(nodes: list[dict[str, Any]], suppress_unknown_status: bool) -> str:
    cards = []
    for node in nodes:
        technical = node.get("technical_label")
        # technical_label이 label과 같으면(예: 테이블 노드는 둘 다 테이블명) 같은
        # 이름을 두 번 찍는 대신 한 번만 보여준다.
        technical_html = (
            f'<p class="technical-label"><span class="sr-only">기술 식별자: </span><code>{_escape(technical)}</code></p>'
            if technical is not None and technical != node["label"]
            else ""
        )
        # service 뷰에서만 unknown 배지를 찍지 않는다 - 코드 스캐너는 상태를 알 수
        # 없어 그 뷰의 모든 노드가 unknown이고, 그걸 다 찍으면 정보가 아니라 잡음이
        # 된다. 다른 뷰는 사람이 채운 unknown이 "확인 필요" 신호이므로 그대로 보여준다.
        hide_status = suppress_unknown_status and node["status"] == "unknown"
        status_html = "" if hide_status else _status_badge(node["status"])
        cards.append(
            '<li><article class="node-card">'
            f'<span class="node-id">{_escape(node["id"])}</span> '
            f'{_change_badge(node.get("change"))}{status_html}'
            f'<h3>{_escape(node["label"])}</h3>'
            f'<p>유형: {_escape(node["kind"])}</p>{technical_html}'
            '</article></li>'
        )
    return '<section aria-labelledby="nodes-title"><h2 id="nodes-title">노드 목록</h2><ul class="node-list">' + "".join(cards) + "</ul></section>"


def _relationship_table(edges: list[dict[str, Any]], nodes=None) -> str:
    viewer = _viewer_module()
    lookup = {node["id"]: node for node in (nodes or [])}
    def name(node_id):
        return viewer.node_link(lookup[node_id]) if node_id in lookup else _escape(node_id)
    rows = "".join(
        "<tr>"
        f'<td><details><summary>내부 ID</summary><code>{_escape(edge["id"])}</code></details></td>'
        f'<td>{name(edge["source"])}</td>'
        f'<td>{_escape(viewer.RELATIONS.get(edge["relation"], edge["relation"]))}</td>'
        f'<td>{name(edge["target"])}</td>'
        f'<td>{_escape(CHANGE_LABELS.get(edge.get("change"), ""))}</td>'
        "</tr>"
        for edge in edges
    )
    if not rows:
        rows = '<tr><td colspan="5">표시할 관계가 없습니다.</td></tr>'
    return (
        '<section aria-labelledby="relations-title"><h2 id="relations-title">관계</h2>'
        '<div class="table-wrap"><table><thead><tr><th>관계 ID</th><th>출발</th><th>관계</th><th>도착</th><th>이번 변경</th>'
        f'</tr></thead><tbody>{rows}</tbody></table></div></section>'
    )


def _evidence_cards(nodes: list[dict[str, Any]]) -> str:
    cards = []
    for node in nodes:
        for evidence in sorted(
            node.get("evidence", []),
            key=lambda item: (item.get("kind", ""), item.get("file", ""), item.get("line", 0)),
        ):
            kind = evidence["kind"]
            if kind == "inferred":
                detail = "파일 위치 없이 추정으로 명시된 근거입니다."
            elif "locator" in evidence:
                locator = evidence["locator"]
                if locator["type"] == "xlsx":
                    location = f'{_escape(locator["sheet"])}!{_escape(locator["cell"])}'
                else:
                    location = f'{int(locator["page"])}페이지'
                detail = f'<code>{_escape(evidence["file"])}</code> · {location}'
            else:
                detail = f'<code>{_escape(evidence["file"])}</code> · {int(evidence["line"])}행'
            cards.append(
                '<li class="evidence-card">'
                f'<p><strong>{_escape(node["id"])}</strong> — {_escape(EVIDENCE_LABELS.get(kind, kind))}</p>'
                f'<p>{detail}</p></li>'
            )
    if not cards:
        cards.append('<li class="evidence-card">등록된 근거가 없습니다.</li>')
    return '<section aria-labelledby="evidence-title"><h2 id="evidence-title">근거</h2><ul class="evidence-list">' + "".join(cards) + "</ul></section>"


def _mermaid_source(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]], suppress_unknown_status: bool
) -> str:
    viewer = _viewer_module()
    aliases = {node["id"]: f"n{index}" for index, node in enumerate(nodes)}
    lines = ["flowchart LR"]
    for node in nodes:
        # 노드 ID는 넣지 않는다 - 노드 목록 카드에 이미 있고, 여기 넣으면 라벨이 긴
        # 기술 ID로 시작해 실제 이름을 가린다(버그 B, 2026-09-21 컨트롤러가 reb.html에서
        # 발견: "gx-api-webframework-public-src-main-java-..."가 라벨 맨 앞에 왔다).
        change_label = CHANGE_LABELS.get(node.get("change"))
        label_parts = [f"[{change_label}]"] if change_label else []
        label_parts.append(node["label"])
        technical = node.get("technical_label")
        if technical is not None and technical != node["label"]:
            label_parts.append(technical)
        # service 뷰에서만 unknown 상태를 라벨에서 뺀다 - _node_list()와 같은 기준.
        if not (suppress_unknown_status and node["status"] == "unknown"):
            label_parts.append(STATUS_LABELS[node["status"]])
        label = "#10;".join(_mermaid_text(part) for part in label_parts)
        lines.append(f'  {aliases[node["id"]]}["{label}"]')
    for edge in edges:
        relation = _mermaid_text(viewer.RELATIONS.get(edge["relation"], edge["relation"]))
        lines.append(f'  {aliases[edge["source"]]} -->|{relation}| {aliases[edge["target"]]}')
    # 계층색은 변경 강조와 별개다. 변경 클래스는 아래에서 나중에 적용한다.
    colors = {"screen": ("#e1edf2", "#254c60"), "api": ("#dceaff", "#183b76"), "service": ("#d8f0e7", "#164d3a"), "repository": ("#f2e5ff", "#55316e"), "table": ("#fff0ce", "#64450a")}
    for kind, (fill, ink) in colors.items():
        members = [aliases[node["id"]] for node in nodes if node.get("kind") == kind]
        if members:
            lines.append(f"  classDef gx{kind} fill:{fill},stroke:{ink},color:{ink}")
            lines.append(f"  class {','.join(members)} gx{kind}")
    # 이번 변경 표시 - 채움색은 classDef, 새 관계는 linkStyle 순번으로 굵게 한다. 줄 끝에
    # `;`를 붙이지 않는다: `#15803d;` 같은 꼴은 Mermaid가 엔티티로 해석한다.
    added = [aliases[node["id"]] for node in nodes if node.get("change") == "added"]
    changed = [aliases[node["id"]] for node in nodes if node.get("change") == "changed"]
    if added:
        lines.append("  classDef gxAdded fill:#dcfce7,stroke:#15803d,stroke-width:3px,color:#14532d")
        lines.append(f"  class {','.join(added)} gxAdded")
    if changed:
        lines.append("  classDef gxChanged fill:#fef3c7,stroke:#b45309,stroke-width:3px,color:#78350f")
        lines.append(f"  class {','.join(changed)} gxChanged")
    for index, edge in enumerate(edges):
        if edge.get("change") == "added":
            lines.append(f"  linkStyle {index} stroke:#15803d,stroke-width:3px")
    return "\n".join(lines)


# Mermaid의 flowchart 문법을 깨뜨릴 수 있는 문자만 인코딩한다: `"`(따옴표 라벨을 조기
# 종료), `#`·`;`(Mermaid 자신의 십진 엔티티 문법), `|`(파이프로 구분되는 엣지 라벨의
# 끝), 줄바꿈(각 statement가 한 줄이어야 한다). 그 외 ASCII·한글은 원문 그대로 남긴다
# - 예전에는 모든 문자를 `#{ord};`로 인코딩해 "g" 하나까지 "#103;"가 되었고, 화면에는
# "#103;#120;..." 같은 읽을 수 없는 문자열이 떴다(버그 A, 2026-09-21 컨트롤러가
# reb.html에서 발견).
_MERMAID_UNSAFE_CHARS = frozenset('"#;|\n\r')


def _mermaid_text(value: Any) -> str:
    """Encode only the characters Mermaid's flowchart grammar cannot take literally."""
    return "".join(
        f"#{ord(character)};" if character in _MERMAID_UNSAFE_CHARS else character
        for character in str(value)
    )


_NO_DIAGRAM_NOTE = (
    '다이어그램은 생성되지 않았습니다. 아래는 같은 IR의 노드 목록과 관계 표입니다.'
    ' 그림을 보려면 Archify가 필요합니다: npx -y skills add tt-a1i/archify -g'
)


def _mermaid_section(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    mermaid_asset_href: str | None,
    suppress_unknown_status: bool,
) -> str:
    source = _escape(_mermaid_source(nodes, edges, suppress_unknown_status))
    node_anchors = json.dumps([_viewer_module().anchor(node["id"]) for node in nodes], ensure_ascii=True).replace("<", "\\u003c")
    if mermaid_asset_href is None:
        # assets/mermaid.min.js를 확보하지 못했거나 시도하지 않은 호출 - 지금까지처럼
        # 소스만 보여주고 그림이 없다는 사실을 알린다. 없는데 있는 척하지 않는다.
        return (
            '<section aria-labelledby="mermaid-title"><h2 id="mermaid-title">Mermaid 다이어그램 소스</h2>'
            f'<p class="fallback-note">{_NO_DIAGRAM_NOTE}</p>'
            f'<pre class="mermaid-source"><code>{source}</code></pre></section>'
        )
    # 브라우저에서 실제로 그림을 렌더한다(사용자 요청 2, 2026-09-21) - 소스는 사라지지
    # 않고 <details>로 접어 확인용으로 남긴다.
    return (
        '<section aria-labelledby="mermaid-title"><h2 id="mermaid-title">아키텍처 다이어그램</h2>'
        '<p>그림은 가로·세로로 스크롤할 수 있습니다. 아래 구성 요소 목록에서 관계와 근거를 확인하세요.</p>'
        '<div class="gx-diagram-tools"><button type="button" data-gx-zoom="0.25">확대</button><button type="button" data-gx-zoom="-0.25">축소</button><button type="button" data-gx-zoom="reset">기본 크기</button><span data-gx-scale>100%</span><a href="#gx-explorer">목록으로 보기</a></div>'
        '<p class="gx-diagram-error" role="status" hidden>그림을 표시하지 못했습니다. 아래 구성 요소·관계 목록과 Mermaid 소스를 확인하세요.</p>'
        f'<div class="gx-diagram-scroll" tabindex="0" aria-label="스크롤 가능한 아키텍처 그림"><pre class="mermaid">{source}</pre></div>'
        f'<script src="{_escape(mermaid_asset_href)}"></script>'
        '<script>(async()=>{try{if(!window.mermaid)throw Error("missing asset");mermaid.initialize({startOnLoad:false,securityLevel:"strict"});await mermaid.run({querySelector:".mermaid"});document.querySelectorAll(".mermaid svg").forEach(s=>{const w=Number(s.getAttribute("viewBox")?.split(/\\s+/)[2])||640;s.style.width=Math.max(640,w)+"px"});'
        f'const anchors={node_anchors};'
        'document.querySelectorAll(".mermaid .node[id]").forEach(n=>{const m=n.id.match(/^flowchart-n(\\d+)-/);if(!m||!anchors[Number(m[1])])return;const go=()=>{location.hash=encodeURIComponent(anchors[Number(m[1])])};n.setAttribute("tabindex","0");n.setAttribute("role","link");n.setAttribute("aria-label",n.textContent+" 근거 보기");n.style.cursor="pointer";n.addEventListener("click",go);n.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();go()}})})'
        '}catch(_){document.querySelector(".gx-diagram-error").hidden=false;document.querySelector(".gx-diagram-scroll").hidden=true}})();</script>'
        '<noscript><p>JavaScript가 꺼져 있습니다. 아래 구성 요소와 관계 목록을 이용하세요.</p></noscript>'
        '<details><summary>Mermaid 소스 보기</summary>'
        f'<pre class="mermaid-source"><code>{source}</code></pre></details>'
        '</section>'
    )


def _no_diagram_section() -> str:
    # static 백엔드는 Mermaid 소스조차 없다 - 그림 부재 문구가 _mermaid_section() 안에만
    # 있으면 --backend static HTML에는 0건이 된다(설계서 §5.5.2는 두 폴백 모두에서 그림
    # 부재 명시를 요구한다, 2026-09-18 최종 리뷰 M4).
    return f'<p class="fallback-note">{_NO_DIAGRAM_NOTE}</p>'


def _render_document(ir: dict[str, Any], backend: str, mermaid_asset_href: str | None = None, project_root=None) -> str:
    nodes = _sorted_nodes(ir)
    edges = _sorted_edges(ir)
    template = (TEMPLATE_DIR / "fallback.html").read_text(encoding="utf-8")
    css = (TEMPLATE_DIR / "fallback.css").read_text(encoding="utf-8")
    # service 뷰는 코드 스캐너가 상태를 알아낼 방법이 없어 모든 노드가 구조적으로
    # unknown이다 - 그 뷰에서만 unknown 배지·범례 항목을 숨긴다. trace·progress·
    # impact·sequence는 사람이 상태를 채우는 뷰라 unknown이 "확인 필요"라는 실행
    # 가능한 신호이므로 그대로 보여준다(2026-09-21 리뷰 판정 AH).
    suppress_unknown_status = ir.get("view") == "service"
    viewer = _viewer_module()
    static_content = '<div class="gx-viewer">' + "\n".join((
        viewer.reading_guide(ir),
        _legend(nodes, suppress_unknown_status),
        viewer.diagnostics(ir, project_root),
        viewer.explorer(ir, project_root),
        _relationship_table(edges, nodes),
    )) + '</div>'
    mermaid_section = (
        _mermaid_section(nodes, edges, mermaid_asset_href, suppress_unknown_status)
        if backend == "mermaid" else _no_diagram_section()
    )
    feature = viewer.feature_explorer(ir, project_root)
    if feature:
        mermaid_section = feature + viewer.full_map(mermaid_section)
        static_content = viewer.full_evidence(static_content)
    static_content += viewer.scripts()
    summary = f'노드 {len(nodes)}개와 관계 {len(edges)}개 · {"Mermaid + 정적 폴백" if backend == "mermaid" else "정적 HTML"}'
    replacements = {
        "TITLE": _escape(ir["title"]),
        "SUMMARY": _escape(summary),
        "CSS": css.rstrip(),
        "MERMAID_SECTION": mermaid_section,
        "STATIC_CONTENT": static_content,
    }
    document = TEMPLATE_TOKEN.sub(lambda match: replacements[match.group(1)], template)
    document = document.replace('<head>', '<head>' + viewer.theme_bootstrap() + viewer.styles(), 1)
    return inject_banner(document, viewer.navigation(ir))


_BODY_TAG_RE = re.compile(r"<body[^>]*>", re.IGNORECASE)


def _short_head(project_root: Path | str | None) -> str | None:
    if project_root is None:
        return None
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(project_root), capture_output=True, text=True, shell=False, check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    sha = result.stdout.strip()
    return sha or None


def change_banner_html(ir: dict[str, Any]) -> str:
    """`meta.changes`가 켜진 IR에 '이번 변경' 배너를 만든다. `meta.changes`가 아예 없으면
    (= `--changed-since` 없이 실행) 빈 문자열.

    Archify가 만든 HTML에도 같은 배너를 넣으므로(render_archify) fallback.css에 기대지 않고
    인라인 스타일만 쓴다. 변경이 없는 도메인에도 배너를 넣는다 - 표시 기능이 켜져 있었다는
    사실이 보여야 '표시 없음'을 '변경 없음'으로 읽을 수 있다(설계서 §5.8.2). 표시를
    생략한 실행(`available: False`)도 중립색 배너로 알린다 - 인덱스를 거치지 않고 도메인
    페이지를 연 사람이 '표시 없음'을 '변경 없음'으로 읽지 않게 한다(2026-09-28 최종 리뷰 M3).
    """
    meta = ir.get("meta")
    changes = meta.get("changes") if isinstance(meta, dict) else None
    if not isinstance(changes, dict):
        return ""
    if not changes.get("available"):
        reason = changes.get("reason") or "이유가 기록되지 않았습니다"
        text = f"이번 변경 표시를 생략했습니다 — {reason}"
        colors = "background:#f1f5f9;color:#334155;"
    else:
        nodes = ir.get("nodes", [])
        added = sum(1 for node in nodes if node.get("change") == "added")
        changed = sum(1 for node in nodes if node.get("change") == "changed")
        removed = changes.get("removed", [])
        removed_edges = changes.get("removed_edges", [])
        removed_count = len(removed) if isinstance(removed, list) else int(removed or 0)
        removed_edge_count = len(removed_edges) if isinstance(removed_edges, list) else int(removed_edges or 0)
        base = f'{changes.get("base_ref", "")} ({changes.get("base_commit", "")})'
        if added or changed or removed_count or removed_edge_count:
            text = f"이번 변경 — 기준 {base} 이후 신규 {added}개 · 변경 {changed}개 · 삭제 {removed_count}개 · 삭제된 관계 {removed_edge_count}개. 그림의 [신규]·[변경] 표시와 굵은 선을 확인하세요."
            if isinstance(removed, list) and removed:
                text += ' 삭제 항목: ' + ', '.join(str(item.get('label', item.get('id', ''))) if isinstance(item, dict) else str(item) for item in removed)
            colors = "background:#dcfce7;color:#14532d;"
        else:
            text = f"이번 변경 — 기준 {base} 이후 이 도메인에는 구조 변경이 없습니다. 메서드 본문 등 내부 구현의 변경은 이 구조 비교에 포함되지 않습니다."
            colors = "background:#f1f5f9;color:#334155;"
    return (
        f'<p class="change-banner" role="note" style="margin:0;padding:10px 16px;{colors}'
        f'font:600 14px/1.5 system-ui,sans-serif;">{_escape(text)}</p>'
    )


def inject_banner(document: str, banner_html: str) -> str:
    """Insert `banner_html` right after the opening `<body>` tag of `document`.

    render()와 render_archify.render_archify()가 이 함수를 공유해 폴백 산출물과 Archify
    산출물 양쪽에 같은 방식으로 배너를 붙인다 - 렌더러마다 다른 HTML 구조에 각자 배너
    절차를 만들지 않는다.
    """
    match = _BODY_TAG_RE.search(document)
    if match is None:
        return document
    return document[: match.end()] + banner_html + document[match.end() :]


def _input_view(ir_path: Path, allowed_views: set[str]) -> str:
    """Return a valid input view when readable, otherwise the stable default."""
    try:
        payload = _load_ir(ir_path)
    except (OSError, UnicodeError, json.JSONDecodeError):
        return "trace"
    if isinstance(payload, dict) and payload.get("view") in allowed_views:
        return payload["view"]
    return "trace"


def render(
    ir_path: Path | str,
    output_dir: Path | str,
    backend: str,
    project_root: Path | str | None = None,
    output_name: str | None = None,
    html_dir: Path | str | None = None,
    mermaid_asset_href: str | None = None,
) -> dict[str, str]:
    """Validate and render an IR document, returning stable artifact paths.

    `output_name`, when given, replaces the view-derived filename stem (`{view}.html`,
    `{view}.receipt.json`) with `{output_name}.*` — see render_archify.render_archify()
    for why (shared `output_dir`, several documents of the same `view`). Omit it to keep
    the existing `{view}.*` behavior.

    IR에 `meta.changes`가 켜져 있으면 '이번 변경' 배너(change_banner_html)를 `<body>` 바로
    뒤에 넣는다. 인자가 아니라 IR 데이터가 배너를 정한다 - build_map.py가 변경 표시를
    요청한 실행에서만 meta.changes를 채운다.

    `html_dir`, when given, writes `{stem}.html` there instead of `output_dir` while
    `.receipt.json` stays in `output_dir` — `service` 맵(build_map.py)은 이걸로 `${MAP_DIR}/domains/`와
    `${MAP_DIR}/receipts/`를 분리한다(2026-09-21 사용자 리뷰: 32개 파일이 평평하게 쌓여
    "뭐가 뭔지 모르겠다"는 지적). 생략하면 `output_dir`과 같아 기존 평평한 구조 그대로다.

    `mermaid_asset_href`, when given, renders an actual `<pre class="mermaid">` diagram
    that loads Mermaid from this href (`service` 맵의 도메인들이 공유하는
    `${MAP_DIR}/assets/mermaid.min.js`) instead of showing only the Mermaid source text.
    생략하면(기본값) 지금까지처럼 소스만 보여준다 - 자산을 못 구했을 때도 이 경로를
    그대로 쓴다.
    """
    if backend not in BACKENDS:
        raise ValueError(f"backend must be one of: {', '.join(sorted(BACKENDS))}")

    ir_path = Path(ir_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    html_dir = Path(html_dir) if html_dir is not None else output_dir
    html_dir.mkdir(parents=True, exist_ok=True)
    validator = _validator_module()
    receipt = validator.validate(ir_path, project_root=project_root)
    view = _input_view(ir_path, validator.VIEWS)
    stem = output_name if output_name is not None else view
    if receipt["status"] == "valid":
        ir = _load_ir(ir_path)
    receipt_path = output_dir / f"{stem}.receipt.json"
    # 실제 로컬 자산이 있을 때만 diagram으로 기록한다. URL 문자열만으로 성공을 추정하지 않는다.
    asset = (html_dir / mermaid_asset_href).resolve() if mermaid_asset_href else None
    asset_available = bool(asset and asset.is_file() and asset.stat().st_size > 0)
    actual_href = mermaid_asset_href if asset_available else None
    receipt_payload = {**receipt, "backend": backend, "capability": "failed" if receipt["status"] != "valid" else "diagram" if backend == "mermaid" and asset_available else "table", "diagram_runtime": "browser" if backend == "mermaid" and asset_available else None}
    receipt_path.write_text(
        json.dumps(receipt_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    if receipt["status"] != "valid":
        (html_dir / f"{stem}.html").unlink(missing_ok=True)
        raise ValueError("IR 검증 실패: " + "; ".join(receipt["errors"]))

    document = _render_document(ir, backend, mermaid_asset_href=actual_href, project_root=project_root)
    banner = change_banner_html(ir)
    if banner:
        document = inject_banner(document, banner)
    html_path = html_dir / f"{stem}.html"
    html_path.write_text(document, encoding="utf-8")
    return {"html_path": str(html_path), "backend": backend, "receipt_path": str(receipt_path)}


_MERMAID_ASSET_NAME = "mermaid.min.js"
# 버전을 고정하고 받은 파일을 SHA-384로 대조한다. 고정하지 않으면 CDN이 주는 최신 11.x를
# 검증 없이 브라우저에서 실행하게 된다. 버전을 올릴 때는 새 파일의 SHA-384를 함께 바꾼다.
_MERMAID_ASSET_URL = "https://cdn.jsdelivr.net/npm/mermaid@11.17.2/dist/mermaid.min.js"
_MERMAID_ASSET_SHA384 = (
    "10e5c1166737831e666febe7d2f3efbc6a80093a090f6e2185a717e58c7ef0d51442b1c895efd08b9060f68df32b05b6"
)


def _mermaid_asset_ok(path: Path) -> bool:
    """고정 버전과 같은 파일인지 확인한다. 잘린 다운로드·오류 페이지·다른 버전은 거부한다."""
    try:
        return hashlib.sha384(path.read_bytes()).hexdigest() == _MERMAID_ASSET_SHA384
    except OSError:
        return False


def ensure_mermaid_asset(assets_dir: Path | str) -> dict[str, Any]:
    """폴백 도메인들이 공유하는 `mermaid.min.js`를 `assets_dir`에 1회 확보한다.

    이미 받아 둔 자산이 고정 버전과 같으면 재다운로드하지 않고(여러 도메인이 같은
    assets_dir를 공유), 아니면 curl로 1회 내려받아 SHA-384를 대조한다. 실패해도 예외를
    던지지 않고 attempts에 시도를 기록만 한다 - 호출자는 `available`이 False면
    `mermaid_asset_href` 없이 렌더해 소스만 보여주는 경로로 폴백한다(없는데 있는 척하지 않는다).
    """
    assets_dir = Path(assets_dir)
    target = assets_dir / _MERMAID_ASSET_NAME
    attempts: list[dict[str, Any]] = []

    if target.is_file() and _mermaid_asset_ok(target):
        return {"available": True, "path": str(target), "attempts": attempts}

    assets_dir.mkdir(parents=True, exist_ok=True)
    curl = shutil.which("curl")
    if curl is None:
        attempts.append(
            {"phase": "download", "command": None, "exit_code": None, "stderr": "curl executable not found on PATH"}
        )
        return {"available": False, "path": None, "attempts": attempts}

    tmp_path = assets_dir / f".{_MERMAID_ASSET_NAME}.download"
    argv = [curl, "-fsSL", "--max-time", "60", "-o", str(tmp_path), _MERMAID_ASSET_URL]
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=90,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        tmp_path.unlink(missing_ok=True)
        attempts.append({"phase": "download", "command": argv, "exit_code": None, "stderr": str(exc)})
        return {"available": False, "path": None, "attempts": attempts}

    attempts.append(
        {"phase": "download", "command": argv, "exit_code": result.returncode, "stderr": (result.stderr or "").strip()}
    )
    if result.returncode != 0 or not tmp_path.is_file():
        tmp_path.unlink(missing_ok=True)
        return {"available": False, "path": None, "attempts": attempts}
    if not _mermaid_asset_ok(tmp_path):
        tmp_path.unlink(missing_ok=True)
        attempts.append({"phase": "verify", "command": None, "exit_code": None,
                         "stderr": "내려받은 mermaid.min.js의 SHA-384가 고정 버전과 다릅니다"})
        return {"available": False, "path": None, "attempts": attempts}

    tmp_path.replace(target)
    return {"available": True, "path": str(target), "attempts": attempts}


def main() -> int:
    parser = argparse.ArgumentParser(description="GX 시각화 IR을 self-contained HTML로 렌더링합니다.")
    parser.add_argument("ir_path", type=Path, nargs="?")
    parser.add_argument("output_dir", type=Path, nargs="?")
    parser.add_argument("--backend", choices=sorted(BACKENDS), default="mermaid")
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--output-name")
    parser.add_argument("--html-dir", type=Path)
    parser.add_argument("--mermaid-asset-href")
    parser.add_argument("--ensure-mermaid-asset", type=Path, metavar="ASSETS_DIR")
    args = parser.parse_args()

    if args.ensure_mermaid_asset is not None:
        print(json.dumps(ensure_mermaid_asset(args.ensure_mermaid_asset), ensure_ascii=False, sort_keys=True))
        return 0
    if args.ir_path is None or args.output_dir is None:
        parser.error("ir_path와 output_dir는 --ensure-mermaid-asset이 없으면 필수입니다.")

    try:
        result = render(
            args.ir_path, args.output_dir, args.backend,
            project_root=args.project_root, output_name=args.output_name,
            html_dir=args.html_dir, mermaid_asset_href=args.mermaid_asset_href,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(str(exc))
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
