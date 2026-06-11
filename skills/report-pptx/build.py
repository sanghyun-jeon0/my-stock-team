#!/usr/bin/env python
"""report-pptx — reports/{종목}.md 를 읽어 디자인된 reports/{종목}.pptx 로 변환.

사양:
- 슬라이드 순서 고정: 표지 → 종목 개요 → 재무 요약(표) → 가격·추세(차트)
  → 뉴스·심리 → 리스크 → 한 줄 종합
- 디자인: 포인트색 KB 옐로우(#FFBC00) + 본문 그레이/화이트, 차분한 금융 리포트 톤
- 한글 폰트는 '맑은 고딕' 하나로 고정(라틴·동아시아·기호 모두) — 글자 깨짐 방지
- 원문 md 내용만 렌더한다(없는 수치를 만들지 않음). 출처/기준일 표기는 원문 그대로 보존
- 매수/매도·목표가 단정 표현은 렌더에서 제외하고 경고로 보고
- 표가 슬라이드 밖으로 넘치면 행을 줄이고 '…외 N행 생략'으로 표기

사용: python build.py "<종목명 | reports/종목.md 경로>"
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

# ── 디자인 상수 ──────────────────────────────────────────────
FONT = "맑은 고딕"
KB_YELLOW = RGBColor(0xFF, 0xBC, 0x00)
INK = RGBColor(0x2B, 0x2B, 0x2B)   # 본문 진회색
SUB = RGBColor(0x70, 0x70, 0x70)   # 보조 회색
LINE = RGBColor(0xD9, 0xD9, 0xD9)
PANEL = RGBColor(0xF5, 0xF5, 0xF5)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

SLIDE_W, SLIDE_H = Inches(13.333), Inches(7.5)
MARGIN = Inches(0.7)
CONTENT_W = SLIDE_W - 2 * MARGIN
DISCLAIMER = "본 분석은 학습용이며 투자 권유가 아닙니다."
COVER_NOTICE = "무료 공개 데이터 기반 학습용 분석이며 투자 권유가 아님"

# 매수/매도·목표가 단정 표현 (렌더 제외 + 경고)
BAN = re.compile(r"사세요|파세요|사라|팔아라|매수\s*하세요|매도\s*하세요|"
                 r"매수\s*추천|매도\s*추천|목표가\s*[\d,]+\s*원")

# 고정 슬라이드: (제목, 매칭 키워드, 렌더 모드)
SPECS = [
    ("종목 개요", ["개요", "소개", "기업"], "generic"),
    ("재무 요약", ["재무", "실적", "펀더"], "table"),
    ("가격 · 추세", ["가격", "추세", "차트", "기술"], "chart"),
    ("뉴스 · 심리", ["뉴스", "심리", "센티", "공시"], "bullets"),
    ("리스크", ["리스크", "위험"], "bullets"),
    ("한 줄 종합", ["종합", "결론", "의견", "한 줄"], "verdict"),
]

WARNINGS: list[str] = []


# ── 폰트(글자 깨짐 방지: 라틴·동아시아·기호 모두 맑은 고딕) ──
def _font(run, size, color, bold=False):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:ea", "a:cs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = rPr.makeelement(qn(tag), {})
            rPr.append(el)
        el.set("typeface", FONT)


def _clean(text: str) -> str:
    """마크다운 기호 제거(출처/기준일·숫자는 보존)."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)   # [텍스트](링크) → 텍스트
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"(?<!\*)\*(?!\*)", "", text)
    return text.strip()


def _rect(slide, left, top, width, height, fill=None, line=None, line_w=None):
    sp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
    if fill is None:
        sp.fill.background()
    else:
        sp.fill.solid()
        sp.fill.fore_color.rgb = fill
    if line is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line
        sp.line.width = line_w or Pt(1)
    sp.shadow.inherit = False
    return sp


def _text(slide, left, top, width, height):
    tb = slide.shapes.add_textbox(left, top, width, height)
    tb.text_frame.word_wrap = True
    return tb.text_frame


# ── 마크다운 파싱 ────────────────────────────────────────────
def parse_tables(body: str) -> list[dict]:
    lines = body.splitlines()
    out, i = [], 0
    while i < len(lines):
        row = lines[i].strip()
        sep = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if row.startswith("|") and re.match(r"^\|?[\s:\-|]+\|?$", sep) and "-" in sep:
            header = [c.strip() for c in row.strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            out.append({"header": header, "rows": rows})
            i = j
        else:
            i += 1
    return out


def parse_text(body: str) -> list[str]:
    items = []
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith("|") or s.startswith("#"):
            continue
        if re.match(r"^\|?[\s:\-|]+$", s):
            continue
        if s.startswith(("- ", "* ", "• ")):
            items.append(_clean(s[2:]))
        elif re.match(r"^\d+\.\s", s):
            items.append(_clean(re.sub(r"^\d+\.\s", "", s)))
        else:
            items.append(_clean(s))
    return [t for t in items if t]


def scrub(items: list[str]) -> list[str]:
    kept = []
    for it in items:
        if BAN.search(it):
            WARNINGS.append(f"단정 표현 제외: {it[:50]}…")
        else:
            kept.append(it)
    return kept


def source_line(body: str) -> str | None:
    for line in body.splitlines():
        if "출처" in line and not line.strip().startswith("|"):
            return _clean(line)
    return None


def extract_sources(text: str) -> list[str]:
    """리포트 전체에서 '출처: …' 표기를 모아 중복 제거(등장 순서 유지).

    괄호 1단계 중첩까지 허용한다: '출처: DART 2025 사업보고서(연결), 2025-12-31'.
    """
    out, seen = [], set()
    for m in re.finditer(r"출처[:：]\s*([^()\n]*(?:\([^)]*\)[^()\n]*)*)", text):
        frag = _clean(m.group(1)).strip().strip(",.;)").strip()
        frag = re.sub(r"\s+", " ", frag)
        if frag and frag not in seen:
            seen.add(frag)
            out.append(frag)
    return out


def sources_slide(prs, text):
    """리포트 끝 '데이터 출처 · 기준일' 슬라이드 — 본문의 모든 (출처: …)를 목록화."""
    s, top = section_slide(prs, "데이터 출처 · 기준일")
    srcs = extract_sources(text)
    if not srcs:
        add_caption(s, "표기된 출처가 없습니다.", top)
        return
    note = None
    MAX = 14
    if len(srcs) > MAX:
        note = f"…외 {len(srcs) - MAX}건은 원문(.md)을 참조해 주십시오."
        srcs = srcs[:MAX]
    tf = _text(s, MARGIN, top, CONTENT_W, SLIDE_H - top - Inches(0.6))
    first = True
    for name in srcs:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_after = Pt(4)
        tick = p.add_run()
        tick.text = "• "
        _font(tick, 11, KB_YELLOW, bold=True)
        run = p.add_run()
        run.text = name
        _font(run, 11, INK)
    if note:
        p = tf.add_paragraph()
        r = p.add_run()
        r.text = note
        _font(r, 9, SUB)


# ── 슬라이드 골격 ────────────────────────────────────────────
def _footer(slide):
    tf = _text(slide, MARGIN, SLIDE_H - Inches(0.45), CONTENT_W, Inches(0.3))
    r = tf.paragraphs[0].add_run()
    r.text = DISCLAIMER
    _font(r, 8, SUB)


def section_slide(prs, title):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _rect(s, MARGIN, Inches(0.55), Inches(0.18), Inches(0.42), fill=KB_YELLOW)
    tf = _text(s, MARGIN + Inches(0.34), Inches(0.5), CONTENT_W - Inches(0.34), Inches(0.6))
    r = tf.paragraphs[0].add_run()
    r.text = title
    _font(r, 22, INK, bold=True)
    _rect(s, MARGIN, Inches(1.18), CONTENT_W, Pt(2), fill=LINE)
    _footer(s)
    return s, Inches(1.45)


def cover_slide(prs, name, datestr):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _rect(s, 0, 0, Inches(0.45), SLIDE_H, fill=KB_YELLOW)
    for top, txt, size, color, bold in [
        (Inches(2.45), "종목 리서치 리포트", 16, SUB, True),
        (Inches(2.95), name, 44, INK, True),
    ]:
        tf = _text(s, Inches(1.0), top, Inches(11.5), Inches(1.3))
        r = tf.paragraphs[0].add_run()
        r.text = txt
        _font(r, size, color, bold)
    _rect(s, Inches(1.05), Inches(4.45), Inches(2.4), Pt(4), fill=KB_YELLOW)
    tf = _text(s, Inches(1.0), Inches(4.7), Inches(8), Inches(0.5))
    r = tf.paragraphs[0].add_run()
    r.text = f"작성일 {datestr}"
    _font(r, 14, SUB)
    tf = _text(s, Inches(1.0), SLIDE_H - Inches(0.75), Inches(11.5), Inches(0.4))
    r = tf.paragraphs[0].add_run()
    r.text = COVER_NOTICE
    _font(r, 9, SUB)


# ── 콘텐츠 렌더 ──────────────────────────────────────────────
def add_table(slide, table, top):
    header, rows = table["header"], table["rows"]
    ncol = len(header)
    MAXROWS = 8
    note = None
    if len(rows) > MAXROWS:
        note = f"…외 {len(rows) - MAXROWS}개 행은 원문(.md)을 참조해 주십시오."
        rows = rows[:MAXROWS]
    nrow = len(rows) + 1
    size = 12 if ncol <= 3 else (10.5 if ncol <= 5 else 9)
    row_h = Inches(0.42)
    gt = slide.shapes.add_table(nrow, ncol, MARGIN, top, CONTENT_W, row_h * nrow).table
    gt.first_row = False
    gt.horz_banding = False
    for c in range(ncol):
        gt.columns[c].width = int(CONTENT_W / ncol)
    for r in range(nrow):
        gt.rows[r].height = row_h

    def cell(rr, cc, txt, color, bold, fill, align=PP_ALIGN.LEFT):
        cl = gt.cell(rr, cc)
        cl.fill.solid()
        cl.fill.fore_color.rgb = fill
        cl.vertical_anchor = MSO_ANCHOR.MIDDLE
        cl.margin_left = cl.margin_right = Pt(6)
        cl.margin_top = cl.margin_bottom = Pt(2)
        tf = cl.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = align
        run = p.add_run()
        run.text = _clean(txt)
        _font(run, size, color, bold)

    for c in range(ncol):
        cell(0, c, header[c] if c < len(header) else "", INK, True, KB_YELLOW)
    for ri, row in enumerate(rows, start=1):
        fill = WHITE if ri % 2 else PANEL
        for c in range(ncol):
            val = row[c] if c < len(row) else ""
            align = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.RIGHT
            cell(ri, c, val, INK, False, fill, align)

    bottom = top + row_h * nrow
    if note:
        tf = _text(slide, MARGIN, bottom + Inches(0.05), CONTENT_W, Inches(0.3))
        r = tf.paragraphs[0].add_run()
        r.text = note
        _font(r, 9, SUB)
        bottom += Inches(0.35)
    return bottom


def add_bullets(slide, items, top, max_items=8):
    items = scrub(items)
    extra = 0
    if len(items) > max_items:
        extra = len(items) - max_items
        items = items[:max_items]
    h = SLIDE_H - top - Inches(0.6)
    tf = _text(slide, MARGIN, top, CONTENT_W, h)
    first = True
    for it in items:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_after = Pt(7)
        tick = p.add_run()
        tick.text = "▸ "
        _font(tick, 12, KB_YELLOW, bold=True)
        run = p.add_run()
        run.text = it
        _font(run, 12, INK)
    if extra:
        p = tf.add_paragraph()
        r = p.add_run()
        r.text = f"…외 {extra}개 항목은 원문(.md)을 참조해 주십시오."
        _font(r, 9, SUB)


def add_caption(slide, text, top):
    tf = _text(slide, MARGIN, top, CONTENT_W, Inches(0.3))
    r = tf.paragraphs[0].add_run()
    r.text = text
    _font(r, 9, SUB)


def _num(s: str):
    s = re.sub(r"\(.*?\)", "", s)
    s = s.replace(",", "").replace("%", "").replace("원", "").replace("조", "")
    s = s.replace("+", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def chartable(table):
    """표에서 (라벨, 값, 제목) 추출 — 차트 가능하면 반환, 아니면 None."""
    header, rows = table["header"], table["rows"]
    best, best_cnt = None, 0
    for j in range(1, len(header) if header else 0):
        cnt = sum(_num(r[j]) is not None for r in rows if len(r) > j)
        if cnt > best_cnt:
            best_cnt, best = cnt, j
    if best is None or best_cnt < 2:
        return None
    labels, values = [], []
    for r in rows:
        if len(r) > best and _num(r[best]) is not None:
            labels.append(_clean(r[0]))
            values.append(_num(r[best]))
    return labels, values, _clean(header[best])


def make_chart(labels, values, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.family"] = "Malgun Gothic"
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(9, 4), dpi=150)
    bars = ax.bar(range(len(values)), values, color="#FFBC00", edgecolor="#E0A800", width=0.6)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, fontsize=10, color="#444444")
    if title:
        ax.set_title(title, fontsize=12, color="#2B2B2B")
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#CCCCCC")
    ax.tick_params(colors="#666666")
    ax.axhline(0, color="#BBBBBB", linewidth=0.8)
    for b, v in zip(bars, values):
        ax.text(b.get_x() + b.get_width() / 2, v, f"{v:g}",
                ha="center", va="bottom" if v >= 0 else "top", fontsize=9, color="#2B2B2B")
    fig.tight_layout()
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def add_chart_slide(slide, body, top):
    chart = next((c for c in (chartable(t) for t in parse_tables(body)) if c), None)
    if chart:
        img = make_chart(*chart)
        w = Inches(9.5)
        pic = slide.shapes.add_picture(img, int((SLIDE_W - w) / 2), top, width=w)
        os.remove(img)
        src = source_line(body)
        if src:
            add_caption(slide, src, top + pic.height + Inches(0.05))
    else:
        tbls = parse_tables(body)
        if tbls:
            add_table(slide, tbls[0], top)
        else:
            add_bullets(slide, parse_text(body), top)
        add_caption(slide, "시계열·수치 표가 없어 차트 대신 원문 내용을 표기했습니다.",
                    SLIDE_H - Inches(0.75))


def add_verdict_slide(slide, body, top):
    items = scrub(parse_text(body))
    if items:
        panel = _rect(slide, MARGIN, top, CONTENT_W, Inches(1.3),
                      fill=PANEL, line=KB_YELLOW, line_w=Pt(1.5))
        tf = panel.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.margin_left = tf.margin_right = Pt(16)
        r = tf.paragraphs[0].add_run()
        r.text = items[0]
        _font(r, 15, INK, bold=True)
        if items[1:]:
            add_bullets(slide, items[1:], top + Inches(1.55), max_items=6)


# ── 메인 ─────────────────────────────────────────────────────
def pick(sections, keywords, used):
    for idx, (head, _) in enumerate(sections):
        if idx in used:
            continue
        if any(k in head for k in keywords):
            used.add(idx)
            return sections[idx][1]
    return None


def build(md_path: Path) -> Path:
    text = md_path.read_text(encoding="utf-8")
    m = re.search(r"^#\s+(.+)$", text, re.M)
    name = _clean(m.group(1)) if m else md_path.stem
    dm = re.search(r"(?:작성일|기준일)[:：]?\s*([0-9]{4}[-./][0-9]{1,2}[-./][0-9]{1,2})", text)
    datestr = dm.group(1) if dm else date.today().isoformat()

    sections, cur = [], None
    for line in text.splitlines():
        h = re.match(r"^##\s+(.+)$", line)
        if h:
            cur = [h.group(1).strip(), []]
            sections.append(cur)
        elif cur is not None:
            cur[1].append(line)
    sections = [(h, "\n".join(b)) for h, b in sections]

    prs = Presentation()
    prs.slide_width, prs.slide_height = SLIDE_W, SLIDE_H
    cover_slide(prs, name, datestr)

    used: set[int] = set()
    for title, keywords, mode in SPECS:
        body = pick(sections, keywords, used)
        s, top = section_slide(prs, title)
        if body is None:
            add_caption(s, "해당 섹션 내용이 리포트(.md)에 없습니다.", top)
            continue
        if mode == "table":
            tbls = parse_tables(body)
            y = add_table(s, tbls[0], top) + Inches(0.15) if tbls else top
            rest = [t for t in parse_text(body) if "출처" not in t][:3] if tbls else parse_text(body)
            if rest and (SLIDE_H - y) > Inches(1.0):
                add_bullets(s, rest, y, max_items=4)
        elif mode == "chart":
            add_chart_slide(s, body, top)
        elif mode == "verdict":
            add_verdict_slide(s, body, top)
        elif mode == "generic":
            tbls = parse_tables(body)
            y = add_table(s, tbls[0], top) + Inches(0.15) if tbls else top
            if (SLIDE_H - y) > Inches(1.0):
                add_bullets(s, parse_text(body), y)
        else:  # bullets
            add_bullets(s, parse_text(body), top)

    sources_slide(prs, text)   # 마지막: 데이터 출처·기준일 목록

    out = md_path.with_suffix(".pptx")
    prs.save(out)
    return out


def main(argv):
    if len(argv) < 2:
        print('사용법: python build.py "<종목명 | reports/종목.md 경로>"')
        return 1
    arg = argv[1]
    p = Path(arg)
    if not (p.suffix == ".md" and p.exists()):
        p = Path("reports") / f"{arg}.md"
    if not p.exists():
        print(f"리포트 파일을 찾을 수 없습니다: {p}")
        return 1
    out = build(p)
    print(f"리포트 생성 완료: {out}")
    for w in WARNINGS:
        print(f"  [경고] {w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
