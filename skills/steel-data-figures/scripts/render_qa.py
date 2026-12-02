"""Inspect a rendered Matplotlib figure, without changing data or layout rules.

This is project code. It complements the existing final-PDF QA and does not
authenticate measurements, select statistical tests or certify journal rules.
"""
from __future__ import annotations
import math
import warnings


def _finite_nonnegative(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f'{name} must be finite and nonnegative')
    return float(value)


def _bbox(text, renderer):
    if not text.get_visible() or not text.get_text().strip():
        return None
    bounds = text.get_window_extent(renderer).extents
    if not all(math.isfinite(float(x)) for x in bounds):
        return None
    return [float(x) for x in bounds]


def _drawn_text(fig, unavailable):
    """Follow Axis.draw's tick selection, including parent visibility.

    Text.get_visible alone is insufficient: out-of-view ticks keep it True,
    and axis('off') suppresses the parent without changing the child flag.
    Axis._update_ticks is the current Matplotlib draw-time selection method;
    if unavailable, report incomplete coverage rather than inventing flags.
    """
    from matplotlib.text import Text
    if not fig.get_visible():
        return [], []
    excluded, eligible, tick_groups = set(), set(), []
    for axes_index, ax in enumerate(fig.axes):
        if not ax.get_visible():
            excluded.update(id(t) for t in ax.findobj(match=Text))
            continue
        for direction, axis in [('x', ax.xaxis), ('y', ax.yaxis)]:
            axis_text = axis.findobj(match=Text)
            excluded.update(id(t) for t in axis_text)
            if not ax.axison or not axis.get_visible():
                continue
            eligible.update([id(axis.label), id(axis.offsetText)])
            try:
                drawn_ticks = axis._update_ticks()
            except Exception as exc:
                unavailable.append(f'{direction} tick selection unavailable: {exc}')
                continue
            major = {id(t) for t in axis.get_major_ticks()}
            for tick in drawn_ticks:
                if tick.get_visible():
                    eligible.update([id(tick.label1), id(tick.label2)])
            for side in ('label1', 'label2'):
                labels = [getattr(t, side) for t in drawn_ticks
                          if t.get_visible() and id(t) in major]
                tick_groups.append((axes_index, direction, side, labels))
    return [t for t in fig.findobj(match=Text)
            if id(t) not in excluded or id(t) in eligible], tick_groups


def audit_rendered_figure(fig, *, tolerance_px=0.5, tick_padding_px=0.0):
    """Actually draw and report missing glyphs, text bounds and adjacent ticks.

    Only adjacent labels on each same-axis tick list are compared. Inset/colorbar
    semantics and deliberate label overlaps remain a human judgement.
    """
    tolerance_px = _finite_nonnegative(tolerance_px, 'tolerance_px')
    tick_padding_px = _finite_nonnegative(tick_padding_px, 'tick_padding_px')
    flags, unavailable = [], []
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter('always')
        try:
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
        except Exception as exc:
            return {'status': 'cannot_assess', 'scientific_certification': False,
                    'flags': [], 'coverage': {'draw_succeeded': False}, 'reason': str(exc)}
    for message in sorted({str(w.message) for w in captured}):
        flags.append({'code': 'MISSING_GLYPH' if 'glyph' in message.casefold() else 'RENDER_WARNING', 'message': message})
    drawn_text, tick_groups = _drawn_text(fig, unavailable)
    width, height = float(fig.bbox.width), float(fig.bbox.height)
    text_count = 0
    for artist in drawn_text:
        try:
            bb = _bbox(artist, renderer)
        except Exception as exc:
            unavailable.append(str(exc))
            continue
        if bb is None:
            continue
        text_count += 1
        if bb[0] < -tolerance_px or bb[1] < -tolerance_px or bb[2] > width + tolerance_px or bb[3] > height + tolerance_px:
            flags.append({'code': 'TEXT_OUTSIDE_CANVAS', 'text': artist.get_text(), 'bbox_px': bb})
    comparisons = 0
    for axes_index, direction, side, ticks in tick_groups:
            labels = []
            for text in ticks:
                bb = _bbox(text, renderer)
                if bb is not None:
                    labels.append((bb, text.get_text()))
            position = 0 if direction == 'x' else 1
            labels.sort(key=lambda item: item[0][position])
            for (left, lt), (right, rt) in zip(labels, labels[1:]):
                comparisons += 1
                overlap_x = min(left[2], right[2]) - max(left[0], right[0]) + tick_padding_px
                overlap_y = min(left[3], right[3]) - max(left[1], right[1]) + tick_padding_px
                if overlap_x > tolerance_px and overlap_y > tolerance_px:
                    flags.append({'code': 'ADJACENT_TICK_OVERLAP', 'axes_index': axes_index,
                                  'axis': direction, 'side': side, 'texts': [lt, rt], 'bboxes_px': [left, right]})
    status = 'flags_require_review' if flags else 'coverage_incomplete' if unavailable else 'no_machine_flags' if text_count else 'not_applicable'
    return {'status': status, 'scientific_certification': False, 'flags': flags,
            'coverage': {'draw_succeeded': True, 'text_objects_checked': text_count,
                         'adjacent_tick_pairs_checked': comparisons, 'unavailable': unavailable},
            'canvas_px': [width, height],
            'limits': ['Only in-memory text geometry and actual draw warnings were checked.',
                       'No measurement, statistical, semantic, data-occlusion or final-PDF certification.',
                       'Review deliberate overlaps and inset/colorbar design; do not delete data to clear flags.']}


audit_layout = audit_rendered_figure
