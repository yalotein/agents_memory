"""WCAG contrast and colour-vision separation check for the merged red token set (31-frontend-tokens-and-rules.md, section 2).

Run: python3 -I contrast_check.py     (prints markdown tables; exits 1 if any gated pair fails)
Contrast: WCAG 2.x relative luminance. Separation: CIE76 delta E after simulating protanopia, deuteranopia
and tritanopia with the Machado, Oliveira and Fernandes (2009) severity-1.0 matrices in linear RGB.
The simulation is an approximation: it gates token choices, it does not replace a test with real users.
"""

import sys

T = {
    "dark": dict(
        bg="#000000",
        bgSecondary="#111111",
        bgTertiary="#1A1A1A",
        bgSurface="#222222",
        textPrimary="#FFFFFF",
        textSecondary="#A0A0A0",
        textMuted="#8A8A8A",
        border="#333333",
        borderStrong="#7A7A7A",
        accent="#FF4D4D",
        accentHover="#E63B3B",
        accentMuted="#3D0F12",
        accentText="#FF8A80",
        onAccent="#000000",
        link="#5B9AA0",
        linkHover="#7FB8BE",
        error="#B27AFF",
        onError="#000000",
        success="#22C55E",
        warning="#F59E0B",
        warningFill="#F59E0B",
        onWarningFill="#000000",
        focusRing="#FFFFFF",
        stanceSupport="#99CCFF",
        onStanceSupport="#000000",
        stanceOppose="#FFFFFF",
        stanceNeutral="#A0A0A0",
    ),
    "light": dict(
        bg="#F5F5F0",
        bgSecondary="#EAEAE5",
        bgTertiary="#E0E0DB",
        bgSurface="#FFFFFF",
        textPrimary="#1A1A1A",
        textSecondary="#555555",
        textMuted="#606060",
        border="#D0D0CB",
        borderStrong="#73736E",
        accent="#C20F2C",
        accentHover="#A00C24",
        accentMuted="#F7DADA",
        accentText="#9B0E24",
        onAccent="#FFFFFF",
        link="#2C6B71",
        linkHover="#1F5257",
        error="#6D28D9",
        onError="#FFFFFF",
        success="#0F6B31",
        warning="#8A4A00",
        warningFill="#F59E0B",
        onWarningFill="#000000",
        focusRing="#000000",
        stanceSupport="#1F5FAD",
        onStanceSupport="#FFFFFF",
        stanceOppose="#1A1A1A",
        stanceNeutral="#555555",
    ),
}
BGS = ["bg", "bgSecondary", "bgTertiary", "bgSurface"]
TEXT = [
    "textPrimary",
    "textSecondary",
    "textMuted",
    "accentText",
    "link",
    "linkHover",
    "error",
    "success",
    "warning",
]
EDGE = [
    "borderStrong",
    "accent",
    "error",
    "focusRing",
    "stanceSupport",
    "stanceOppose",
    "stanceNeutral",
]
# (foreground, background, minimum, use)
FIXED = [
    ("onAccent", "accent", 4.5, "primary button label"),
    ("onAccent", "accentHover", 4.5, "primary button label, hover and pressed"),
    ("onError", "error", 4.5, "destructive button label, hover and pressed fill"),
    ("onWarningFill", "warningFill", 4.5, "text and icon on a warning banner, PAUSED badge"),
    (
        "onStanceSupport",
        "stanceSupport",
        4.5,
        "nothing today; kept so a label may sit on the support fill",
    ),
    ("bg", "textPrimary", 4.5, "inverse label on a selected chip or segment"),
    ("textPrimary", "accentMuted", 4.5, "text on the selected row and the now-speaking block"),
    (
        "textSecondary",
        "accentMuted",
        4.5,
        "meta text on the selected row and the now-speaking block",
    ),
    ("textMuted", "accentMuted", 4.5, "timestamp on the selected row"),
    ("accentText", "accentMuted", 4.5, "red label on the wash"),
    ("link", "accentMuted", 4.5, "link inside a selected row"),
    ("accent", "accentMuted", 3.0, "accent border and bar against the wash"),
    ("borderStrong", "accentMuted", 3.0, "control boundary inside a selected row"),
    ("error", "accentMuted", 3.0, "error icon inside a selected row"),
    ("success", "accentMuted", 3.0, "success icon inside a selected row"),
    ("warning", "accentMuted", 3.0, "warning icon inside a selected row"),
    ("stanceSupport", "accentMuted", 3.0, "support rail on the now-speaking block"),
    ("stanceNeutral", "accentMuted", 3.0, "neutral rail on the now-speaking block"),
    ("focusRing", "accentMuted", 3.0, "focus ring on a selected row"),
    ("warning", "bg", 3.0, "2px border of a warning banner on the page"),
]
# The focus ring sits 2px outside the control, so it is judged against the surface behind it (gated above),
# not against the control's own fill. The three ring-on-fill rows are printed so nobody draws the ring inset.
INFO = [
    ("border", "bg"),
    ("border", "bgSurface"),
    ("border", "bgTertiary"),
    ("warningFill", "bg"),
    ("#FFFFFF", "accent"),
    ("focusRing", "accent"),
    ("focusRing", "accentHover"),
    ("focusRing", "error"),
]
SEPARATE = [  # (a, b, gated)
    ("accent", "error", True),
    ("accentHover", "error", True),
    ("accentText", "error", True),
    ("stanceSupport", "stanceOppose", True),
    ("stanceSupport", "stanceNeutral", True),
    ("stanceOppose", "stanceNeutral", True),
    ("accent", "stanceSupport", True),
    ("error", "stanceSupport", True),
    ("error", "link", True),
    ("accent", "warningFill", True),
    ("accent", "success", False),
    ("accent", "warning", False),
    ("success", "warning", False),
    ("success", "link", False),
    ("link", "stanceSupport", False),
    ("error", "warning", False),
]
CVD = {
    "normal": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    "protan": [
        [0.152286, 1.052583, -0.204868],
        [0.114503, 0.786281, 0.099216],
        [-0.003882, -0.048116, 1.051998],
    ],
    "deutan": [
        [0.367322, 0.860646, -0.227968],
        [0.280085, 0.672501, 0.047413],
        [-0.011820, 0.042940, 0.968881],
    ],
    "tritan": [
        [1.255528, -0.076749, -0.178779],
        [-0.078411, 0.930809, 0.147602],
        [0.004733, 0.691367, 0.303900],
    ],
}


def rgb(h):
    h = h.lstrip("#")
    return [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]


def lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lum(h):
    r, g, b = (lin(c) for c in rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def lab(h, m):
    v = [lin(c) for c in rgb(h)]
    r, g, b = (min(1, max(0, sum(m[i][j] * v[j] for j in range(3)))) for i in range(3))
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def delta_e(a, b, m):
    return sum((p - q) ** 2 for p, q in zip(lab(a, m), lab(b, m))) ** 0.5


# self-check against published values before trusting anything below
assert abs(ratio("#FFFFFF", "#000000") - 21) < 1e-9
assert abs(ratio("#777777", "#FFFFFF") - 4.48) < 0.01
assert (
    abs(ratio("#666666", "#000000") - 3.66) < 0.01
)  # the reference textMuted failure both specs report

failed = 0
for name, t in T.items():
    print(
        f"\n### {name}: text on the four backgrounds (needs 4.5)\n| Token | Hex | on bg | on bgSecondary | on bgTertiary | on bgSurface |\n|---|---|---|---|---|---|"
    )
    for fg in TEXT:
        rs = [ratio(t[fg], t[b]) for b in BGS]
        failed += sum(r < 4.5 for r in rs)
        print(
            f"| {fg} | {t[fg]} | "
            + " | ".join(f"{r:.2f}{'' if r >= 4.5 else ' FAIL'}" for r in rs)
            + " |"
        )
    print(
        f"\n### {name}: boundaries and marks on the four backgrounds (needs 3.0)\n| Token | Hex | on bg | on bgSecondary | on bgTertiary | on bgSurface |\n|---|---|---|---|---|---|"
    )
    for fg in EDGE:
        rs = [ratio(t[fg], t[b]) for b in BGS]
        failed += sum(r < 3.0 for r in rs)
        print(
            f"| {fg} | {t[fg]} | "
            + " | ".join(f"{r:.2f}{'' if r >= 3.0 else ' FAIL'}" for r in rs)
            + " |"
        )
    print(
        f"\n### {name}: fixed pairs\n| Foreground | Background | Ratio | Needs | Result | Use |\n|---|---|---|---|---|---|"
    )
    for fg, b, need, use in FIXED:
        r = ratio(t[fg], t[b])
        failed += r < need
        print(
            f"| {fg} {t[fg]} | {b} {t[b]} | {r:.2f} | {need} | {'pass' if r >= need else 'FAIL'} | {use} |"
        )
    print(f"\n### {name}: not relied on (informational, not gated)")
    for fg, b in INFO:
        print(f"| {fg} {t.get(fg, fg)} on {b} {t[b]} | {ratio(t.get(fg, fg), t[b]):.2f} |")
    print(
        f"\n### {name}: colour difference (CIE76 delta E; gated pairs need 20 or more in every column)\n| Pair | normal | protan | deutan | tritan | min | Gate |\n|---|---|---|---|---|---|---|"
    )
    for a, b, gated in SEPARATE:
        ds = [delta_e(t[a], t[b], m) for m in CVD.values()]
        bad = gated and min(ds) < 20
        failed += bad
        print(
            f"| {a} vs {b} | "
            + " | ".join(f"{d:.0f}" for d in ds)
            + f" | {min(ds):.0f} | {('FAIL' if bad else 'pass') if gated else 'not gated'} |"
        )
n = 2 * (len(TEXT) * 4 + len(EDGE) * 4 + len(FIXED) + sum(g for *_, g in SEPARATE))
print(f"\ngated checks: {n}, failures: {failed}")
sys.exit(1 if failed else 0)
