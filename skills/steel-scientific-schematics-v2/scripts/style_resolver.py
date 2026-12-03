"""Resolve VisualSpec tokens to SVG presentation attributes in local millimetres."""
import math
import re

from render_errors import RenderError


def number(value):
    if not math.isfinite(value):
        raise RenderError("non-finite SVG dimension")
    if value == 0:
        return "0"
    if float(value).is_integer():
        return str(int(value))
    return repr(float(value))


class StyleResolver:
    def __init__(self, visual, viewport_scale):
        self.visual = visual
        self.pt_to_local = (25.4 / 72) / viewport_scale

    def token(self, table, name):
        try:
            return self.visual[table][name]
        except KeyError as exc:
            raise RenderError(f"undefined {table} token {name!r}") from exc

    def paint(self, node):
        style = node["style"]
        result = {k: self.token("colors", style[k]) if style[k] is not None else "none"
                  for k in ("fill", "stroke")}
        if style["line"] is not None:
            line = self.token("lines", style["line"])
            width = line["width_pt"] * self.pt_to_local
            result["stroke-width"] = number(width)
            if line["pattern"] == "dashed":
                result["stroke-dasharray"] = f"{number(4 * width)} {number(2 * width)}"
            if line["pattern"] == "dotted":
                result.update({"stroke-dasharray": f"0 {number(2 * width)}", "stroke-linecap": "round"})
        return result

    def typography(self, text=None):
        family = self.visual["typography"]["family"] if text is None else text["font_family"]
        size = self.visual["typography"]["size_pt"] if text is None else text["size_pt"]
        # Accept literal family names and comma-separated fallbacks, never CSS functions.
        if not re.fullmatch(r"""[\w '",\-]+""", family):
            raise RenderError(f"unsupported literal font family {family!r}")
        return {"font-family": family, "font-size": number(size * self.pt_to_local)}

    def hierarchy(self, ids):
        for level in ("primary", "secondary"):
            if set(ids).intersection(self.visual["hierarchy"][level]):
                return level
        return "unranked"
