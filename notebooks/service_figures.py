"""Draw the two planning figures from the public tables, without raw transactions."""
import csv
import math
from pathlib import Path
from statistics import mean
from xml.sax.saxutils import escape

from check_service import TABLE, run

ROOT = TABLE.parents[1]
INK, LIGHT, GREEN, RED, BLUE = "#163145", "#506779", "#00776c", "#ae4529", "#345dae"


def number(x):
    return f"{x:+.2f}".replace("-", "−")


class Figure:
    def __init__(self, title, desc, height):
        self.lines = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{height}" '
            f'viewBox="0 0 960 {height}" role="img">',
            f"<title>{escape(title)}</title><desc>{escape(desc)}</desc>",
            '<rect width="100%" height="100%" fill="#fbfcfd"/>',
            '<g font-family="Arial,Liberation Sans,sans-serif">']
        self.text(30, 41, title, 25, bold=True)
        self.text(30, 72, desc, 17, LIGHT)

    def text(self, x, y, label, size=16, color=INK, align="start", bold=False):
        self.lines.append(f'<text x="{x:.2f}" y="{y}" text-anchor="{align}" fill="{color}" '
                          f'font-size="{size}" font-weight="{700 if bold else 400}">{escape(label)}</text>')

    def line(self, x1, y1, x2, y2, color="#d6e0e8", width=1):
        self.lines.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" '
                          f'y2="{y2:.2f}" stroke="{color}" stroke-width="{width}"/>')

    def save(self, name):
        data = "\n".join(self.lines + ["</g></svg>", ""])
        (ROOT / "figures" / name).write_bytes(data.encode("utf-8"))


def weekly(rows):
    fig = Figure("A different tie-break reverses the average service comparison",
                 "Proxy fill rate in percentage points  ·  Reconstructed minus sales-based forecasts  ·  Same weekly budget", 603)
    def x(v):
        return 155 + (v + 3) * 101
    for t in range(-3, 3):
        fig.line(x(t), 121, x(t), 531, LIGHT if t == 0 else "#dce4e9")
        fig.text(x(t), 111, str(t).replace("-", "−"), align="middle")
    fig.text(30, 111, "Week of", bold=True)
    for j, (field, title, color) in enumerate([("archived", "Archived", RED),
                                                 ("proportional", "Proportional", GREEN)]):
        fig.text(781 + 143*j, 111, title, 16, color, "end", True)
    for i, row in enumerate(rows):
        y = 137 + i*31
        fig.text(30, y+5, row["week"][5:], 16)
        a, b = float(row["archived"]), float(row["proportional"])
        fig.line(x(a), y, x(b), y, "#acbfcc", 2.5)
        for j, (v, color) in enumerate([(a, RED), (b, GREEN)]):
            fig.lines.append(f'<circle cx="{x(v):.2f}" cy="{y}" r="5.5" fill="{color}"/>')
            fig.text(781 + 143*j, y+5, number(v), 17, color, "end")
    fig.line(30, 536, 930, 536, INK)
    fig.text(30, 572, "Mean across 13 weeks in 2025", 18, bold=True)
    for j, (field, color) in enumerate([("archived", RED), ("proportional", GREEN)]):
        v = mean(float(r[field]) for r in rows)
        fig.text(781 + 143*j, 572, number(v), 21, color, "end", True)
    fig.save("allocation_timing.svg")


def curve(rows):
    fig = Figure("The forecast and the schedule break even at different points",
                 "13 complete weeks  ·  Mean change in percentage points  ·  Positive values favor reconstruction", 493)
    def x(i):
        return 69 + i * 840 / 1500
    def y(v):
        return 286 - v*27
    for t in [-4, -2, 0, 2, 4]:
        fig.line(69, y(t), 909, y(t), LIGHT if t == 0 else "#dce4e9")
        fig.text(53, y(t)+5, str(t).replace("-", "−"), align="end")
    for i in range(0, 1501, 250):
        fig.text(x(i), 439, f"{i/1000:g}×", align="middle")
    fig.text(489, 476, "Share of the reconstructed increment added to recorded sales for evaluation",
             17, LIGHT, "middle")
    fig.line(x(1000), 136, x(1000), 411, "#bdcad3", 1.5)
    fig.text(x(1000)+9, 151, "Study proxy", 15, LIGHT)
    for key, label, color, pos in [
        ("WAPE_13", "WAPE reduction", BLUE, 82),
        ("proportional", "Proportional fill rate", GREEN, 342),
        ("archived", "Archived fill rate", RED, 658),
    ]:
        fig.line(pos, 106, pos+25, 106, color, 4)
        fig.text(pos+34, 112, label, 17, color, bold=True)
        points = " ".join(f"{x(i):.2f},{y(rows[i][key]):.2f}" for i in range(0, 1501, 5))
        fig.lines.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="3"/>')
        for i in range(1, len(rows)):
            if rows[i-1][key] < 0 <= rows[i][key]:
                print(label, "first nonnegative grid point after crossing", i/1000)
                fig.lines.append(f'<circle cx="{x(i):.2f}" cy="{y(0)}" r="5" fill="{color}"/>')
                fig.text(x(i)-6, y(0)-15, f"{i/1000:g}×", 16, color, "end", True)
    fig.save("demand_path.svg")


if __name__ == "__main__":
    results = run()
    with TABLE.open(encoding="utf-8", newline="") as f:
        weeks = [r for r in csv.DictReader(f) if float(r["multiplier"]) == 1]
    with TABLE.with_name("demand_path.csv").open(encoding="utf-8", newline="") as f:
        grid = [{k: float(v) for k, v in r.items()} for r in csv.DictReader(f)]
    if (len(grid) != 1501 or any(r["multiplier"] != i/1000 or
            not all(math.isfinite(v) for v in r.values()) for i, r in enumerate(grid))):
        raise ValueError("Incomplete grid")
    for m, expected in results.items():
        item = grid[round(1000*m)]
        for key, v in zip(("WAPE_13", "re_solved", "proportional", "archived"), expected):
            if abs(v - item[key]) > 2e-9:
                raise ValueError(f"Weekly means and grid differ at {m}, {key}")
    weekly(weeks)
    curve(grid)
