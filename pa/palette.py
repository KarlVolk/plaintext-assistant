"""Every colour on screen, defined once. The dashboard, the pager and the chat name what a thing
is (levels, HUES, the chat's colors) and point here for how it looks, so a step changed here
changes everywhere it is used.

Brightness ranks relevance, on a gray ladder that assumes a dark terminal. Colour only carries
meaning: ACTIVE (you are in it) and ATTENTION (act), plus the tags, the one thing looked for at
a glance. The two colours can be set in config.toml (`use`); whoever paints with them reads them
when drawing, not at import.
"""

BOLD, FAINT, ITALIC, STRIKE = "\033[1m", "\033[2m", "\033[3m", "\033[9m"
RESET, DEFAULT_FG = "\033[0m", "\033[39m"  # everything off; the foreground only (a background stays)


def rgb(r: int, g: int, b: int) -> str:
    return f"\033[38;2;{r};{g};{b}m"


def gray(level: int) -> str:
    return rgb(level, level, level)


# The gray ladder, brightest first
TOP = gray(255)  # a panel's title
BRIGHT = gray(228)  # what matters now
HIGH = gray(200)
NORMAL = gray(160)
MID = gray(150)
LOW = gray(110)
DARK = gray(94)  # another day, done

# Colours (Kanagawa)
ACTIVE = rgb(126, 156, 216)  # crystalBlue
ATTENTION = rgb(255, 160, 102)  # surimiOrange
TAG = rgb(196, 178, 138)  # dragonYellow
REMOVED, ADDED = "\033[31m", "\033[32m"  # a diff's lines: the terminal's own red and green, as its theme has them

PANEL = "\033[48;2;16;16;16m"  # the chat's panel: a very dark gray background


def use(active: str | None, attention: str | None) -> None:
    """The two colours from config.toml, as #rrggbb; one not given stays as it is."""
    global ACTIVE, ATTENTION
    ACTIVE, ATTENTION = hex_rgb(active) if active else ACTIVE, hex_rgb(attention) if attention else ATTENTION


def hex_rgb(code: str) -> str:
    """`#7e9cd8` → its escape."""
    if len(code) != 7 or code[0] != "#" or any(c not in "0123456789abcdefABCDEF" for c in code[1:]):
        raise ValueError(f"colour {code!r}: expected #rrggbb")
    return rgb(int(code[1:3], 16), int(code[3:5], 16), int(code[5:7], 16))
