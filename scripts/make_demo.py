"""Build docs/demo.mp4 and the PNG stills from REAL CLI output.

Terminal slides are rendered from subprocess output captured at build time
(emoji swapped for ASCII markers the font can draw and blank lines
removed for legibility; every word of output is real).
No music, no third-party assets, no logos.

    pip install pillow        # plus ffmpeg on PATH
    python scripts/make_demo.py [--python /path/to/python-with-relate]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1920, 1080
BG, INK, MUTED, ACCENT, RED, AMBER, GREEN = (
    (13, 17, 28), (243, 244, 246), (156, 163, 175), (129, 140, 248),
    (248, 113, 113), (251, 191, 36), (74, 222, 128))
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONOB = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


def slide(caption: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, H - 132, W, H], fill=(3, 6, 14))
    d.rectangle([0, H - 132, W, H - 128], fill=ACCENT)
    lines = textwrap.wrap(caption, 92)
    y = H - 132 + (132 - len(lines) * 40) // 2
    for line in lines:
        w = d.textlength(line, font=font(BOLD, 31))
        d.text(((W - w) / 2, y), line, font=font(BOLD, 31), fill=(255, 255, 255))
        y += 40
    return img, d


def heading(d, text, y=64, size=54, color=INK, x=110):
    d.text((x, y), text, font=font(BOLD, size), fill=color)
    return y + size + 26


def body(d, text, y, size=34, color=MUTED, x=110, width=76, gap=14):
    for para in text.split("\n"):
        for line in textwrap.wrap(para, width) or [""]:
            d.text((x, y), line, font=font(SANS, size), fill=color)
            y += size + 12
        y += gap
    return y


def clean(text: str) -> str:
    for a, b in (("🧾 ", ""), ("🔎 ", ""), ("💥 ", ""), ("❌", "[X]"),
                 ("✅", "[ok]"), ("⚠", "[!]"), ("🔁", "[again]"),
                 ("🎯", "[one node]"), ("•", "-"), ("“", '"'), ("”", '"')):
        text = text.replace(a, b)
    return text


def terminal_slide(title, command, output, caption, max_lines=34):
    img, d = slide(caption)
    y = heading(d, title, y=44, size=44)
    lines = [f"$ {command}", ""] + [ln for ln in clean(output).split("\n") if ln.strip()]
    lines = lines[:max_lines]
    avail = (H - 160) - (y + 58) - 16
    size = max(17, min(28, avail // len(lines) - 8,
                       int((W - 240) / max(len(ln) for ln in lines) / 0.602)))
    d.rounded_rectangle([80, y, W - 80, H - 160], 18, fill=(6, 9, 18),
                        outline=(55, 65, 81), width=2)
    for i, c in enumerate(((248, 113, 113), (251, 191, 36), (74, 222, 128))):
        d.ellipse([112 + i * 34, y + 18, 130 + i * 34, y + 36], fill=c)
    ty = y + 58
    for line in lines:
        color = INK
        if line.startswith("$"):
            color = GREEN
        elif "[X]" in line or "NONE ON RECORD" in line:
            color = RED
        elif "[!]" in line or "[again]" in line or "[one node]" in line:
            color = AMBER
        elif line.startswith("─"):
            color = (75, 85, 99)
        d.text((116, ty), line[:150], font=font(MONOB if line.startswith("$") else MONO, size),
               fill=color)
        ty += size + 8
    return img


def box(d, x, y, w, label, sub, color):
    d.rounded_rectangle([x, y, x + w, y + 96], 14, fill=(20, 26, 42),
                        outline=color, width=3)
    d.text((x + 18, y + 14), label, font=font(BOLD, 27), fill=INK)
    d.text((x + 18, y + 54), sub, font=font(SANS, 20), fill=MUTED)


def arrow(d, x1, y1, x2, y2, label=""):
    d.line([x1, y1, x2, y2], fill=ACCENT, width=3)
    d.polygon([(x2, y2), (x2 - 14, y2 - 7), (x2 - 14, y2 + 7)], fill=ACCENT)
    if label:
        d.text(((x1 + x2) / 2 - d.textlength(label, font=font(MONO, 17)) / 2,
                y1 - 30), label, font=font(MONO, 17), fill=MUTED)


def run_cli(py, *args):
    out = subprocess.run([py, "-m", "agentreceipts", *args], cwd=ROOT,
                         capture_output=True, text=True, check=True)
    return out.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default=sys.executable)
    args = ap.parse_args()
    slides = []  # (image, seconds, still-name or None)

    img, d = slide("AgentReceipts: a provenance graph for AI agent actions, "
                   "in one embedded Relate file.")
    d.text((110, 250), "AgentReceipts", font=font(BOLD, 118), fill=INK)
    d.rectangle([114, 400, 560, 408], fill=ACCENT)
    body(d, "Every AI agent action gets a receipt you can traverse.\n"
            "Instruction -> context -> decision -> tool call -> approval\n"
            "-> effect -> outcome -> incident.", 450, size=40, color=INK, width=64)
    body(d, "Embedded Relate by Neo4j  ·  Cypher  ·  Python  ·  no server, "
            "no API keys\nSynthetic demo data. Built Dec 11, 2026 with "
            "significant AI assistance.", 740, size=28, width=90)
    slides.append((img, 7, "title.png"))

    img, d = slide("Logs say what an agent did. They rarely say what it was "
                   "looking at, who approved it, or what else that file touched.")
    y = heading(d, "The questions logs cannot answer", size=58)
    for q, a in [
        ("Why did the agent send that quote?",
         "The rationale is in a transcript. The pricing file it read is somewhere else."),
        ("Was it approved? Was the context fresh?",
         "Approvals live in one system, files in another, tool errors in a third."),
        ("Has this exact failure happened before?",
         "Different session, different customer, same stale file. No log line joins them."),
    ]:
        y = body(d, q, y + 26, size=40, color=INK, width=80, gap=2)
        y = body(d, a, y, size=30, width=88)
    body(d, "Those are relationship questions. So the receipts are a graph.",
         y + 30, size=36, color=ACCENT, width=80)
    slides.append((img, 11, None))

    img, d = slide("One node per thing that matters. A context source is shared "
                   "across sessions - that shared node is the whole trick.")
    heading(d, "The schema", size=58)
    c = [(129, 140, 248), (34, 211, 238), (251, 191, 36), (74, 222, 128),
         (96, 165, 250), (248, 113, 113)]
    box(d, 90, 260, 260, "Session", "agent + run", c[0])
    box(d, 470, 260, 280, "Instruction", "who asked, what", c[1])
    box(d, 470, 470, 280, "ContextSource", "trust + freshness", c[2])
    box(d, 900, 365, 270, "Decision", "summary + rationale", c[3])
    box(d, 1310, 365, 270, "ToolCall", "status + approval?", c[4])
    box(d, 1310, 600, 270, "Approval", "who, verdict", (45, 212, 191))
    box(d, 90, 740, 320, "ExternalEffect", "or Artifact", c[5])
    box(d, 560, 740, 270, "Outcome", "what happened", MUTED)
    box(d, 980, 740, 270, "Incident", "pattern + loss", RED)
    arrow(d, 350, 308, 466, 308, "RECEIVED")
    arrow(d, 750, 320, 896, 390, "INSTRUCTED")
    arrow(d, 750, 500, 896, 440, "INFLUENCED")
    arrow(d, 1170, 413, 1306, 413, "CALLED")
    d.line([1445, 461, 1445, 596], fill=ACCENT, width=3)
    d.text((1460, 510), "APPROVED_BY", font=font(MONO, 17), fill=MUTED)
    body(d, "ToolCall -[:PRODUCED]-> ExternalEffect -[:RESULTED_IN]-> Outcome "
            "-[:CAUSED]-> Incident -[:SIMILAR_TO]-> Incident",
         872, size=24, color=ACCENT, x=90, width=118)
    arrow(d, 410, 788, 556, 788)
    arrow(d, 830, 788, 976, 788)
    slides.append((img, 12, "schema.png"))

    slides.append((terminal_slide(
        "One receipt, end to end", "python -m agentreceipts trace INC-201",
        run_cli(args.python, "trace", "INC-201"),
        "Start from the incident. The receipt shows a 90-day-old pricing file, "
        "an ignored CRM error, and no approval on a binding send."),
        15, "terminal-trace.png"))

    slides.append((terminal_slide(
        "Audit: five Cypher traversals", "python -m agentreceipts audit",
        run_cli(args.python, "audit"),
        "Missing approvals, stale or untrusted context, ignored errors, "
        "recurring patterns - each finding is a traversal, not a log grep.",
        max_lines=36), 15, "terminal-audit.png"))

    slides.append((terminal_slide(
        "Blast radius of one bad file",
        "python -m agentreceipts impact CTX-pricing-2025",
        run_cli(args.python, "impact", "CTX-pricing-2025"),
        "The second quote WAS approved. Approval did not fix stale context. "
        "One traversal finds both incidents: $16,800 downstream of one node."),
        13, "terminal-impact.png"))

    img, d = slide("A self-contained HTML report with the live graph and the "
                   "Cypher behind every finding. No CDN, no JavaScript.")
    heading(d, "The report judges can open", y=40, size=46)
    shot = Image.open(ROOT / "docs/report.png").convert("RGB")
    shot.thumbnail((1760, 760))
    img.paste(shot, ((W - shot.width) // 2, 140))
    slides.append((img, 10, None))

    img, d = slide("Clone, pip install relate-db, one demo command. "
                   "17 tests, a committed Relate store, honest AI disclosure.")
    y = heading(d, "Why Relate", size=58)
    y = body(d, "Embedded, single file. The graph ships inside the repo and "
                "inside the agent - no server to run, no credentials to leak.\n"
                "Real Cypher: MERGE ingest, NOT EXISTS approval checks, "
                "variable-length blast radius, pattern aggregation.\n"
                "Constraints and transactions: replaying a log never "
                "duplicates a receipt.", y + 10, size=34, color=INK, width=82)
    d.rounded_rectangle([110, y + 24, 1300, y + 210], 16, fill=(6, 9, 18),
                        outline=(55, 65, 81), width=2)
    for i, line in enumerate(["$ pip install relate-db",
                              "$ python -m agentreceipts demo",
                              "$ python -m agentreceipts report"]):
        d.text((150, y + 52 + i * 52), line, font=font(MONO, 32), fill=GREEN)
    body(d, "Fix one node, prevent the next incident.", y + 250, size=38,
         color=ACCENT, width=80)
    slides.append((img, 10, None))

    out = ROOT / "docs" / ".slides"
    out.mkdir(exist_ok=True)
    listing = []
    for i, (image, seconds, still) in enumerate(slides):
        path = out / f"slide-{i:02d}.png"
        image.save(path)
        if still:
            image.save(ROOT / "docs" / still)
        listing += [f"file '{path}'", f"duration {seconds}"]
    listing.append(f"file '{out / f'slide-{len(slides) - 1:02d}.png'}'")
    (out / "slides.txt").write_text("\n".join(listing) + "\n")
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(out / "slides.txt"),
         "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-t", str(sum(x for _, x, _ in slides)),
         "-movflags", "+faststart", str(ROOT / "docs/demo.mp4")],
        check=True, capture_output=True)
    print(f"{len(slides)} slides, {sum(s for _, s, _ in slides)}s -> docs/demo.mp4")


if __name__ == "__main__":
    main()
