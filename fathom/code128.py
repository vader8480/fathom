"""Code 128 barcodes (code set B, with code set C for runs of digits), standard library only.

``modules(text)`` returns the bar pattern as a list of ``(is_bar, width)`` runs in modules, start
code to stop code, without the quiet zones (at least 10 modules each side when drawn). Printable
ASCII only (space to ``~``); anything else raises ``ValueError``.
"""

from __future__ import annotations

from typing import List, Tuple

# Bar / space widths of the 107 symbols (values 0..105, then stop at 106).
PATTERNS = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
    "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
    "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
    "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
    "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
    "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
    "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
    "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
    "114131", "311141", "411131", "211412", "211214", "211232", "2331112",
)
START_B, START_C, CODE_B, CODE_C, STOP = 104, 105, 100, 99, 106
QUIET = 10


def _digits_run(text: str, i: int) -> int:
    n = i
    while n < len(text) and text[n].isdigit() and text[n].isascii():
        n += 1
    return n - i


def values(text: str) -> List[int]:
    """Symbol values for ``text`` including start, checksum and stop."""
    if not text:
        raise ValueError("nothing to encode")
    for ch in text:
        if not 32 <= ord(ch) <= 126:
            raise ValueError("Code 128 takes printable ASCII only")
    out: List[int] = []
    i = 0
    mode = ""
    while i < len(text):
        run = _digits_run(text, i)
        # Code set C (two digits per symbol) pays off for 4+ digits at either end, 6+ in the middle.
        if run >= 4 and (run >= 6 or i == 0 or i + run == len(text)):
            if mode != "C":
                out.append(START_C if not out else CODE_C)
                mode = "C"
            for k in range(i, i + run // 2 * 2, 2):
                out.append(int(text[k:k + 2]))
            i += run // 2 * 2
            continue
        if mode != "B":
            out.append(START_B if not out else CODE_B)
            mode = "B"
        out.append(ord(text[i]) - 32)
        i += 1
    check = out[0] + sum(v * n for n, v in enumerate(out[1:], 1))
    return out + [check % 103, STOP]


def modules(text: str) -> List[Tuple[bool, int]]:
    runs: List[Tuple[bool, int]] = []
    for v in values(text):
        for n, w in enumerate(PATTERNS[v]):
            runs.append((n % 2 == 0, int(w)))
    return runs


def width(text: str) -> int:
    """Symbol width in modules, without quiet zones."""
    return sum(w for _, w in modules(text))
