# ============== [DocQA TERMINAL BANNER] ==============
# The owner's banner code (banner.py): renders "DocQA" with the pyfiglet "big" font
# when pyfiglet is installed; otherwise it falls back to the SAME art kept as a
# constant, so the banner never depends on a third-party library (PRD C9).
# Launcher.py loads THIS file and prints its output in ANSI cyan.

try:
    import pyfiglet
except ImportError:
    pyfiglet = None

# جرّب خطوط تانية: "big", "banner3", "block", "doom", "slant", "standard"
FONT = "big"

_BANNER_FALLBACK = r"""
 _____              ____
|  __ \            / __ \     /\
| |  | | ___   ___| |  | |   /  \
| |  | |/ _ \ / __| |  | |  / /\ \
| |__| | (_) | (__| |__| | / ____ \
|_____/ \___/ \___|\___\_\/_/    \_\
"""


def render_banner(name: str = "DocQA") -> str:
    """The banner text: pyfiglet when available, the embedded art otherwise."""
    if pyfiglet is not None:
        return pyfiglet.figlet_format(name, font=FONT)
    return _BANNER_FALLBACK


if __name__ == "__main__":
    print(render_banner())
