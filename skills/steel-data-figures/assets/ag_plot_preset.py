"""A/G project overrides for the existing steel-data-figures Matplotlib tools."""

from contextlib import contextmanager
from math import isfinite

import matplotlib as mpl
from matplotlib.transforms import nonsingular

from _common import atomic_write_bytes, checked_output_file, emit_json
from figure_export import export_figure
from font_support import font_rc
from style_presets import style_context


COLORS = {"A": "#173E6C", "G": "#B65242"}
MARKERS = {"A": "o", "G": "s"}
LINESTYLES = {"uncharged": "-", "charged": "--"}
WIDTHS_MM = {"single": 85, "double": 170}
LATIN_GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 κγθΔ−±°²·%"
SCATTER_EDGE_FRACTION = 0.08
XRD_INSET_HEADROOM = 0.15
XRD_PEAK_LABEL_Y = 0.922
DUCTILITY_LOSS_LABELS = {
    "relative": {"journal_en": "Relative ductility loss, I_HE (%)", "thesis_zh": "相对延性损失, I_HE (%)"},
    "absolute": {"journal_en": "Ductility loss, ΔEL (pp)", "thesis_zh": "延性损失, ΔEL (pp)"},
}
TDS_CORRECTED_STYLE = {"linestyle": "none", "marker": "o", "markerfacecolor": "none",
                       "markersize": 1.9, "markeredgewidth": 0.45, "alpha": 0.64, "zorder": 3}
TDS_TOTAL_FIT_STYLE = {"linestyle": "-", "color": "#202020", "linewidth": 1.15, "zorder": 4}
COMMON_RC = {
    "axes.spines.top": True, "axes.spines.right": True,
    "axes.spines.bottom": True, "axes.spines.left": True, "axes.grid": False,
    "xtick.direction": "in", "ytick.direction": "in",
    "xtick.top": False, "ytick.right": False, "xtick.bottom": True, "ytick.left": True,
    "xtick.major.top": False, "xtick.minor.top": False,
    "ytick.major.right": False, "ytick.minor.right": False,
    "xtick.labeltop": False, "ytick.labelright": False,
    "xtick.minor.visible": True, "ytick.minor.visible": True,
    "legend.frameon": False, "savefig.dpi": 600,
}


def figure_size(width, height_mm):
    return WIDTHS_MM[width] / 25.4, height_mm / 25.4


def pad_scatter_limits(ax, leftmost, rightmost):
    """Keep at least 5% of a linear x-axis clear at both ends; include display offsets."""
    if ax.get_xscale() != "linear" or not (isfinite(leftmost) and isfinite(rightmost) and leftmost <= rightmost):
        raise ValueError("Scatter padding requires finite ordered limits on a linear x-axis")
    left, right = nonsingular(leftmost, rightmost)
    gap = SCATTER_EDGE_FRACTION * (right - left) / (1 - 2 * SCATTER_EDGE_FRACTION)
    return ax.set_xlim(left - gap, right + gap)


def style_stacked_xrd(ax, inset=None, *, ylabel="Intensity (a.u.)"):
    """Hide stacked intensity ticks; reserve the top 15% of the inset for labels."""
    ax.set_ylabel(ylabel)
    for axis in (ax,) if inset is None else (ax, inset):
        axis.tick_params(axis="y", which="both", left=False, right=False, labelleft=False, labelright=False)
    if inset is not None:
        low, high = inset.get_ylim()  # Caller sets the extent of the inset spectra first.
        inset.set_ylim(low, low + (high - low) / (1 - XRD_INSET_HEADROOM))


def series_style(plate, *, state=None, hydrogen="uncharged"):
    """A/G has distinct colors and shapes. S0/SA has distinct marker fill."""
    if state not in (None, "S0", "SA"):
        raise ValueError(f"Unknown material state: {state}")
    color = COLORS[plate]
    return {"color": color, "marker": MARKERS[plate], "linestyle": LINESTYLES[hydrogen],
            "markerfacecolor": "none" if state == "S0" else color, "markeredgecolor": color}


def require_font(text, families=None, *, shared_font_path=None):
    _, report = font_rc(text, candidates=families, shared_font_path=shared_font_path)
    if report["status"] != "ready":
        raise RuntimeError(f"Font probe {report['status']} for {families or 'Chinese fonts'}: "
                           f"{report['missing_characters']!r}")
    return report


@contextmanager
def ag_style(mode, *, font_text="", shared_font_path=None):
    """Reuse the shared detector and locally override the existing steel style."""
    if mode not in ("journal_en", "thesis_zh"):
        raise ValueError(f"Unknown A/G preset mode: {mode}")
    family = "Arial" if mode == "journal_en" else "Times New Roman"
    latin_text = font_text if mode == "journal_en" else "".join(c for c in font_text if ord(c) < 0x2000)
    latin = require_font(LATIN_GLYPHS + latin_text, [family], shared_font_path=shared_font_path)
    probes = {"latin": latin}
    stack = [latin["selected_family"]]
    if mode == "thesis_zh":
        zh_text = "".join(c for c in font_text if ord(c) >= 0x3000) or "材料 应力 应变 氢脆"
        chinese = require_font(zh_text, shared_font_path=shared_font_path)
        probes["chinese"] = chinese
        stack.append(chinese["selected_family"])
    overrides = {**COMMON_RC, "font.family": stack, "mathtext.fontset": "custom",
                 "mathtext.rm": family, "mathtext.it": f"{family}:italic",
                 "mathtext.bf": f"{family}:bold", "mathtext.sf": family}
    with style_context("steel", font_text=font_text or LATIN_GLYPHS, shared_font_path=shared_font_path):
        with mpl.rc_context(overrides):
            yield probes


def export_ag_figure(fig, base, *, delivery, caption=None, provenance=None):
    """Export at fixed size. The caller supplies and retains its plotting script."""
    if delivery == "draft":
        return export_figure(fig, base, formats=("png",), dpi=600, write_manifest=False)
    if delivery != "pub":
        raise ValueError(f"Unknown A/G delivery mode: {delivery}")
    if not caption or not caption.strip():
        raise ValueError("pub requires a caption identifying data origin and plotting choices")

    from render_qa import audit_rendered_figure

    stem = str(base)
    caption_path = checked_output_file(stem + ".caption.txt")
    qa_path = checked_output_file(stem + ".render-qa.json")
    qa = audit_rendered_figure(fig)
    report = export_figure(fig, base, formats=("png", "pdf"), dpi=600, grayscale_preview=True,
                           write_manifest=False)
    atomic_write_bytes(caption_path, (caption.rstrip() + "\n").encode("utf-8"))
    emit_json({"render_qa": qa, "provenance": provenance, "export": report["settings"]}, output=qa_path)
    return report
