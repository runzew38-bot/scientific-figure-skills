"""Resolve the single maintained hss-shared font probe without ancestor search."""
from __future__ import annotations
import importlib.util
from pathlib import Path


def shared_font_module(shared_font_path=None):
    if shared_font_path is not None:
        target = Path(shared_font_path).expanduser().resolve()
        if target.is_dir():
            target = target / 'font_support.py'
    else:
        skill = Path(__file__).resolve().parents[1]
        if skill.parent.name == 'skills' and skill.parent.parent.name in {'.codex', '.agents'}:
            target = skill.parents[2] / '.agents/skills/hss-shared/font_support.py'
        elif skill.parent.name == '09-visualization' and (skill.parent.parent / 'manifest.json').is_file():
            target = skill.parent.parent / 'shared/font_support.py'
        elif skill.name == 'candidate' and skill.parent.name == 'steel-data-figures' and skill.parent.parent.name == 'snapshots':
            # An exact sibling candidate, never an ancestor's live source tree.
            target = skill.parent.parent / 'hss-shared/candidate/font_support.py'
        else:
            raise FileNotFoundError('Cannot resolve hss-shared font probe; pass shared_font_path explicitly')
    if not target.is_file():
        raise FileNotFoundError(f'hss-shared font probe is missing: {target}')
    spec = importlib.util.spec_from_file_location('hss_shared_font_probe', target)
    if spec is None or spec.loader is None:
        raise ImportError(f'Cannot load font probe: {target}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def font_rc(text=None, *, shared_font_path=None, candidates=None):
    return shared_font_module(shared_font_path).font_rc(text, candidates=candidates)
