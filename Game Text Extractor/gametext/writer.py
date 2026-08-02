"""Renders walked scenario items into a readable transcript."""

from .scenario import Choice, Line, Note

_RULE = "=" * 78
_THIN = "-" * 78


def _header(title, stats):
    lines = [_RULE, title, _RULE, ""]
    for key, value in stats.items():
        lines.append(f"{key}: {value}")
    lines.extend(["", _RULE, ""])
    return lines


def render(items, title, stats, show_voice=False):
    """Return the transcript as a list of output lines."""
    out = _header(title, stats)
    route = None
    source = None

    for item in items:
        if isinstance(item, Note):
            out.extend(["", _THIN, item.text, _THIN, ""])
            # Force the next line to reprint its route and source headings.
            route = source = object()
            continue

        if isinstance(item, Choice):
            out.extend(["", _THIN, "CHOICE — the game branches here:"])
            for index, target in enumerate(item.targets, 1):
                out.append(f"  {index}. route '{target}'")
            out.extend([
                "Each route is transcribed below, marked with its route name.",
                _THIN,
                "",
            ])
            continue

        if item.route != route:
            route = item.route
            label = f"ROUTE: {route}" if route else "MAIN STORY"
            out.extend(["", _THIN, label, _THIN, ""])

        if item.source != source:
            source = item.source
            out.extend([f"[{source}]", ""])

        if item.speaker:
            body = f"{item.speaker}: {item.text}"
        else:
            body = item.text

        if show_voice and item.voice:
            body += f"    ({item.voice})"

        out.extend([body, ""])

    return out


def write(path, items, title, stats, show_voice=False):
    """Write the transcript to ``path`` as UTF-8 and return the line count."""
    lines = render(items, title, stats, show_voice=show_voice)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines).rstrip() + "\n")
    return len(lines)
