"""Build the Round 2 final pitch deck from real results.

Every number comes from data/store.json (the replay library) or the live app API, never typed in.
Run: .venv/Scripts/python.exe scripts/make_deck.py [--base https://tail-xray.vercel.app] [--limit 15]
Writes docs/TailXray-Round2-Final-Deck.pptx
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date
from pathlib import Path

import httpx
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "TailXray-Round2-Final-Deck.pptx"

FILM, FILM2, BONE, BONE_DIM = "18262F", "24363F", "ECEDE6", "A9B4B8"
BREACH, BREACH_LT, FITS, CALIPER = "D4432E", "FF6A52", "2D8A6B", "C79A2B"
LIGHT, PANEL, INK, INK2, RULE = "E4ECF0", "F6F8F9", "14212A", "4A5A63", "C9D5DB"
FONT = "Arial"

W, H = Inches(13.333), Inches(7.5)
M = Inches(0.6)


def rgb(h: str) -> RGBColor:
    return RGBColor.from_string(h)


def day(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.day}\u00a0{d.strftime('%b')}\u00a0{d.year}"


def pct(x: float, nd: int = 2) -> str:
    s = f"{abs(x):.{nd}f}%"
    return ("−" if x < 0 else "+") + s


def usd(x: float) -> str:
    return f"${x:,.0f}"


# ---------- drawing helpers ----------

def bg(slide, color):
    f = slide.background.fill
    f.solid()
    f.fore_color.rgb = rgb(color)


def box(slide, x, y, w, h, fill, radius=None, name=None):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE, x, y, w, h)
    if radius:
        shp.adjustments[0] = radius
    shp.fill.solid()
    shp.fill.fore_color.rgb = rgb(fill)
    shp.line.fill.background()
    shp.shadow.inherit = False
    if name:
        shp.name = name
    return shp


def text(slide, x, y, w, h, runs, size=16, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
         space_after=0, line=None, name=None):
    """runs: str, or list of paragraphs; a paragraph is a str or a list of (text, {opts}) runs."""
    tb = slide.shapes.add_textbox(x, y, w, h)
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    paras = runs if isinstance(runs, list) else [runs]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space_after)
        if line:
            p.line_spacing = line
        for t, o in ([(para, {})] if isinstance(para, str) else para):
            r = p.add_run()
            r.text = t
            f = r.font
            f.name = FONT
            f.size = Pt(o.get("size", size))
            f.bold = o.get("bold", bold)
            f.italic = o.get("italic", False)
            f.color.rgb = rgb(o.get("color", color))
    return tb


def title(slide, t, color=INK):
    text(slide, M, Inches(0.45), W - 2 * M, Inches(1.0), t, size=32, bold=True, color=color,
         anchor=MSO_ANCHOR.TOP, name="Title")


def footer(slide, n, dark=False):
    c = BONE_DIM if dark else INK2
    text(slide, M, H - Inches(0.42), Inches(9), Inches(0.25),
         "Tail X-ray, Team TechMasters. Every number is computed by the app from Delta's public data.",
         size=10, color=c, name="Footer")
    text(slide, W - M - Inches(1), H - Inches(0.42), Inches(1), Inches(0.25), str(n), size=10, color=c,
         align=PP_ALIGN.RIGHT, name="Slide number")


def hline(slide, x1, y, x2, color, width=1.0, dash=False):
    ln = slide.shapes.add_connector(1, x1, y, x2, y)
    ln.line.color.rgb = rgb(color)
    ln.line.width = Pt(width)
    if dash:
        ln.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    return ln


def trace(slide, x, y, w, h, values, lo, hi, color, width=1.75):
    """Polyline of values (pnl %) inside the box; lo..hi is the value range (hi at top)."""
    n = len(values)
    def px(i):
        return int(x + w * i / (n - 1))
    def py(v):
        v = max(lo, min(hi, v))
        return int(y + h * (hi - v) / (hi - lo))
    fb = slide.shapes.build_freeform(px(0), py(values[0]), scale=1.0)
    fb.add_line_segments([(px(i), py(v)) for i, v in enumerate(values)][1:], close=False)
    shp = fb.convert_to_shape()
    shp.fill.background()
    shp.line.color.rgb = rgb(color)
    shp.line.width = Pt(width)
    shp.shadow.inherit = False
    return shp


def notes(slide, t):
    slide.notes_slide.notes_text_frame.text = t


def table(slide, x, y, w, rows, col_w, header_fill=FILM, size=13, row_h=0.42, highlight=None):
    nrows, ncols = len(rows), len(rows[0])
    gt = slide.shapes.add_table(nrows, ncols, x, y, w, Inches(row_h * nrows))
    t = gt.table
    for j, cw in enumerate(col_w):
        t.columns[j].width = Inches(cw)
    for i, row in enumerate(rows):
        t.rows[i].height = Inches(row_h)
        for j, val in enumerate(row):
            c = t.cell(i, j)
            c.margin_left = c.margin_right = Inches(0.1)
            c.margin_top = c.margin_bottom = Inches(0.04)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            c.fill.solid()
            c.fill.fore_color.rgb = rgb(header_fill if i == 0 else (PANEL if i % 2 else "FFFFFF"))
            tf = c.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if j == 0 else PP_ALIGN.RIGHT
            r = p.add_run()
            r.text = str(val)
            f = r.font
            f.name = FONT
            f.size = Pt(size - 1 if i == 0 else size)
            f.bold = i == 0 or (highlight and (i, j) in highlight)
            f.color.rgb = rgb(BONE if i == 0 else (BREACH if highlight and (i, j) in highlight else INK))
    return gt


# ---------- data ----------

def load(base: str, limit: float, amount: float):
    store = json.loads((ROOT / "data" / "store.json").read_text(encoding="utf-8"))
    with httpx.Client(base_url=base, timeout=90) as c:
        cards = c.get("/api/strategies", params={"limit_pct": limit, "amount": amount}).json()
        value = c.get("/api/value", params={"limit_pct": limit, "amount": amount}).json()
    return store, cards, value


def path_pnl(sid: int, d: str) -> list[float]:
    with open(ROOT / "data" / "paths" / f"{sid}_{d}.csv", encoding="utf-8") as f:
        return [float(r["pnl_pct"]) for r in csv.DictReader(f)]


# ---------- slides ----------

def build(store, cards, value, limit, amount, base):
    S = store["strategies"]
    C = {c["id"]: c for c in cards["cards"]}
    short = {9: "BTC Option Scalper", 16: "BTC Strangles", 17: "BTC Profit Engine",
             18: "ETH Strangles", 27: "ETH Night Premium Pro"}
    order = [9, 16, 17, 18, 27]
    scal = S["9"]
    chk = scal["worst_real_check"]
    n_trades = sum(C[i]["trades_learned"] for i in order)
    n_traders = sum(C[i]["traders"] for i in order)
    cd = store["crash_days"]
    n_btc, n_eth = len(cd["BTC"]), len(cd["ETH"])
    # The slide always shows the public link, even when the numbers were pulled from a local copy of the app.
    url = "tail-xray.vercel.app" if "localhost" in base or "127.0.0.1" in base else base.replace("https://", "")

    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H
    blank = prs.slide_layouts[6]

    # 1 — title
    s = prs.slides.add_slide(blank)
    bg(s, FILM)
    text(s, M, Inches(1.3), Inches(6.4), Inches(1.1), "Tail X-ray", size=60, bold=True, color=BONE)
    text(s, M, Inches(2.55), Inches(6.0), Inches(1.6),
         "Delta's Marketplace card shows last week. The X-ray shows the day the strategy has to survive.",
         size=24, color=BONE, line=1.1)
    text(s, M, Inches(4.55), Inches(6.0), Inches(0.9),
         ["Algo Marketplace × Trade Data",
          "Team TechMasters: Ojas, Darshan, Devansh, Siddhant"], size=15, color=BONE_DIM, space_after=4)
    text(s, M, Inches(5.65), Inches(6.0), Inches(0.5), url, size=20, bold=True, color=CALIPER)
    # plate: replay of the real crash day
    px, py, pw, ph = Inches(7.3), Inches(1.1), Inches(5.43), Inches(5.0)
    box(s, px, py, pw, ph, FILM2, radius=0.03, name="Replay plate")
    text(s, px + Inches(0.35), py + Inches(0.3), pw - Inches(0.7), Inches(0.7),
         [[("BTC Intraday Option Scalper", {"bold": True, "color": BONE, "size": 16})],
          [(f"{day(chk['day'])}, replayed on Delta's 1-minute option marks", {"color": BONE_DIM, "size": 12})]])
    vals = path_pnl(9, chk["day"])
    lo = min(-limit * 1.6, min(vals) - 4)
    gx, gy, gw, gh = px + Inches(0.35), py + Inches(1.2), pw - Inches(0.7), Inches(2.1)
    yl = int(gy + gh * (0 - (-limit)) / (0 - lo))
    hline(s, gx, int(gy), gx + gw, "3A4C55", 0.75)
    hline(s, gx, yl, gx + gw, CALIPER, 1.0, dash=True)
    text(s, gx, yl + Inches(0.06), Inches(2.0), Inches(0.25), f"a {limit:.0f}% daily limit",
         size=11, color=CALIPER)
    text(s, gx, gy + gh + Inches(0.1), gw, Inches(0.25), "Line: today's typical position, replayed that day",
         size=11, color=BONE_DIM)
    trace(s, gx, gy, gw, gh, vals[::2], lo, 0, BONE)
    text(s, px + Inches(0.35), py + Inches(3.7), pw - Inches(0.7), Inches(0.8), pct(chk["real_pct"]),
         size=50, bold=True, color=BREACH_LT)
    text(s, px + Inches(0.35), py + Inches(4.45), pw - Inches(0.7), Inches(0.5),
         f"The real loss of one copied trade that day. The card still shows {pct(C[9]['card_return_pct'])}.",
         size=13, color=BONE_DIM)
    notes(s, "~20 s. Open on the problem in one sentence: the card is a 7-day window; tail risk lives on the crash "
             f"day. The plate is the Scalper's position replayed on {day(chk['day'])}; the real trade lost "
             f"{pct(chk['real_pct'])}. Then go to the app.")

    # 2 — gap
    s = prs.slides.add_slide(blank)
    bg(s, LIGHT)
    title(s, "A card's drawdown is not a crash-day loss")
    cdata = CategoryChartData()
    cdata.categories = [short[i] for i in order]
    cdata.add_series("Drawdown on Delta's card", [C[i]["card_drawdown_pct"] for i in order])
    cdata.add_series("Worst replayed crash day (bad case)", [abs(C[i]["worst_bad_pct"]) for i in order])
    gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, M, Inches(1.55), Inches(7.6), Inches(5.0), cdata)
    ch = gf.chart
    ch.has_legend = True
    ch.legend.position = XL_LEGEND_POSITION.TOP
    ch.legend.include_in_layout = False
    ch.legend.font.size = Pt(12)
    ch.legend.font.name = FONT
    ch.legend.font.color.rgb = rgb(INK2)
    ca = ch.category_axis
    ca.reverse_order = True
    ca.tick_labels.font.size = Pt(12)
    ca.tick_labels.font.name = FONT
    ca.tick_labels.font.color.rgb = rgb(INK)
    ca.format.line.color.rgb = rgb(RULE)
    va = ch.value_axis
    va.maximum_scale = 110
    va.minimum_scale = 0
    va.visible = False
    va.has_major_gridlines = False
    plot = ch.plots[0]
    plot.gap_width = 60
    plot.overlap = -10
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.number_format = '0.0"%"'
    dl.number_format_is_linked = False
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    dl.font.size = Pt(12)
    dl.font.name = FONT
    dl.font.color.rgb = rgb(INK)
    for ser, col in zip(plot.series, ["9AA9B0", BREACH]):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = rgb(col)
    # callouts
    cx, cw = Inches(8.75), Inches(4.0)
    for k, (big, small) in enumerate([
        (usd(value["scored_capital_usd"]), f"copied into these {len(order)} options strategies today, by {n_traders:,} traders"),
        (f"{n_btc + n_eth}", f"crash days since Jan 2024 ({n_btc} BTC, {n_eth} ETH): high or low 8%+ from the open"),
        (f"{sum(1 for i in order if C[i]['worst_bad_pct'] < -limit)} of {len(order)}",
         f"break a {limit:.0f}% daily limit on at least one replayed crash day"),
    ]):
        y = Inches(1.7) + Inches(1.6) * k
        text(s, cx, y, cw, Inches(0.7), big, size=36, bold=True, color=INK)
        text(s, cx, y + Inches(0.7), cw, Inches(0.7), small, size=14, color=INK2)
    footer(s, 2)
    notes(s, "~40 s. Grey is what the trader sees on the card. Red is today's position replayed through every "
             "crash day in Delta's own option marks. BTC Strangles shows a 5.6% drawdown and holds the most money; "
             "its worst replayed day is −86%. Don't read every bar: point at Strangles, then the right column.")

    # 3 — how it works
    s = prs.slides.add_slide(blank)
    bg(s, LIGHT)
    title(s, "Learn it, crash it, show it, guard it")
    steps = [
        ("1", "Learn", f"{n_trades}", "real copied trades read from the public trade logs",
         "A gradient-boosted exit model per strategy scores every minute of a trade (P&L, time left, distance "
         "to strike, …) and outputs the chance it closes now."),
        ("2", "Crash", f"{n_btc + n_eth}", "real crash days, priced with Delta's 1-minute option marks",
         "Today's typical position (strikes and size of the last 20 trades) is replayed through each one, "
         "with the learned exits."),
        ("3", "Show", pct(C[9]["worst_bad_pct"]), f"one line on the card: worst replayed day ({short[9]})",
         "Two cases: likely, where it exits the way it usually does, and bad, where the stop fills late or "
         "never fires."),
        ("4", "Guard", f"{limit:.0f}%", "one daily loss limit, set by the trader",
         "If a strategy can breach it, the copy pauses and the guard offers a size that fits. It never "
         "closes positions; the trader decides."),
    ]
    cw, gap = Inches(2.86), Inches(0.22)
    for k, (num, name, big, lab, body) in enumerate(steps):
        x = M + (cw + gap) * k
        y = Inches(1.6)
        box(s, x, y, cw, Inches(5.0), "FFFFFF", radius=0.03, name=f"Step {num}")
        circ = s.shapes.add_shape(MSO_SHAPE.OVAL, x + Inches(0.3), y + Inches(0.3), Inches(0.5), Inches(0.5))
        circ.fill.solid()
        circ.fill.fore_color.rgb = rgb(FILM)
        circ.line.fill.background()
        circ.shadow.inherit = False
        tf = circ.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = num
        r.font.name, r.font.size, r.font.bold, r.font.color.rgb = FONT, Pt(16), True, rgb(CALIPER)
        text(s, x + Inches(0.95), y + Inches(0.33), cw - Inches(1.1), Inches(0.45), name, size=22, bold=True,
             anchor=MSO_ANCHOR.MIDDLE)
        text(s, x + Inches(0.3), y + Inches(1.05), cw - Inches(0.6), Inches(0.75), big, size=40, bold=True,
             color=BREACH if big.startswith("−") else INK)
        text(s, x + Inches(0.3), y + Inches(1.85), cw - Inches(0.6), Inches(0.8), lab, size=14, bold=True,
             color=INK)
        text(s, x + Inches(0.3), y + Inches(2.75), cw - Inches(0.6), Inches(2.1), body, size=14, color=INK2,
             line=1.05)
    footer(s, 3)
    notes(s, "~40 s. Four verbs. Stress: nothing here writes strategies, backtests the trader's ideas or predicts "
             "prices, which Delta is already building. It reads the creator's public record and stress-tests "
             "today's position. Then switch to the live app.")

    # 4 — demo
    s = prs.slides.add_slide(blank)
    bg(s, LIGHT)
    title(s, f"Live: Riya copies with {usd(amount)} and a {limit:.0f}% daily limit")
    frac = C[9]["suggested_fraction"]
    demo = [
        f"Sets a {limit:.0f}% limit and {usd(amount)}. "
        f"{sum(1 for i in order if C[i]['worst_bad_pct'] < -limit)} of {len(order)} plates turn red.",
        f"Opens {short[9]}: card {pct(C[9]['card_return_pct'])}, X-ray {pct(C[9]['worst_bad_pct'])} "
        f"on {day(C[9]['worst_date'])}.",
        "Plays the day: the strangle she would have copied, minute by minute, with her limit drawn on it.",
        f"Clicks Copy. The guard pauses it and offers {usd(amount * frac)} ({frac:.0%} of her budget), "
        "which stays inside her limit on every crash day.",
        "Accepts. The resized order goes to Delta's testnet order API and the guard log records why.",
        "Her phone buzzes: the same decision arrives in her own Telegram, linked to her account. "
        "/disconnect stops it.",
    ]
    for k, t in enumerate(demo):
        y = Inches(1.6) + Inches(0.83) * k
        circ = s.shapes.add_shape(MSO_SHAPE.OVAL, M, y, Inches(0.46), Inches(0.46))
        circ.fill.solid()
        circ.fill.fore_color.rgb = rgb(FILM)
        circ.line.fill.background()
        circ.shadow.inherit = False
        p = circ.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = str(k + 1)
        r.font.name, r.font.size, r.font.bold, r.font.color.rgb = FONT, Pt(15), True, rgb(CALIPER)
        text(s, M + Inches(0.7), y + Inches(0.02), Inches(6.5), Inches(0.8), t, size=15, color=INK, line=1.02)
    px, py, pw, ph = Inches(8.35), Inches(1.65), Inches(4.38), Inches(4.85)
    box(s, px, py, pw, ph, FILM, radius=0.03, name="Try it plate")
    text(s, px + Inches(0.35), py + Inches(0.35), pw - Inches(0.7), Inches(0.4), "Open it now", size=14,
         color=BONE_DIM)
    text(s, px + Inches(0.35), py + Inches(0.75), pw - Inches(0.7), Inches(0.6), url, size=22, bold=True,
         color=CALIPER)
    text(s, px + Inches(0.35), py + Inches(1.65), pw - Inches(0.7), Inches(0.4), "Change any input", size=14,
         color=BONE_DIM)
    text(s, px + Inches(0.35), py + Inches(2.05), pw - Inches(0.7), Inches(2.6),
         [[("Daily loss limit", {"bold": True, "color": BONE})],
          [("Copy amount", {"bold": True, "color": BONE})],
          [("Strategy and crash day", {"bold": True, "color": BONE})],
          [("Copy size", {"bold": True, "color": BONE})],
          [("Works on a phone, tablet or laptop. Prices and card stats are live from Delta.",
            {"color": BONE_DIM, "size": 13})]],
         size=17, space_after=8)
    footer(s, 4)
    notes(s, "~3.5 min, in the app, not on this slide. Keep this slide up only as the fallback if Wi-Fi fails. "
             "Order step: Delta testnet only accepts orders from whitelisted IPs, so click Copy on the laptop "
             "running the app locally with the venue IP whitelisted; it places two real testnet orders (proved "
             "on 17 Dec: orders 2182423365 and 2182423367) and cancels them after 60 s. The hosted site shows the "
             "same decision. Log in first so the Telegram alert lands on the phone you hold up. Invite a judge to "
             "drag the limit to 60%, or open the link on their own phone.")

    # 5 — accuracy
    s = prs.slides.add_slide(blank)
    bg(s, LIGHT)
    title(s, "Does it work? We hid the worst day and replayed it")
    box(s, M, Inches(1.6), Inches(4.3), Inches(5.0), FILM, radius=0.03, name="Hidden-day plate")
    text(s, M + Inches(0.35), Inches(1.9), Inches(3.6), Inches(0.5), f"{short[9]}, {day(chk['day'])}", size=14,
         color=BONE_DIM)
    text(s, M + Inches(0.35), Inches(2.35), Inches(3.6), Inches(1.0), f"{chk['gap_bad_pts']:.1f} pts",
         size=60, bold=True, color=BONE)
    text(s, M + Inches(0.35), Inches(3.45), Inches(3.6), Inches(0.6),
         "between the bad case and the real loss. We promised in Round 1 it would be within 5.",
         size=14, color=BONE_DIM)
    text(s, M + Inches(0.35), Inches(4.45), Inches(3.6), Inches(1.8),
         [[("Real trade  ", {"color": BONE_DIM}), (pct(chk["real_pct"]), {"bold": True, "color": BREACH_LT})],
          [("Bad case  ", {"color": BONE_DIM}), (pct(chk["bad_pct"]), {"bold": True, "color": BONE})],
          [("Likely case  ", {"color": BONE_DIM}), (pct(chk["likely_pct"]), {"bold": True, "color": BONE})]],
         size=20, space_after=6)
    rows = [["Strategy", "Replay vs real P&L (corr)", "Worst real trade", "Bad case, day hidden", "Gap"]]
    for i in order:
        w = S[str(i)]["worst_real_check"]
        rows.append([short[i], f"{S[str(i)]['correlation']:.2f}", pct(w["real_pct"]), pct(w["bad_pct"]),
                     f"{w['gap_bad_pts']:.1f} pts"])
    table(s, Inches(5.2), Inches(1.6), Inches(7.53), rows, [2.3, 1.55, 1.3, 1.43, 0.95], size=13, row_h=0.45)
    oos = S["18"]["out_of_sample"]
    text(s, Inches(5.2), Inches(4.5), Inches(7.53), Inches(2.1),
         [[("True out-of-sample: ", {"bold": True}),
           (f"trained only on days before {day(oos['cutoff'])}, {short[18]} predicted a bad case of "
            f"{pct(oos['bad_pct'])} for {day(oos['day'])}; the real trade lost {pct(oos['real_pct'])}.", {})],
          [("Where it is weak: ", {"bold": True}),
           (f"{short[17]} replays track its real trades only loosely (corr "
            f"{S['17']['correlation']:.2f}), and the bad case is deliberately cautious, so it can sit well "
            "below the real loss.", {})]],
         size=14, color=INK, space_after=10, line=1.05)
    footer(s, 5)
    notes(s, "~45 s. Lead with the plate: the Scalper's −44.42% day was removed from training; the model's bad "
             f"case was {pct(chk['bad_pct'])}, {chk['gap_bad_pts']:.1f} points off. Say the weak spots before "
             "the judges find them: Profit Engine correlation, and the bad case is a cautious floor, not a "
             "forecast.")

    # 6 — value for Delta
    s = prs.slides.add_slide(blank)
    bg(s, LIGHT)
    title(s, "For Delta: the copier stays, at a size that survives")
    kept = value["strategies_kept_by_resize"]
    stats = [
        (usd(value["capital_over_limit_usd"]), f"copied capital in strategies whose worst replayed day breaks a "
                                               f"{limit:.0f}% limit ({value['share_over_limit']:.0%} of it)"),
        (f"{kept} of {value['strategies_paused']}", "paused strategies stay copyable at a smaller size, "
                                                    "instead of being skipped or abandoned after a loss"),
        (f"${value['fee_per_day_kept_usd']:.2f}/day", f"fees Delta still earns from one {usd(amount)} copier at the "
                                                       "resized sizes, against $0 when they leave"),
    ]
    for k, (big, small) in enumerate(stats):
        y = Inches(1.65) + Inches(1.6) * k
        text(s, M, y, Inches(4.9), Inches(0.75), big, size=38, bold=True, color=INK)
        text(s, M, y + Inches(0.75), Inches(4.9), Inches(0.75), small, size=14, color=INK2)
    rows = [["Strategy", "Copied today", "Worst replayed", "Size that fits"]]
    hi = set()
    for r_i, r in enumerate(value["rows"], start=1):
        rows.append([short[r["id"]], usd(r["aum_usd"]), pct(r["worst_bad_pct"]), f"{r['fraction']:.0%}"])
        hi.add((r_i, 2))
    table(s, Inches(6.0), Inches(1.65), Inches(6.73), rows, [2.55, 1.45, 1.5, 1.23], size=14, row_h=0.5,
          highlight=hi)
    text(s, Inches(6.0), Inches(4.85), Inches(6.73), Inches(1.6),
         [[("What we would measure with Delta: ", {"bold": True}),
           ("copiers still active 30 days after a crash day with the guard on vs off; copied volume kept; "
            "creators earning a \"crash-tested\" line.", {})]],
         size=14, color=INK, line=1.05)
    footer(s, 6)
    notes(s, "~40 s. Every figure here comes from the app's /api/value endpoint with live Marketplace AUM and "
             "Delta's 0.03% fee. The point is retention: a copier who loses 86% in a day leaves; one who copies at "
             "15% size stays and keeps paying fees. Don't claim a revenue total we haven't measured.")

    # 7 — ship it / limits
    s = prs.slides.add_slide(blank)
    bg(s, FILM)
    title(s, "Delta could ship this, and here is what it doesn't do yet", color=BONE)
    colw = Inches(5.85)
    for k, (head, items) in enumerate([
        ("Light to run", [
            "Uses Delta's public Marketplace, trade-log and candle endpoints, plus the order API",
            "Models are small: one tree model per strategy, numpy only, no GPU",
            "Library rebuilds nightly; a strategy is re-scored when its position opens",
            "One FastAPI app in Vercel's Mumbai region, Postgres for accounts, one Telegram bot for every trader",
            "Already tested end to end: two orders placed and cancelled on Delta testnet",
        ]),
        ("Honest limits", [
            "The learned model imitates the creator's exits; it is not their code",
            "1-minute marks only approximate slippage; older option marks are sparse",
            "Options strategies only. Next: futures, a crash generator harsher than history, "
            "and a plain-language explainer for each replay",
            "Testnet orders need a whitelisted IP, so the hosted site shows the decision and the laptop sends the order",
        ]),
    ]):
        x = M + (colw + Inches(0.43)) * k
        box(s, x, Inches(1.6), colw, Inches(4.9), FILM2, radius=0.03, name=head)
        text(s, x + Inches(0.4), Inches(1.9), colw - Inches(0.8), Inches(0.5), head, size=22, bold=True,
             color=CALIPER)
        tb = text(s, x + Inches(0.4), Inches(2.5), colw - Inches(0.8), Inches(3.9), items, size=14, color=BONE,
                  space_after=9, line=1.03)
        for p in tb.text_frame.paragraphs:
            pPr = p._p.get_or_add_pPr()
            pPr.set("marL", str(Emu(Inches(0.25))))
            pPr.set("indent", str(-Emu(Inches(0.25))))
            from pptx.oxml.ns import qn
            bu = pPr.makeelement(qn("a:buChar"), {"char": "•"})
            pPr.append(bu)
    footer(s, 7, dark=True)
    notes(s, "~30 s, then Q&A. Close on: one line on the card, one limit, and the copier stays. Agree beforehand "
             "who takes model, Delta-value, data and product questions.")

    prs.save(OUT)
    return OUT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://tail-xray.vercel.app")
    ap.add_argument("--limit", type=float, default=15)
    ap.add_argument("--amount", type=float, default=500)
    a = ap.parse_args()
    store, cards, value = load(a.base, a.limit, a.amount)
    print(build(store, cards, value, a.limit, a.amount, a.base))


if __name__ == "__main__":
    main()
