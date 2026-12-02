"""Place supplied spectrum traces, keys, and residuals on a fixed canvas."""
from __future__ import annotations

import math
from itertools import pairwise
from textwrap import wrap

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.backends.backend_agg import RendererAgg
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, MaxNLocator
import numpy as np


OBSERVED_COLOR = '#4c6070'
MODEL_COLOR = '#155776'
RESIDUAL_COLOR = '#465865'
COMPONENT_COLORS = ('#9b6237', '#477c72', '#73658b', '#6b6938', '#9a556d', '#526b92')
COMPONENT_LINETYPES = ('--', ':', '-.', (0, (5, 2, 1, 2)), (0, (1, 1, 3, 1)))


def _fit_label(value, limit, renderer, font, *, break_long_words=True):
    """Wrap long prose at the measured display width, including unspaced CJK."""
    paragraphs = []
    for paragraph in value.split('\n'):
        lines = [paragraph]
        length = len(paragraph)
        while length > 1 and '$' not in paragraph:
            width = max(renderer.get_text_width_height_descent(line, font, False)[0] for line in lines)
            if width <= limit:
                break
            length = max(1, min(length - 1, int(length * limit / width)))
            lines = wrap(paragraph, length, break_on_hyphens=False, break_long_words=break_long_words) or ['']
        if len(lines) > 1 and len(lines[-1]) < .3 * length and '$' not in paragraph:
            balanced = wrap(paragraph, math.ceil(len(paragraph) / len(lines)), break_on_hyphens=False,
                            break_long_words=break_long_words)
            if len(balanced) == len(lines) and all(renderer.get_text_width_height_descent(line, font, False)[0] <= limit
                                                   for line in balanced):
                lines = balanced
        paragraphs.extend(lines)
    return '\n'.join(paragraphs)


def _header(fig, ax, clean, renderer):
    title_font = FontProperties(size=mpl.rcParams['font.size'] + .5, weight='bold')
    badge_font = FontProperties(size=mpl.rcParams['legend.fontsize'])
    badges = '  '.join(label for field, label in [('synthetic_only', '[SYNTHETIC]'), ('diagnostic', '[DIAGNOSTIC]')]
                       if clean[field])
    left = ax.get_position().x0
    width = ax.bbox.width
    badge_width = renderer.get_text_width_height_descent(badges, badge_font, False)[0]
    title_width = max(renderer.get_text_width_height_descent(line, title_font, False)[0]
                      for line in clean['title'].split('\n'))
    second_line = badges and title_width + badge_width + renderer.points_to_pixels(8) > width
    label = _fit_label(clean['title'], width, renderer, title_font)
    title = fig.suptitle(label + ('\n ' if second_line else ''), x=left, ha='left', fontproperties=title_font)
    badge = None
    if badges:
        badge = fig.text(ax.get_position().x1, .98, badges, ha='right', va='top',
                         fontproperties=badge_font, color=OBSERVED_COLOR)
        if second_line:
            badge.set_va('bottom')
    return title, badge


def _space_tick_labels(axis, renderer, *, horizontal=False):
    """Thin just the tick locations when the finished panel cannot fit their labels."""
    locs = axis.get_majorticklocs()
    lo, hi = sorted(axis.get_view_interval())
    ticks = []
    for loc, tick in zip(locs, axis.get_major_ticks(len(locs))):
        if lo <= loc <= hi and tick.label1.get_visible():
            box = tick.label1.get_window_extent(renderer)
            start, end = (box.x0, box.x1) if horizontal else (box.y0, box.y1)
            ticks.append((start, end, loc))
    ticks.sort()
    gap = renderer.points_to_pixels(1)
    if all(left[1] + gap <= right[0] for left, right in pairwise(ticks)):
        return
    selected = [ticks[0]]
    last = ticks[-1]
    for tick in ticks[1:-1]:
        if selected[-1][1] + gap <= tick[0] and tick[1] + gap <= last[0]:
            selected.append(tick)
    if selected[-1][1] + gap <= last[0]:
        selected.append(last)
    axis.set_major_locator(FixedLocator(sorted(tick[2] for tick in selected)))


def _fit_y_label(ax, label, unit, bounds, renderer, *, keep_name=False):
    artist = ax.yaxis.label
    center = (ax.bbox.y0 + ax.bbox.y1) / 2
    available = 2 * min(center - bounds[0], bounds[1] - center)
    if artist.get_window_extent(renderer).height <= available:
        return False
    font = artist.get_fontproperties()
    line_limit = max(available, renderer.points_to_pixels(artist.get_fontsize()))
    if keep_name:
        name_width = renderer.get_text_width_height_descent(label, font, False)[0]
        line_limit = max(line_limit, name_width)
        if unit != '1' and any(renderer.get_text_width_height_descent(word, font, False)[0] > line_limit
                               for word in f'({unit})'.split()):
            heading = _fit_label(f'{label} ({unit})', ax.bbox.width, renderer, font, break_long_words=False)
            ax.set_title(heading, loc='left', pad=3, fontproperties=font, color=artist.get_color())
            artist.set_text('')
            return True
    text = label if unit == '1' else f'{label}\n({unit})'
    text = _fit_label(text, line_limit, renderer, font, break_long_words=not keep_name)
    if text == artist.get_text():
        return False
    artist.set_text(text)
    return True


def _draw_with_fitted_y_labels(fig, ax, lower, clean, renderer):
    fig.draw(renderer)
    definition = clean['y']
    if lower is ax:
        changed = _fit_y_label(ax, definition['label'], definition['unit'], (0, fig.bbox.y1), renderer)
    else:
        divider = (ax.bbox.y0 + lower.bbox.y1) / 2
        changed = _fit_y_label(ax, definition['label'], definition['unit'], (divider, fig.bbox.y1), renderer)
        residual_unit = clean['series'][0]['residual_unit']
        changed = _fit_y_label(lower, 'Residual', residual_unit, (0, divider), renderer, keep_name=True) or changed
    if changed:
        fig.draw(renderer)


def _set_key(ax, handles, labels, renderer):
    """Choose the widest key arrangement that fits above the plot."""
    if ax.get_legend() is not None:
        ax.get_legend().remove()
    font = FontProperties(size=mpl.rcParams['legend.fontsize'])
    width = ax.bbox.width
    text_width = max(1, width - renderer.points_to_pixels(font.get_size_in_points() * 3))
    labels = [_fit_label(label, text_width, renderer, font) for label in labels]
    for columns in range(min(len(handles), 8), 0, -1):
        key = ax.legend(handles, labels, loc='lower left', bbox_to_anchor=(0, 1.025),
                        ncols=columns, frameon=False, borderaxespad=0, borderpad=0,
                        handlelength=1.6, handletextpad=.48, columnspacing=1.15, prop=font)
        if key.get_window_extent(renderer).width <= width or columns == 1:
            return key, math.ceil(len(handles) / columns)
        key.remove()


def _can_shade(ax, x, components):
    """A zero-referenced tint is only useful on a short, ordered set of curves."""
    steps = np.diff(x[np.isfinite(x)])
    ymin, ymax = ax.get_ylim()
    return 0 < len(components) <= 4 and ymin < 0 < ymax and (np.all(steps > 0) or np.all(steps < 0))


def _component_tags(ax, renderer, observed, curve_lines, components):
    """Place tags in available space inside separated component regions."""
    paths = [line.get_transform().transform_path(line.get_path()) for line in curve_lines]
    observation_points = observed.get_transform().transform(observed.get_xydata())
    mx, my = observation_points.T
    interior = ax.bbox.expanded(.95, .93)
    placements = []
    tag_size = FontProperties(size=mpl.rcParams['legend.fontsize']).get_size_in_points()
    for line in components:
        xy = line.get_xydata()
        indices = np.flatnonzero(np.isfinite(xy).all(axis=1))
        if len(indices) < 2:
            break
        index = indices[np.argmax(np.abs(xy[indices, 1]))]
        x, y = xy[index]
        # Nearby peaks can share the same region. Their exterior keys stay unambiguous.
        if y == 0 or any(abs(other.get_ydata(orig=False)[index]) >= .7 * abs(y)
                         for other in components if other is not line):
            break
        tag = ax.text(x, y, line.get_label(), ha='center', va='center', color=line.get_color(),
                      fontsize=tag_size, clip_on=True, zorder=6)
        for fraction in (.42, .26, .60):
            tag.set_y(fraction * y)
            box = tag.get_window_extent(renderer).padded(renderer.points_to_pixels(1.5))
            if not (interior.contains(box.x0, box.y0) and interior.contains(box.x1, box.y1)):
                continue
            if any(box.overlaps(previous) for _, previous in placements):
                continue
            if np.any((box.x0 <= mx) & (mx <= box.x1) & (box.y0 <= my) & (my <= box.y1)):
                continue
            if any(path.intersects_bbox(box, filled=False) for path in paths):
                continue
            placements.append((tag, box))
            break
        else:
            tag.remove()
            break
    if len(placements) == len(components):
        return True
    for tag, _ in placements:
        tag.remove()
    return False


def save_component_key(fig, output, clean, component_key):
    """Save stroke samples and individual traces for an overloaded main key."""
    lines, repeated, marker_only = fig._spectrum_key
    names = {entry['key']: entry['label'] for entry in component_key}
    filename = 'component-key.svg'
    width = 9
    sheet = plt.figure(figsize=(width, 1))
    try:
        font = FontProperties(size=mpl.rcParams['legend.fontsize'])
        renderer = RendererAgg(math.ceil(sheet.bbox.width), math.ceil(sheet.bbox.height), sheet.dpi)
        text_width = renderer.points_to_pixels(width * 72 * .55)
        rows = []
        for line in lines:
            code = line.get_label()
            label = _fit_label(f'{code}   {names[code]}', text_width, renderer, font)
            row_height = max(.37, (font.get_size_in_points() * (label.count('\n') + 1) * 1.35 + 7) / 72)
            rows.append((line, code, label, row_height))
        top = .76 if repeated else .57
        height = top + sum(row[3] for row in rows) + .12
        sheet.set_size_inches(width, height)
        title = 'Spectrum component key'
        if clean['synthetic_only']:
            title += '  [SYNTHETIC]'
        if clean['diagnostic']:
            title += '  [DIAGNOSTIC]'
        sheet.text(.04, 1 - .10/height, title, va='top', fontweight='bold')
        sheet.text(.04, 1 - .32/height, 'Swatches use the main plot style. Profiles share its x range and have individual y ranges.',
                   va='top', fontproperties=font)
        if repeated:
            sheet.text(.04, 1 - .50/height, 'Some styles repeat. Use the individual profiles. Coincident traces overlap in the main plot.',
                       va='top', fontproperties=font)
        y = height - top
        for line, code, label, row_height in rows:
            handle = line
            if code in marker_only:
                handle = Line2D([], [])
                handle.update_from(line)
                handle.set_linestyle('none')
            sample = sheet.legend([handle], [label], bbox_to_anchor=(.04, (y-row_height/2)/height),
                                  loc='center left', frameon=False, borderaxespad=0, handlelength=3, prop=font)
            sample.set_gid('component-swatch-' + code)
            preview = sheet.add_axes([.70, (y-row_height+.06)/height, .25, (row_height-.12)/height])
            trace = Line2D(line.get_xdata(), line.get_ydata())
            trace.update_from(handle)
            trace.set_transform(preview.transData)
            trace.set_clip_box(None)
            trace.set_clip_path(None)
            trace.set_gid('component-trace-' + code)
            preview.add_line(trace)
            preview.set_xlim(line.axes.get_xlim())
            preview.autoscale_view(scalex=False)
            preview.set_axis_off()
            y -= row_height
        with mpl.rc_context({'svg.fonttype': 'none', 'savefig.bbox': None}):
            sheet.savefig(output/filename, format='svg')
    finally:
        plt.close(sheet)
    return {'file': filename, 'reused_encodings': repeated}


def render_spectrum(clean, layout, component_key, plot_trace, axis_label):
    """Render the spectrum on its final physical canvas before placing text."""
    r = clean['series'][0]
    has_residual = r['residual'] is not None
    focus = layout == 'residual-focus'
    size = clean.get('size_inches', (5.2, 4.4 if has_residual else 3.5))
    ratios = ([3, 2] if focus else [4, 1]) if has_residual else None
    fig, axes = plt.subplots(2 if has_residual else 1, 1, squeeze=False, sharex=has_residual,
                             figsize=size, height_ratios=ratios, layout='constrained')
    fig.get_layout_engine().set(w_pad=4/72, h_pad=3/72, hspace=.06)
    ax = axes[0, 0]
    x = r['x']
    stroke = mpl.rcParams['lines.linewidth'] / 1.4
    is_fitted = r['model'] is not None and any(a is not None and b is not None for a, b in zip(x, r['model']))
    signal_label = ('[diagnostic] ' if r['status'] == 'blocked' else '') + r['label']
    signal_style = dict(linestyle='none', marker='o', markersize=2 * stroke,
                        markerfacecolor='none', markeredgewidth=.43 * stroke) if is_fitted else {}
    observed = plot_trace(ax, x, r['y'], all_points=is_fitted, label=signal_label,
                          color=OBSERVED_COLOR, linewidth=.95 * stroke, zorder=4, **signal_style)
    primary = [observed]
    curves = [] if is_fitted else [observed]
    if is_fitted:
        model = plot_trace(ax, x, r['model'], label='Total model', color=MODEL_COLOR,
                           linewidth=1.1 * stroke, zorder=5)
        primary.append(model)
        curves.append(model)
    visible_components = []
    keys_by_encoding = {}
    marker_only = set()
    for i, (data, name) in enumerate(zip(r['components'], component_key)):
        color = COMPONENT_COLORS[i % len(COMPONENT_COLORS)]
        line_type = COMPONENT_LINETYPES[i % len(COMPONENT_LINETYPES)]
        component = plot_trace(ax, x, data['values'], label=name['key'],
                               color=color, linestyle=line_type, linewidth=.84 * stroke, zorder=3)
        component.set_gid('spectrum-component-' + name['key'])
        valid = np.isfinite(component.get_xydata()).all(axis=1)
        if valid.any():
            visible_components.append(component)
            if not (valid[:-1] & valid[1:]).any():
                line_type = 'marker-only'
                marker_only.add(name['key'])
            keys_by_encoding.setdefault((color, line_type), []).append(name['key'])
    curves.extend(visible_components)
    shade = _can_shade(ax, np.asarray(x, dtype=float), visible_components)
    if shade:
        ymin, ymax = ax.get_ylim()
        for component in visible_components:
            sx, sy = component.get_xydata().T
            ax.fill_between(sx, 0, sy, color=component.get_color(), alpha=.13, linewidth=0, zorder=1)
        ax.set_ylim(ymin, ymax)
    ax.set_ylabel(axis_label(clean['y']), labelpad=3)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=3))
    lower = axes[-1, 0]
    if has_residual:
        plot_trace(lower, x, r['residual'], label='Residual', color=RESIDUAL_COLOR, linewidth=.72 * stroke, zorder=3)
        lower.axhline(0, color='#a9b1b6', linewidth=.58 * stroke, zorder=1)
        lower.set_ylabel('Residual' if r['residual_unit'] == '1' else f"Residual\n({r['residual_unit']})", labelpad=3)
        lower.yaxis.set_major_locator(MaxNLocator(nbins=4 if focus else 2))
        ax.tick_params(axis='x', labelbottom=False)
    lower.set_xlabel(axis_label(clean['x']), labelpad=3)
    tick_size = lower.xaxis.get_major_ticks(1)[0].label1.get_fontsize()
    xbins = max(2, min(8, int(72 * size[0] / (4.5 * tick_size)) - 1))
    lower.xaxis.set_major_locator(MaxNLocator(nbins=xbins))

    renderer = RendererAgg(math.ceil(fig.bbox.width), math.ceil(fig.bbox.height), fig.dpi)
    fig.draw(renderer)
    title, badge = _header(fig, ax, clean, renderer)
    primary_labels = [line.get_label() for line in primary]
    _set_key(ax, primary, primary_labels, renderer)
    _draw_with_fitted_y_labels(fig, ax, lower, clean, renderer)
    if visible_components and not (shade and _component_tags(ax, renderer, observed, curves, visible_components)):
        repeated = [codes for codes in keys_by_encoding.values() if len(codes) > 1]
        separate_key = bool(repeated)
        if not separate_key:
            labels = primary_labels + [line.get_label() for line in visible_components]
            key, rows = _set_key(ax, primary + visible_components, labels, renderer)
            # A horizontal residual label uses one of the rows available for decoration.
            max_rows = 3 if lower.get_title(loc='left') else 4
            separate_key = rows > max_rows or key.get_window_extent(renderer).height > .28 * fig.bbox.height
        if separate_key:
            summary = Line2D([], [], color='#687681', linestyle='--')
            summary_handles = primary + [summary]
            summary_labels = primary_labels + ['Components (see key)']
            _set_key(ax, summary_handles, summary_labels, renderer)
            fig._spectrum_key = (visible_components, repeated, marker_only)
        _draw_with_fitted_y_labels(fig, ax, lower, clean, renderer)
        if separate_key and ax.get_legend().get_window_extent(renderer).x1 > fig.bbox.x1 - renderer.points_to_pixels(1):
            _set_key(ax, summary_handles, summary_labels, renderer)
            _draw_with_fitted_y_labels(fig, ax, lower, clean, renderer)
    title.set_x(ax.get_position().x0)
    if badge is not None:
        badge.set_x(ax.get_position().x1)
        if badge.get_va() == 'bottom':
            badge.set_y(title.get_window_extent(renderer).y0 / fig.bbox.height)
    fig.set_layout_engine('none')
    _space_tick_labels(ax.yaxis, renderer)
    if has_residual:
        _space_tick_labels(lower.yaxis, renderer)
    _space_tick_labels(lower.xaxis, renderer, horizontal=True)
    return fig
