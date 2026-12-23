"""Write docs/img/flow-light.svg and flow-dark.svg, the README's diagram.

uv run python tools/make_diagram.py
"""

from pathlib import Path

THEMES = {
    "light": dict(bg="#ffffff", ink="#1b1d22", muted="#5f6471", line="#d9dbe2", card="#f6f7f9",
                  veil="#3b4cca", veil_soft="#e8eafc", real="#1f7a4d", real_soft="#e3f3ea"),
    "dark": dict(bg="#0d1117", ink="#e6edf3", muted="#9198a1", line="#30363d", card="#161b22",
                 veil="#9aa6ff", veil_soft="#1e2450", real="#6fd3a0", real_soft="#14301f"),
}  # fmt: skip
W, H = 980, 300
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
ALT = (
    "You write a real name; veilgate on your computer replaces it with a label; Claude only "
    "reads the label; the answer and your files get the real name back."
)

FRENCH = {
    ALT: "Vous écrivez un vrai nom ; veilgate, sur votre ordinateur, le remplace par une étiquette ; "
    "Claude ne lit que l'étiquette ; la réponse et vos fichiers retrouvent le vrai nom.",
    "YOU WRITE": "VOUS ÉCRIVEZ",
    "your computer": "votre ordinateur",
    "detects and swaps, on your computer": "repère et remplace, chez vous",
    "no external service": "sans service extérieur",
    "CLAUDE READS": "CLAUDE LIT",
    "the model, in the cloud": "le modèle, dans le cloud",
    "the answer, and the files Claude writes, get the real values back": "la réponse et les "
    "fichiers écrits par Claude retrouvent les vraies valeurs",
}


def svg(c: dict[str, str]) -> str:
    def card(x, y, w, h, title, sub):
        return (
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{c["card"]}" '
            f'stroke="{c["line"]}"/>'
            f'<text x="{x + 20}" y="{y + 30}" font-family="{FONT}" font-size="13" '
            f'font-weight="600" fill="{c["muted"]}" letter-spacing="0.06em">{title}</text>'
            f'<text x="{x + 20}" y="{y + 50}" font-family="{FONT}" font-size="12" '
            f'fill="{c["muted"]}">{sub}</text>'
        )

    def chip(x, y, text, kind):
        fg, bg = (c["veil"], c["veil_soft"]) if kind == "veil" else (c["real"], c["real_soft"])
        shown = text.replace("&lt;", "<").replace("&gt;", ">")
        w = 8 + 7.8 * len(shown)
        return (
            f'<rect x="{x}" y="{y - 15}" width="{w:.0f}" height="22" rx="5" fill="{bg}"/>'
            f'<text x="{x + 4}" y="{y}" font-family="{MONO}" font-size="13" fill="{fg}">{text}</text>'
        )

    def mono(x, y, text):
        return f'<text x="{x}" y="{y}" font-family="{MONO}" font-size="13" fill="{c["ink"]}">{text}</text>'

    def arrow(x1, x2, y, color):
        return (
            f'<line x1="{x1}" y1="{y}" x2="{x2 - 8}" y2="{y}" stroke="{color}" stroke-width="2"/>'
            f'<path d="M{x2 - 10},{y - 6} L{x2},{y} L{x2 - 10},{y + 6} Z" fill="{color}"/>'
        )

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" '
        f'height="{H}" role="img" aria-label="{ALT}">',
        f'<rect width="{W}" height="{H}" fill="{c["bg"]}"/>',
        card(20, 40, 280, 160, "YOU WRITE", "your computer"),
        mono(40, 124, "Relance"),
        chip(106, 124, "Hélène Dupuis", "real"),
        mono(40, 150, "au"),
        chip(64, 150, "06 41 52 63 74", "real"),
        f'<rect x="350" y="70" width="280" height="100" rx="14" fill="{c["veil_soft"]}" '
        f'stroke="{c["veil"]}" stroke-width="1.5"/>',
        f'<text x="490" y="110" text-anchor="middle" font-family="{FONT}" font-size="20" '
        f'font-weight="700" fill="{c["veil"]}">veilgate</text>',
        f'<text x="490" y="134" text-anchor="middle" font-family="{FONT}" font-size="12" '
        f'fill="{c["muted"]}">detects and swaps, on your computer</text>',
        f'<text x="490" y="152" text-anchor="middle" font-family="{FONT}" font-size="12" '
        f'fill="{c["muted"]}">no external service</text>',
        card(680, 40, 280, 160, "CLAUDE READS", "the model, in the cloud"),
        mono(700, 124, "Relance"),
        chip(766, 124, "&lt;PERSON_1&gt;", "veil"),
        mono(700, 150, "au"),
        chip(724, 150, "&lt;PHONE_1&gt;", "veil"),
        arrow(300, 350, 100, c["muted"]),
        arrow(630, 680, 100, c["veil"]),
        f'<path d="M820,200 L820,250 L160,250 L160,208" fill="none" stroke="{c["real"]}" '
        f'stroke-width="2" stroke-dasharray="5 5"/>',
        f'<path d="M154,212 L160,200 L166,212 Z" fill="{c["real"]}"/>',
        f'<text x="490" y="272" text-anchor="middle" font-family="{FONT}" font-size="13" '
        f'fill="{c["real"]}">the answer, and the files Claude writes, get the real values back</text>',
        "</svg>",
    ]
    return "".join(parts)


out = Path(__file__).resolve().parent.parent / "docs" / "img"
for name, colors in THEMES.items():
    drawing = svg(colors)
    (out / f"flow-{name}.svg").write_text(drawing, encoding="utf-8")
    for english, french in FRENCH.items():
        assert f">{english}<" in drawing or f'"{english}"' in drawing, english
        drawing = drawing.replace(f">{english}<", f">{french}<")
        drawing = drawing.replace(f'"{english}"', f'"{french}"')
    (out / f"flow-{name}.fr.svg").write_text(drawing, encoding="utf-8")
print("docs/img: flow-light.svg, flow-dark.svg, flow-light.fr.svg, flow-dark.fr.svg")
