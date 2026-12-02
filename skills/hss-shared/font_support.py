"""One maintained font probe for steel figures. No rcParams mutation or installs.

Project implementation, 2026-11-02. Font coverage is checked against the local
FreeType charmap; it is not a guarantee of every mathtext or shaping operation.
"""
from __future__ import annotations
import hashlib
from pathlib import Path

VERSION = '0.1.0'
DEFAULT_TEXT = '材料应力应变 氢脆 κ γ α β μ σ − ± ° 0123456789 MPa'
DEFAULT_FAMILIES = ('Microsoft YaHei', 'Noto Sans CJK SC', 'Source Han Sans SC',
                    'SimHei', 'SimSun', 'Arial Unicode MS', 'DejaVu Sans')


def probe_fonts(text=None, *, candidates=None):
    """Inspect available named fonts and choose the best actual glyph coverage.

    ``candidates=[]`` intentionally probes no fonts, useful for environment
    diagnostics. Unknown glyphs remain visible in the report, never certified.
    """
    text = DEFAULT_TEXT if text is None else text
    if not isinstance(text, str):
        raise TypeError('font text must be a string')
    text.encode('utf-8')
    names = list(DEFAULT_FAMILIES if candidates is None else candidates)
    if not all(isinstance(x, str) and x.strip() for x in names):
        raise ValueError('font candidates must be nonempty family names')
    codepoints = sorted({ord(c) for c in text if not c.isspace()})
    here = Path(__file__).resolve()
    report = {'status': 'no_font_found', 'selected_family': None,
              'selected_path': None, 'font_stack': ['DejaVu Sans'],
              'missing_characters': ''.join(chr(c) for c in codepoints),
              'required_codepoints': codepoints, 'inspected': [],
              'implementation': {'path': str(here), 'version': VERSION,
                                 'sha256': hashlib.sha256(here.read_bytes()).hexdigest()},
              'limits': ['Local font charmap only; final rendering and mathtext still require inspection.']}
    try:
        from matplotlib import font_manager
        from matplotlib.ft2font import FT2Font
    except ImportError:
        report['status'] = 'dependency_unavailable'
        return report
    entries = font_manager.fontManager.ttflist
    found = []
    for order, name in enumerate(dict.fromkeys(names)):
        matches = [f for f in entries if f.name.casefold() == name.casefold()]
        matches.sort(key=lambda f: (f.style != 'normal', str(f.weight) not in ('normal', '400'), f.fname))
        if not matches:
            report['inspected'].append({'family': name, 'status': 'not_installed'})
            continue
        item = matches[0]
        try:
            coverage = FT2Font(item.fname).get_charmap()
            missing = [c for c in codepoints if c not in coverage]
        except (OSError, RuntimeError, ValueError) as exc:
            report['inspected'].append({'family': item.name, 'status': 'unreadable', 'reason': str(exc)})
            continue
        result = {'family': item.name, 'path': str(Path(item.fname).resolve()),
                  'status': 'ready' if not missing else 'coverage_incomplete',
                  'missing_characters': ''.join(chr(c) for c in missing)}
        report['inspected'].append(result)
        found.append((len(missing), order, result))
    if found:
        _, _, chosen = min(found, key=lambda item: item[:2])
        stack = list(dict.fromkeys([chosen['family'], 'DejaVu Sans']))
        report.update(status=chosen['status'], selected_family=chosen['family'],
                      selected_path=chosen['path'], font_stack=stack,
                      missing_characters=chosen['missing_characters'])
    return report


def font_rc(text=None, *, candidates=None):
    """Return a local rc dictionary and the probe; caller chooses its context."""
    report = probe_fonts(text, candidates=candidates)
    return {'font.family': 'sans-serif', 'font.sans-serif': report['font_stack'],
            'axes.unicode_minus': True, 'mathtext.fontset': 'dejavusans'}, report
