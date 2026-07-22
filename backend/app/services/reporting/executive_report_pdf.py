"""
Executive report PDF renderer.

Renders the ExecutiveReportService.build_payload() dict into a real,
text-based PDF (not a screenshot). Design goals, in priority order:

  1. Decision-first    — the verdict and the one recommended action appear on
                         page one, in prose a CFO can forward to a board.
  2. Honest           — empty modules are suppressed, never printed as blank
                         panels. Missing numbers read "Not available", never 0.
  3. Print-grade      — selectable text, light background, dark type, a single
                         teal accent, page numbers, and a confidential footer.

The renderer is defensive: every field may be None. It must never raise on
sparse data — a freshly-onboarded tenant still gets a clean, if short, report.
"""
from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from typing import Any, Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    HRFlowable,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

# Brand palette (matches the app's teal accent / dark ink on light paper).
TEAL = colors.HexColor("#0f6e56")
TEAL_LIGHT = colors.HexColor("#e1f5ee")
INK = colors.HexColor("#0f172a")
MUTED = colors.HexColor("#475569")
HAIRLINE = colors.HexColor("#cbd5e1")
DANGER = colors.HexColor("#b91c1c")
AMBER = colors.HexColor("#b45309")

_SEVERITY_COLOR = {
    "critical": DANGER,
    "high": DANGER,
    "elevated": AMBER,
    "moderate": AMBER,
    "stable": TEAL,
    "low": TEAL,
}


def _f(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _pct(value: Any, digits: int = 1) -> str:
    v = _f(value)
    return "Not available" if v is None else f"{v:+.{digits}f}%"


def _num(value: Any, digits: int = 2) -> str:
    v = _f(value)
    return "Not available" if v is None else f"{v:.{digits}f}"


def _title_case(text: Any) -> str:
    s = str(text or "").replace("_", " ").strip()
    return s[:1].upper() + s[1:] if s else ""


def _styles() -> Dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "h1": ParagraphStyle(
            "rz_h1", parent=base["Title"], fontName="Helvetica-Bold",
            fontSize=22, leading=26, textColor=INK, spaceAfter=2,
        ),
        "kicker": ParagraphStyle(
            "rz_kicker", parent=base["Normal"], fontName="Helvetica-Bold",
            fontSize=8.5, leading=11, textColor=TEAL, spaceAfter=2,
        ),
        "h2": ParagraphStyle(
            "rz_h2", parent=base["Heading2"], fontName="Helvetica-Bold",
            fontSize=13, leading=16, textColor=TEAL, spaceBefore=14, spaceAfter=6,
        ),
        "body": ParagraphStyle(
            "rz_body", parent=base["Normal"], fontName="Helvetica",
            fontSize=10.5, leading=15.5, textColor=INK, spaceAfter=6, alignment=TA_LEFT,
        ),
        "muted": ParagraphStyle(
            "rz_muted", parent=base["Normal"], fontName="Helvetica",
            fontSize=9, leading=13, textColor=MUTED, spaceAfter=4,
        ),
        "verdict_num": ParagraphStyle(
            "rz_verdict", parent=base["Normal"], fontName="Helvetica-Bold",
            fontSize=34, leading=36, textColor=TEAL,
        ),
        "cell": ParagraphStyle(
            "rz_cell", parent=base["Normal"], fontName="Helvetica",
            fontSize=9.5, leading=13, textColor=INK,
        ),
        "cell_head": ParagraphStyle(
            "rz_cellh", parent=base["Normal"], fontName="Helvetica-Bold",
            fontSize=8.5, leading=11, textColor=colors.white,
        ),
    }


class _DocTemplate(BaseDocTemplate):
    """Adds a running footer: brand left, confidential + page number right."""

    def __init__(self, buffer: BytesIO, *, company_name: str, **kw: Any) -> None:
        super().__init__(buffer, pagesize=A4, topMargin=20 * mm, bottomMargin=18 * mm,
                         leftMargin=18 * mm, rightMargin=18 * mm, **kw)
        self._company_name = company_name
        frame = Frame(self.leftMargin, self.bottomMargin,
                      self.width, self.height, id="main")
        self.addPageTemplates([PageTemplate(id="rz", frames=[frame], onPage=self._footer)])

    def _footer(self, canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setStrokeColor(HAIRLINE)
        canvas.setLineWidth(0.5)
        y = self.bottomMargin - 6 * mm
        canvas.line(self.leftMargin, y, self.leftMargin + self.width, y)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(self.leftMargin, y - 4 * mm,
                          f"Resilytics  ·  {self._company_name}  ·  Confidential")
        canvas.drawRightString(self.leftMargin + self.width, y - 4 * mm,
                               f"Page {doc.page}")
        canvas.restoreState()


def _kv_table(rows: List[List[Any]], styles: Dict[str, ParagraphStyle],
              *, col_widths: List[float]) -> Table:
    data = [[Paragraph(str(c), styles["cell"]) if not isinstance(c, Paragraph) else c
             for c in row] for row in rows]
    tbl = Table(data, colWidths=col_widths, hAlign="LEFT")
    tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, HAIRLINE),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
    ]))
    return tbl


def _data_table(header: List[str], rows: List[List[Any]],
                styles: Dict[str, ParagraphStyle], col_widths: List[float]) -> Table:
    head = [Paragraph(h, styles["cell_head"]) for h in header]
    body = [[Paragraph(str(c), styles["cell"]) for c in row] for row in rows]
    tbl = Table([head] + body, colWidths=col_widths, hAlign="LEFT", repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TEAL),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, TEAL_LIGHT]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, HAIRLINE),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    return tbl


def render_executive_report_pdf(
    payload: Dict[str, Any],
    *,
    company_name: str = "Your Company",
    period_start: Optional[date] = None,
    period_end: Optional[date] = None,
    report_type: str = "board_pack",
) -> bytes:
    """Render the executive report payload to PDF bytes."""
    styles = _styles()
    buffer = BytesIO()
    doc = _DocTemplate(buffer, company_name=company_name)

    summary = payload.get("executive_situation_summary") or {}
    primary_risk = payload.get("primary_structural_risk") or {}
    root_cause = payload.get("root_cause_analysis") or {}
    options = payload.get("strategic_options") or []
    recommended = payload.get("recommended_decision") or {}
    expected = payload.get("expected_business_impact") or {}
    scorecard = payload.get("revenue_scorecard") or {}
    concentration = payload.get("concentration_detail") or {}
    forecast = payload.get("downside_forecast") or {}
    watch = payload.get("watch_triggers") or []
    meta = payload.get("metadata") or {}

    story: List[Any] = []
    content_w = doc.width

    # ---- Header block -----------------------------------------------------
    story.append(Paragraph("EXECUTIVE DECISION BRIEFING", styles["kicker"]))
    story.append(Paragraph("Resilytics Business-Health Report", styles["h1"]))
    period_txt = ""
    if period_start or period_end:
        period_txt = f"Period: {period_start or '—'} to {period_end or '—'}   ·   "
    snap = summary.get("snapshot_date")
    generated = meta.get("generated_at") or datetime.utcnow().isoformat()
    story.append(Paragraph(
        f"{company_name}   ·   {period_txt}Data as of {snap or 'latest available'}   ·   "
        f"Generated {str(generated)[:10]}",
        styles["muted"],
    ))
    story.append(Spacer(1, 4))
    story.append(HRFlowable(width="100%", thickness=1.2, color=TEAL, spaceAfter=8))

    # ---- Executive summary (verdict + one action, in prose) ---------------
    cis = _f(summary.get("composite_intelligence_score"))
    conf = _f(summary.get("confidence_score"))
    verdict_label = _health_label(cis)
    story.append(Paragraph("Executive summary", styles["h2"]))

    verdict_cell = [
        Paragraph(_num(cis, 1) if cis is not None else "N/A", styles["verdict_num"]),
        Paragraph("Business-Health Index (0–100)", styles["muted"]),
        Paragraph(f"<b>Verdict:</b> {verdict_label}", styles["body"]),
        Paragraph(
            f"<b>Confidence:</b> {int(conf * 100)}%" if conf is not None else
            "<b>Confidence:</b> Not available",
            styles["muted"],
        ),
    ]
    problem = summary.get("problem") or recommended.get("problem")
    rec_name = recommended.get("recommended_decision")
    prose = []
    if problem:
        prose.append(Paragraph(f"<b>Most important finding.</b> {problem}", styles["body"]))
    if rec_name:
        prose.append(Paragraph(
            f"<b>Recommended next step.</b> {rec_name}.", styles["body"]))
    if not prose:
        prose.append(Paragraph(
            "Insufficient data has been ingested to form a decision verdict. "
            "Upload a fuller sales history to unlock the full briefing.", styles["body"]))

    summary_tbl = Table(
        [[_stack(verdict_cell), _stack(prose)]],
        colWidths=[content_w * 0.36, content_w * 0.64], hAlign="LEFT",
    )
    summary_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (0, 0), TEAL_LIGHT),
        ("BOX", (0, 0), (0, 0), 0.5, HAIRLINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(summary_tbl)

    # ---- Revenue & KPI scorecard (grounds the verdict in evidence) --------
    if any(scorecard.get(k) is not None for k in
           ("net_revenue", "total_orders", "average_order_value")):
        story.append(Paragraph("Revenue scorecard", styles["h2"]))
        rows = [
            ["Net revenue", _money(scorecard.get("net_revenue")),
             "Avg monthly growth", _pct(scorecard.get("average_monthly_growth"))],
            ["Orders", _int(scorecard.get("total_orders")),
             "Avg order value", _money(scorecard.get("average_order_value"))],
            ["Return rate", (_num(scorecard.get("return_rate_pct"), 1) + "%")
             if _f(scorecard.get("return_rate_pct")) is not None else "Not available",
             "Top product", _title_case(scorecard.get("top_product")) or "—"],
            ["Top city", _title_case(scorecard.get("top_city")) or "—", "", ""],
        ]
        story.append(_kv_grid(rows, styles, content_w))

    # ---- Primary structural risk -----------------------------------------
    if primary_risk.get("driver_label") or primary_risk.get("driver_key"):
        story.append(Paragraph("Primary structural risk", styles["h2"]))
        sev = str(primary_risk.get("severity") or "").lower()
        sev_color = _SEVERITY_COLOR.get(sev, MUTED)
        story.append(Paragraph(
            f'<b>{_title_case(primary_risk.get("driver_label") or primary_risk.get("driver_key"))}</b> '
            f'— <font color="{sev_color.hexval()}">{_title_case(primary_risk.get("severity")) or "Unrated"}</font>',
            styles["body"],
        ))
        if root_cause.get("cause"):
            story.append(Paragraph(f"<b>Why it matters.</b> {root_cause.get('cause')}",
                                   styles["body"]))

    # ---- Driver contributions table --------------------------------------
    drivers = [d for d in (root_cause.get("driver_contributions") or []) if d]
    if drivers:
        story.append(Paragraph("Risk-driver contributions", styles["h2"]))
        rows = []
        for d in drivers[:6]:
            share = _f(d.get("contribution_score"))
            rows.append([
                _title_case(d.get("driver_label") or d.get("driver_key")),
                _title_case(d.get("severity")) or "—",
                (f"{share * 100:.1f}%" if share is not None and share <= 1
                 else _num(share, 1) if share is not None else "—"),
            ])
        story.append(_data_table(
            ["Driver", "Severity", "Share of current risk"], rows, styles,
            [content_w * 0.5, content_w * 0.2, content_w * 0.3],
        ))

    # ---- Concentration detail --------------------------------------------
    cust_c = (concentration.get("customer") or {})
    prod_c = (concentration.get("product") or {})
    if _f(cust_c.get("top_share_pct")) is not None or _f(prod_c.get("top_share_pct")) is not None:
        story.append(Paragraph("Concentration exposure", styles["h2"]))
        rows = [
            ["Customer",
             _pctplain(cust_c.get("top_share_pct")),
             _pctplain(cust_c.get("top3_share_pct")),
             _num(cust_c.get("hhi"), 0) if _f(cust_c.get("hhi")) is not None else "—"],
            ["Product",
             _pctplain(prod_c.get("top_share_pct")),
             _pctplain(prod_c.get("top3_share_pct")),
             _num(prod_c.get("hhi"), 0) if _f(prod_c.get("hhi")) is not None else "—"],
        ]
        story.append(_data_table(
            ["Dimension", "Top share", "Top-3 share", "HHI"], rows, styles,
            [content_w * 0.28, content_w * 0.24, content_w * 0.24, content_w * 0.24],
        ))
        top_customers = concentration.get("top_customers") or []
        if top_customers:
            names = ", ".join(
                f"{_title_case(c.get('name')) or 'Unnamed'} ({_pctplain(c.get('share_pct'))})"
                for c in top_customers if c.get("name")
            )
            if names:
                story.append(Paragraph(f"<b>Largest accounts.</b> {names}.", styles["muted"]))

    # ---- Downside forecast -----------------------------------------------
    if forecast and not forecast.get("message") and (
        _f(forecast.get("expected_total")) is not None or _f(forecast.get("p90")) is not None
    ):
        story.append(Paragraph("Downside forecast", styles["h2"]))
        horizon = _int(forecast.get("horizon_days")) if forecast.get("horizon_days") else "90"
        rows = [
            [f"Expected {horizon}-day revenue", _money(forecast.get("expected_total")),
             "Downside floor (P10)", _money(forecast.get("p10"))],
            ["Upside ceiling (P90)", _money(forecast.get("p90")),
             "Downside probability",
             _pctplain(_as_pct(forecast.get("downside_probability")))
             if forecast.get("downside_probability") is not None else "Not yet reliable"],
        ]
        story.append(_kv_grid(rows, styles, content_w))
        if forecast.get("downside_probability") is None:
            story.append(Paragraph(
                "Downside probability is withheld until the forecast passes its "
                "back-test reliability gate — we do not publish a number we cannot stand behind.",
                styles["muted"],
            ))
    elif forecast.get("message"):
        story.append(Paragraph("Downside forecast", styles["h2"]))
        story.append(Paragraph(str(forecast.get("message")), styles["muted"]))

    # ---- Strategic options / recommendation ------------------------------
    real_options = [o for o in options if _f(o.get("projected_revenue_delta_pct")) is not None]
    if real_options:
        story.append(Paragraph("Recommended actions, ranked", styles["h2"]))
        rows = []
        for o in real_options[:4]:
            rows.append([
                _title_case(o.get("option_name")),
                _pct(o.get("projected_revenue_delta_pct")),
                _num(o.get("projected_margin_delta_bps"), 0) + " bps"
                if _f(o.get("projected_margin_delta_bps")) is not None else "—",
                (f"{_f(o.get('confidence')) * 100:.0f}%"
                 if _f(o.get("confidence")) is not None else "—"),
            ])
        story.append(_data_table(
            ["Strategy", "Revenue impact", "Margin impact", "Confidence"], rows, styles,
            [content_w * 0.4, content_w * 0.2, content_w * 0.22, content_w * 0.18],
        ))
        exp_rev = expected.get("projected_revenue_delta_pct")
        if _f(exp_rev) is not None:
            story.append(Paragraph(
                f"The lead recommendation projects a {_pct(exp_rev)} revenue effect "
                f"at {_confidence_txt(expected.get('confidence'))} confidence.",
                styles["muted"],
            ))
    else:
        story.append(Paragraph("Recommended actions", styles["h2"]))
        story.append(Paragraph(
            "No ranked strategy simulations have been run for this period yet. "
            "Run the Scenario Strategy Lab to populate quantified, ranked options here.",
            styles["muted"],
        ))

    # ---- What to watch next (monitoring triggers) ------------------------
    real_watch = [w for w in watch if w and w.get("signal")]
    if real_watch:
        story.append(Paragraph("What to watch next", styles["h2"]))
        rows = []
        for w in real_watch[:5]:
            rows.append([
                str(w.get("signal") or ""),
                str(w.get("current") or "—"),
                str(w.get("threshold") or "—"),
                str(w.get("meaning") or ""),
            ])
        story.append(_data_table(
            ["Signal", "Now", "Trigger", "What it would mean"], rows, styles,
            [content_w * 0.24, content_w * 0.12, content_w * 0.12, content_w * 0.52],
        ))

    # ---- Appendix: data basis --------------------------------------------
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width="100%", thickness=0.5, color=HAIRLINE, spaceAfter=6))
    story.append(Paragraph("Methodology and data basis", styles["h2"]))
    mv = (meta.get("model_versions") or {})
    appendix = _kv_table([
        ["Business-Health Index", "Composite of growth, stability, concentration, "
                                  "geographic and operational risk scores (0–100; higher is healthier)."],
        ["Intelligence model", str(mv.get("intelligence") or "—")],
        ["Report model", str(mv.get("report") or "—")],
        ["Generated", str(generated)[:19].replace("T", " ") + " UTC"],
    ], styles, col_widths=[content_w * 0.32, content_w * 0.68])
    story.append(appendix)
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        "This report is generated from the data provided to Resilytics and is intended "
        "for internal decision support. It is not financial, legal, or investment advice.",
        styles["muted"],
    ))

    doc.build([KeepTogether(story[:6])] + story[6:] if len(story) > 6 else story)
    return buffer.getvalue()


def _stack(flowables: List[Any]) -> List[Any]:
    out: List[Any] = []
    for i, fl in enumerate(flowables):
        out.append(fl)
        if i < len(flowables) - 1:
            out.append(Spacer(1, 3))
    return out


def _health_label(score: Optional[float]) -> str:
    if score is None:
        return "Insufficient data"
    if score >= 75:
        return "Healthy — low structural risk"
    if score >= 55:
        return "Stable — monitor key drivers"
    if score >= 40:
        return "Elevated risk — act before it compounds"
    return "Fragile — immediate attention required"


def _confidence_txt(value: Any) -> str:
    v = _f(value)
    if v is None:
        return "unstated"
    return f"{v * 100:.0f}%" if v <= 1 else f"{v:.0f}%"


def _money(value: Any) -> str:
    """Indian-format currency (lakh/crore-friendly rupee amounts).

    Uses the "Rs" prefix rather than the ₹ glyph — the PDF core Helvetica font
    has no rupee code point, so ₹ would render as a missing-glyph box.
    """
    v = _f(value)
    if v is None:
        return "Not available"
    if abs(v) >= 1e7:
        return f"Rs {v / 1e7:.2f} Cr"
    if abs(v) >= 1e5:
        return f"Rs {v / 1e5:.2f} L"
    return f"Rs {v:,.0f}"


def _int(value: Any) -> str:
    v = _f(value)
    return "—" if v is None else f"{int(round(v)):,}"


def _pctplain(value: Any, digits: int = 1) -> str:
    """Percentage without a forced sign (for shares, not deltas)."""
    v = _f(value)
    return "—" if v is None else f"{v:.{digits}f}%"


def _as_pct(value: Any) -> Optional[float]:
    """Normalize a probability (0–1 or 0–100) to a 0–100 percentage number."""
    v = _f(value)
    if v is None:
        return None
    return v * 100.0 if v <= 1 else v


def _kv_grid(rows: List[List[Any]], styles: Dict[str, ParagraphStyle], content_w: float) -> Table:
    """A 4-column label/value grid used for scorecards (label, value, label, value)."""
    data = []
    for r in rows:
        cells = list(r) + [""] * (4 - len(r))
        data.append([
            Paragraph(f'<font color="{MUTED.hexval()}">{cells[0]}</font>', styles["cell"]),
            Paragraph(f"<b>{cells[1]}</b>", styles["cell"]),
            Paragraph(f'<font color="{MUTED.hexval()}">{cells[2]}</font>', styles["cell"]),
            Paragraph(f"<b>{cells[3]}</b>", styles["cell"]),
        ])
    tbl = Table(data, colWidths=[content_w * 0.22, content_w * 0.28,
                                 content_w * 0.22, content_w * 0.28], hAlign="LEFT")
    tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, HAIRLINE),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
    ]))
    return tbl
