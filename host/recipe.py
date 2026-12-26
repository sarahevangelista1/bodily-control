"""
Reading a run recipe.

A recipe is a plain text file that a scientist edits in any text editor. It is
the only thing they need to touch to run a different experiment. The format is
a small subset of YAML, and this file reads it without any installed library,
so the program works on a fresh laptop with nothing but Python.

Supported, which is all the recipe needs:
    key: value                 numbers, text, true/false, "none"
    key:                       a block, whose contents are indented
      inner: value
    key: {a: 1, b: 2}          a short block written on one line
    # comments and blank lines are ignored
"""


def _parse_scalar(text):
    text = text.strip().strip('"').strip("'")
    low = text.lower()
    if low in ("none", "null", ""):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text


def _parse_list(text):
    """Turn '[24, 36]' into [24, 36]."""
    body = text.strip()[1:-1]
    return [_parse_scalar(piece) for piece in body.split(",") if piece.strip()]


def _parse_inline_map(text):
    """Turn '{amplitude_pct: 10, cycles_per_min: 15}' into a dict."""
    body = text.strip()[1:-1]
    out = {}
    for piece in _split_inline(body):
        if not piece.strip():
            continue
        if ":" not in piece:
            raise ValueError("expected 'key: value' inside { }, got %r" % piece)
        key, value = piece.split(":", 1)
        value = value.strip()
        out[key.strip()] = _parse_list(value) if value.startswith("[") else _parse_scalar(value)
    return out


def _split_inline(body):
    """Split on commas that are not inside brackets."""
    pieces, depth, current = [], 0, ""
    for ch in body:
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        if ch == "," and depth == 0:
            pieces.append(current)
            current = ""
        else:
            current += ch
    pieces.append(current)
    return pieces


def loads(text):
    """Parse recipe text into nested dictionaries."""
    root = {}
    # stack of (indent_column, dict_we_are_filling)
    stack = [(-1, root)]

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue

        indent = len(line) - len(line.lstrip())
        if ":" not in line:
            raise ValueError("line %d is not 'key: value': %r" % (lineno, raw))

        key, value = line.strip().split(":", 1)
        key = key.strip()
        value = value.strip()

        while stack and indent <= stack[-1][0]:
            stack.pop()
        if not stack:
            raise ValueError("line %d is indented wrongly" % lineno)
        parent = stack[-1][1]

        if value == "":
            child = {}
            parent[key] = child
            stack.append((indent, child))
        elif value.startswith("{"):
            parent[key] = _parse_inline_map(value)
        elif value.startswith("["):
            parent[key] = _parse_list(value)
        else:
            parent[key] = _parse_scalar(value)

    return root


def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return loads(handle.read())


# --- turning a recipe into something the program can trust -------------------

REQUIRED = ["run_name", "duration_hours", "temperature_c"]


def validate(recipe):
    """Return a list of problems. An empty list means the recipe is usable.

    Catching a bad recipe here, before anything is switched on, is the whole
    point: a typo should stop the run in the first second, not ruin a
    forty-eight hour experiment.
    """
    problems = []

    for key in REQUIRED:
        if key not in recipe:
            problems.append("missing '%s'" % key)

    temp = recipe.get("temperature_c")
    if isinstance(temp, (int, float)) and not (20 <= temp <= 45):
        problems.append("temperature_c %s is outside the safe range 20-45" % temp)

    if not any(k.startswith("chamber_") for k in recipe):
        problems.append("no chambers defined, expected chamber_A and chamber_B")

    for name, settings in chambers(recipe):
        strain = settings.get("strain")
        if isinstance(strain, dict):
            amp = strain.get("amplitude_pct")
            rate = strain.get("cycles_per_min")
            if not isinstance(amp, (int, float)) or not 0 <= amp <= 30:
                problems.append("%s: amplitude_pct %s is outside 0-30" % (name, amp))
            if not isinstance(rate, (int, float)) or not 0 < rate <= 60:
                problems.append("%s: cycles_per_min %s is outside 1-60" % (name, rate))
        elif strain is not None:
            problems.append("%s: strain should be 'none' or {amplitude_pct, cycles_per_min}" % name)

    for name, settings in chambers(recipe):
        dosing = settings.get("dosing")
        if isinstance(dosing, dict):
            at = dosing.get("at_hours")
            if not isinstance(at, list) or not at:
                problems.append("%s: dosing.at_hours should be a list like [24, 36]" % name)
            if "ml" in dosing:
                millilitres = dosing.get("ml")
                if not isinstance(millilitres, (int, float)) or not 0 < millilitres <= 50:
                    problems.append("%s: dosing.ml %s is outside 0-50" % (name, millilitres))
                rate = dosing.get("pump_ul_per_s", 100)
                if not isinstance(rate, (int, float)) or rate <= 0:
                    problems.append("%s: dosing.pump_ul_per_s %s should be positive" % (name, rate))
                elif isinstance(millilitres, (int, float)) and millilitres * 1000.0 / rate > 60:
                    problems.append("%s: %s ml at %s uL/s would run the pump over 60 s"
                                    % (name, millilitres, rate))
            else:
                seconds = dosing.get("pump_seconds")
                if not isinstance(seconds, (int, float)) or not 0 < seconds <= 60:
                    problems.append("%s: dosing needs either ml or pump_seconds" % name)
        elif dosing is not None:
            problems.append("%s: dosing should be 'none' or {at_hours, pump_seconds}" % name)

    imaging = recipe.get("imaging")
    if isinstance(imaging, dict):
        every = imaging.get("every_minutes")
        if not isinstance(every, (int, float)) or every <= 0:
            problems.append("imaging.every_minutes %s should be a positive number" % every)
    for name, settings in chambers(recipe):
        dosing = settings.get("dosing")
        duration = recipe.get("duration_hours")
        if isinstance(dosing, dict) and isinstance(duration, (int, float)):
            for hour in dosing.get("at_hours", []):
                if hour >= duration:
                    problems.append("%s: dose at %s h is after the run ends at %s h"
                                    % (name, hour, duration))
                                
    return problems


def chambers(recipe):
    """Yield (letter, settings) for each chamber in the recipe, A first."""
    for key in sorted(recipe):
        if key.startswith("chamber_") and isinstance(recipe[key], dict):
            yield key.replace("chamber_", ""), recipe[key]


def dose_milliseconds(dosing):
    """How long to run the dosing pump, from whichever way the recipe said it.

    A scientist thinks in millilitres, not in seconds of pump time, so the
    recipe takes a volume and the pump's calibrated rate converts it. Saying it
    in seconds still works, for calibrating the pump in the first place.
    """
    if "ml" in dosing:
        rate = float(dosing.get("pump_ul_per_s", 100))
        return int(float(dosing["ml"]) * 1000.0 / rate * 1000.0)
    return int(float(dosing["pump_seconds"]) * 1000)
