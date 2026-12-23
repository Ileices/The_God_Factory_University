"""Calculations written in a text, worked out again. Small models explain well and calculate badly: one of them wrote that
5 GB at 2.5 MB/s take 20 minutes. Only what is certain is reported: "a / b = c" in numbers, or in units that are known."""
from __future__ import annotations

import re

_NUM = r"\d[\d,]*(?:\.\d+)?"
_UNIT = r"(?:%|[A-Za-zµΩ]{1,12}(?:/(?:s|sec|second|h|hr|hour|min|minute|m|kg|l|L)\b)?)"
_TERM = rf"[$€£]?\s?{_NUM}(?:\s?{_UNIT})?"
_OP = r"(?:[+*×·÷/−–]|-|x(?=\s?\d)|divided by|times|plus|minus)"
_SUM = re.compile(rf"(?P<left>{_TERM}(?:\s*{_OP}\s*{_TERM})+)\s*(?P<eq>=|≈|≅)\s*(?P<about>about |approximately |roughly |around |~\s?)?(?P<right>-?\s?{_TERM})")
_WARNS = re.compile(r"\b(?:wrong|mistake|incorrect|error|instead of|not correct|would (?:wrongly|incorrectly)|don't|do not|never|confus|remainder|binary|hex|octal|modulo|mod|base[- ]?\d|integer division)", re.I)
_PER = {"s": ("time", 1.0), "sec": ("time", 1.0), "second": ("time", 1.0), "h": ("time", 3600.0), "hr": ("time", 3600.0), "hour": ("time", 3600.0), "min": ("time", 60.0), "minute": ("time", 60.0)}


def _units() -> dict[str, tuple[dict[str, int], float]]:
    u: dict[str, tuple[dict[str, int], float]] = {"%": ({}, 0.01)}
    for names, f in ((("ms", "millisecond"), 1e-3), (("s", "sec", "second"), 1.0), (("min", "minute"), 60.0), (("h", "hr", "hour"), 3600.0), (("day",), 86400.0), (("week",), 604800.0)):
        for n in names:
            u[n] = u[n + "s"] = ({"time": 1}, f)
    for p, f in (("", 1.0), ("k", 1e3), ("K", 1e3), ("M", 1e6), ("G", 1e9), ("T", 1e12)):
        u[p + "B"] = ({"data": 1}, 8 * f)
        u[p + "bps"], u[p + "bit/s"], u[p + "b/s"], u[p + "B/s"] = (({"data": 1, "time": -1}, f),) * 3 + (({"data": 1, "time": -1}, 8 * f),)
        u[p + "bit"] = u[p + "bits"] = ({"data": 1}, f)
    for w, f in (("byte", 8.0), ("kilobyte", 8e3), ("megabyte", 8e6), ("gigabyte", 8e9), ("terabyte", 8e12), ("megabit", 1e6), ("gigabit", 1e9), ("kilobit", 1e3)):
        u[w] = u[w + "s"] = ({"data": 1}, f)
    for n, f in (("mm", 1e-3), ("cm", 1e-2), ("m", 1.0), ("km", 1e3), ("metre", 1.0), ("meter", 1.0), ("kilometre", 1e3), ("kilometer", 1e3), ("mile", 1609.344)):
        u[n] = ({"length": 1}, f)
        if len(n) > 2:
            u[n + "s"] = u[n]
    for n, f in (("g", 1e-3), ("kg", 1.0), ("gram", 1e-3), ("kilogram", 1.0)):
        u[n] = ({"mass": 1}, f)
    u["grams"], u["kilograms"] = u["gram"], u["kilogram"]
    return u


UNITS = _units()


def _unit(name: str) -> tuple[dict[str, int], float] | None:
    if name in UNITS:
        return UNITS[name]
    if name.lower() in UNITS and len(name) > 3:
        return UNITS[name.lower()]
    a, _, per = name.partition("/")
    if per in _PER and a in UNITS:
        dim, f = UNITS[a]
        return {**dim, "time": dim.get("time", 0) - 1}, f / _PER[per][1]
    return None


def _split(term: str) -> tuple[float, str]:
    m = re.fullmatch(rf"\s*([$€£]?)\s?(-?\s?{_NUM})\s?({_UNIT})?\s*", term)
    if not m:
        raise ValueError(term)
    return float(m.group(2).replace(",", "").replace(" ", "")), m.group(3) or m.group(1) or ""


def _work_out(nums: list[float], ops: list[str]) -> float:
    vals, rest = [nums[0]], []
    for op, n in zip(ops, nums[1:]):  # times and divided by first, from the left
        if op == "*":
            vals[-1] *= n
        elif op == "/":
            vals[-1] /= n
        else:
            rest.append(op)
            vals.append(n)
    out = vals[0]
    for op, n in zip(rest, vals[1:]):
        out += n if op == "+" else -n
    return out


def _dims(units: list, ops: list[str]) -> dict[str, int] | None:
    """The kind of quantity that comes out; None when things are added that do not belong together."""
    parts = [dict(units[0][0])]
    for op, (dim, _) in zip(ops, units[1:]):
        if op in "*/":
            for k, v in dim.items():
                parts[-1][k] = parts[-1].get(k, 0) + (v if op == "*" else -v)
        else:
            parts.append(dict(dim))
    parts = [{k: v for k, v in p.items() if v} for p in parts]
    return parts[0] if all(p == parts[0] for p in parts) else None


def _close(a: float, b: float, right: str, loose: bool, cut: bool = False) -> bool:
    """Equal as written: to the last digit that is given (zeros at the end may be rounding), or cut off instead of rounded."""
    m = re.search(r"(\d[\d,]*)(?:\.(\d+))?", right)
    whole = (m.group(1) if m else "0").replace(",", "")
    last = 10 ** -len(m.group(2)) if m and m.group(2) else 10 ** (len(whole) - len(whole.rstrip("0"))) if whole.strip("0") else 1.0
    return abs(a - b) <= max(abs(a) * (0.12 if loose else 1e-9), last * (1.0 if cut and last < 1 else 0.501))


def _show(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:.3g}"


def wrong(text: str) -> list[str]:
    """Every calculation in the text that does not come out, with what it comes out as."""
    out: list[str] = []
    body = re.sub(r"```.*?(?:```|\Z)", " ", str(text or ""), flags=re.S).replace("**", "").replace("`", "")
    for m in _SUM.finditer(body):
        start = m.end("left") - len(m.group("left").lstrip())
        before, after = body[:start].rstrip(), body[m.end():].lstrip()
        if before[-1:] in tuple("+-*×·÷/−–^(,.)_") and not re.search(r"(?:^|[\s:])\($", before) or re.search(r"[A-Za-z\d]$", body[:start]) or re.match(r"[+*×·÷/^−(]|-\s?\d|x\s?\d|\d", after):
            continue  # a piece of something longer
        a, b = max(body.rfind(c, 0, m.start()) for c in ".!?\n"), min([i for i in (body.find(c, m.end()) for c in "!?\n") if i > 0] or [len(body)])
        if _WARNS.search(body[a + 1:b][:600]):
            continue
        left, right = m.group("left"), m.group("right")
        ops = [{"divided by": "/", "÷": "/", "/": "/", "times": "*", "x": "*", "×": "*", "·": "*", "*": "*", "plus": "+", "+": "+"}.get(o, "-") for o in re.findall(rf"(?<=[\w%)])\s*({_OP})\s*(?=[$€£]?\s?\d)", left)]
        terms = re.split(rf"(?<=[\w%)])\s*{_OP}\s*(?=[$€£]?\s?\d)", left)
        try:
            nums = [_split(t) for t in terms]
            r, r_unit = _split(right)
            digits = [str(int(n)) if n == int(n) else "2" for n in [*(n for n, _ in nums), r]]
            if len(ops) != len(nums) - 1 or all(set(d) <= {"0", "1"} for d in digits) and max(map(len, digits)) > 2:  # binary
                continue
            plain = _work_out([n for n, _ in nums], ops)
        except (ValueError, ZeroDivisionError):
            continue
        loose = bool(m.group("about")) or m.group("eq") != "=" or bool(re.search(r"\b(?:about|roughly|approximately|around)\s*$", before))
        cut = "/" in ops
        if _close(plain, r, right, loose, cut) or r_unit == "%" and (_close(plain * 100, r, right, loose, cut)):
            continue
        names = [u for _, u in nums] + [r_unit]
        noun = not any(names[:-1]) and _unit(r_unit) is None  # 15 + 27 = 42 apples
        money = set(names) <= {"$", "€", "£", ""} and len(set(names) - {""}) <= 1
        if not any(names) or noun or money:
            out.append(f"\"{m.group(0).strip()}\" is wrong: it comes out as {_show(plain)}")
            continue
        units = [_unit(u) if u else ({}, 1.0) for u in names]
        if any(u is None for u in units):
            continue
        dim = _dims(units[:-1], ops)
        if dim is None or dim != {k: v for k, v in units[-1][0].items() if v}:
            continue
        val = _work_out([n * u[1] for (n, _), u in zip(nums, units)], ops) / units[-1][1]
        if not _close(val, r, right, True):  # 1,000 or 1,024: both are in use
            out.append(f"\"{m.group(0).strip()}\" is wrong: it comes out as {_show(val)}{' ' if r_unit != '%' else ''}{r_unit}")
    return list(dict.fromkeys(out))
