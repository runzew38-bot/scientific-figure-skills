"""Small, data-preserving figure recipes. No fitting or scientific certification."""
from __future__ import annotations
import argparse
import copy
import csv
import hashlib
import importlib.util
import inspect
import json
import math
import os
from pathlib import Path
import shutil
import sys

VERSION = '0.2.0'
RECIPES = {'curve-overlay', 'group-comparison', 'spectrum', 'particle-distribution', 'micrograph-panels'}
UNKNOWN = {'', 'nr', 'unknown', 'pending', '未核实', '待核实', '?'}
SPECTRUM_LAYOUT_VERSION = 1
FITTED_SPECTRUM_LAYOUTS = {'fitted', 'residual-focus'}


def text(value, field):
    if not isinstance(value, str) or value.strip().casefold() in UNKNOWN:
        raise ValueError(f'{field} needs a declared nonempty value')
    return value


def number(value, field, *, missing=False, positive=False):
    if value is None and missing:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'{field} must be a finite number' + (' or null' if missing else ''))
    if positive and value <= 0:
        raise ValueError(f'{field} must be positive')
    return float(value)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'),
                      parse_constant=lambda v: (_ for _ in ()).throw(ValueError(f'Invalid JSON number {v}; use null for gaps')))


def _csv_number(value, field):
    if value is None or str(value).strip().casefold() in {'', 'nan', 'na', 'n/a', 'null'}:
        return None
    try:
        return number(float(value), field)
    except (TypeError, ValueError):
        raise ValueError(f'{field} contains a nonnumeric or infinite CSV value: {value!r}')


class Inputs:
    def __init__(self, base, default_csv=None):
        self.base, self.default_csv = Path(base), default_csv
        self.sources, self.cache = {}, {}

    def path(self, value):
        p = Path(value).expanduser()
        p = (self.base / p).resolve() if not p.is_absolute() else p.resolve()
        if not p.is_file():
            raise ValueError(f'Input file not found: {p}')
        self.sources[str(p)] = {'path': str(p), 'sha256': sha(p), 'bytes': p.stat().st_size}
        return p

    def table(self, item):
        raw = item.get('csv', self.default_csv)
        if raw is None:
            return None
        p = self.path(raw)
        if p not in self.cache:
            with p.open(encoding='utf-8-sig', newline='') as f:
                reader = csv.DictReader(f)
                fields = reader.fieldnames
                if not fields or len(set(fields)) != len(fields):
                    raise ValueError('CSV requires unique nonempty column headers')
                self.cache[p] = (fields, list(reader))
        fields, rows = self.cache[p]
        where = item.get('where', {})
        if not isinstance(where, dict) or any(k not in fields for k in where):
            raise ValueError('where must name existing CSV columns')
        selected = [r for r in rows if all(r[k] == str(v) for k, v in where.items())]
        if not selected:
            raise ValueError('CSV selection contains no observations')
        return fields, selected

    def vector(self, item, name, *, required=True):
        if name in item:
            values = item[name]
            if values is None and not required:
                return None
            if not isinstance(values, list):
                raise ValueError(f'{name} must be an array')
            return [number(v, name, missing=True) for v in values]
        column = item.get(name + '_column')
        if column is None and not required:
            return None
        table = self.table(item)
        if table is None or column not in table[0]:
            raise ValueError(f'Provide {name} array or an existing {name}_column in csv')
        return [_csv_number(r[column], column) for r in table[1]]


def axis(spec, key):
    a = spec.get(key)
    if not isinstance(a, dict):
        raise ValueError(f'{key} requires label, unit and definition')
    return {k: text(a.get(k), f'{key}.{k}') for k in ('label', 'unit', 'definition')}


def identity(item, seen, *, diagnostic=False):
    ident = text(item.get('id'), 'id')
    if ident in seen:
        raise ValueError('Duplicate item id: ' + ident)
    seen.add(ident)
    result = {k: text(item.get(k), k) for k in ('id', 'label', 'source', 'value_origin')}
    status = item.get('status', 'ready')
    if status not in {'ready', 'review', 'blocked'}:
        raise ValueError('status must be ready, review, or blocked')
    if status == 'blocked' and not diagnostic:
        raise ValueError('blocked data can only be shown with diagnostic=true')
    result.update(status=status, review_resolution=item.get('review_resolution'))
    if status != 'ready':
        result['status_reason'] = text(item.get('status_reason'), 'status_reason')
    for k in ('sample_id', 'specimen_id', 'view_id', 'conditions', 'observation_unit'):
        if k in item:
            result[k] = text(item[k], k)
    return result


def xy(item, loader):
    x, y = loader.vector(item, 'x'), loader.vector(item, 'y')
    if len(x) != len(y) or len(x) < 2 or sum(a is not None and b is not None for a, b in zip(x, y)) < 2:
        raise ValueError('x/y require equal lengths and at least two finite pairs')
    return x, y


def _has_pairs(x, values):
    return values is not None and any(a is not None and b is not None for a, b in zip(x, values))


def _spectrum_layout(clean):
    requested = clean.get('spectrum_layout', 'auto')
    if requested != 'auto':
        return requested
    spectrum = clean['series'][0]
    return 'fitted' if _has_pairs(spectrum['x'], spectrum['model']) else 'observed'


def _component_key(spectrum):
    return [{'key': f'C{i}', 'label': component['label']}
            for i, component in enumerate(spectrum['components'], start=1)]


def prepare(spec, base, default_csv=None):
    if not isinstance(spec, dict) or spec.get('schema_version') != 1 or isinstance(spec.get('schema_version'), bool):
        raise ValueError('schema_version must be integer 1')
    recipe = spec.get('recipe')
    if recipe not in RECIPES:
        raise ValueError('Unsupported recipe')
    if not isinstance(spec.get('synthetic_only', False), bool) or not isinstance(spec.get('diagnostic', False), bool):
        raise ValueError('synthetic_only/diagnostic must be booleans')
    loader = Inputs(base, default_csv)
    clean = {k: spec[k] for k in ('schema_version', 'recipe', 'synthetic_only', 'diagnostic', 'title') if k in spec}
    clean.setdefault('synthetic_only', False)
    clean.setdefault('diagnostic', False)
    clean['title'] = text(spec.get('title'), 'title')
    clean['style'] = spec.get('style', 'steel')
    clean['notes'] = spec.get('notes', [])
    if not isinstance(clean['notes'], list) or not all(isinstance(x, str) for x in clean['notes']):
        raise ValueError('notes must be strings')
    if 'size_inches' in spec:
        size = spec['size_inches']
        if not isinstance(size, list) or len(size) != 2:
            raise ValueError('size_inches requires two positive values')
        clean['size_inches'] = [number(v, 'size_inches', positive=True) for v in size]
    if recipe == 'spectrum':
        layout = spec.get('spectrum_layout', 'auto')
        if layout not in ('auto', 'classic', 'residual-focus'):
            raise ValueError('spectrum_layout must be auto, classic, or residual-focus')
        layout_version = spec.get('spectrum_layout_version', SPECTRUM_LAYOUT_VERSION)
        if type(layout_version) is not int or layout_version != SPECTRUM_LAYOUT_VERSION:
            raise ValueError(f'spectrum_layout_version must be {SPECTRUM_LAYOUT_VERSION}')
        clean.update(spectrum_layout=layout, spectrum_layout_version=layout_version)
    seen = set()
    if recipe in {'curve-overlay', 'spectrum'}:
        clean['x'], clean['y'] = axis(spec, 'x'), axis(spec, 'y')
        items = spec.get('series') if recipe == 'curve-overlay' else [spec.get('spectrum')]
        if not isinstance(items, list) or not items or any(not isinstance(x, dict) for x in items):
            raise ValueError('Provide series array or spectrum object')
        clean['series'] = []
        for item in items:
            r = identity(item, seen, diagnostic=clean['diagnostic'])
            r['x'], r['y'] = xy(item, loader)
            if recipe == 'spectrum':
                r['model'] = loader.vector(item, 'model', required=False)
                r['components'] = []
                components = item.get('components', [])
                if not isinstance(components, list):
                    raise ValueError('components must be an array')
                for c in components:
                    if not isinstance(c, dict):
                        raise ValueError('Each component must be an object')
                    v = loader.vector({**item, **c}, 'values')
                    r['components'].append({'label': text(c.get('label'), 'component.label'), 'values': v})
                r['residual'] = loader.vector(item, 'residual', required=False)
                if item.get('compute_residual', False) is not False and item.get('compute_residual') is not True:
                    raise ValueError('compute_residual must be boolean')
                if item.get('compute_residual') is True:
                    if r['residual'] is not None or r['model'] is None:
                        raise ValueError('compute_residual needs model and no pre-supplied residual')
                    r['residual'] = [None if a is None or b is None else a-b for a,b in zip(r['y'], r['model'])]
                    r['residual_definition'] = 'Observed minus supplied model; arithmetic only, no fitting'
                    r['residual_unit'] = clean['y']['unit']
                elif r['residual'] is not None:
                    r['residual_definition'] = text(item.get('residual_definition'), 'residual_definition')
                    r['residual_unit'] = text(item.get('residual_unit'), 'residual_unit')
                arrays = [r['model'], r['residual']] + [c['values'] for c in r['components']]
                if any(v is not None and len(v) != len(r['x']) for v in arrays):
                    raise ValueError('Spectrum/model/component/residual must share the supplied x grid; no interpolation')
                if layout == 'residual-focus' and not _has_pairs(r['x'], r['residual']):
                    raise ValueError('spectrum_layout=residual-focus requires finite pairs in the supplied or computed residual')
            clean['series'].append(r)
    elif recipe == 'group-comparison':
        clean['y'] = axis(spec, 'y')
        clean['x_label'] = text(spec.get('x_label'), 'x_label')
        clean['groups'] = []
        for item in spec.get('groups', []):
            r = identity(item, seen, diagnostic=clean['diagnostic'])
            r['observation_unit'] = text(item.get('observation_unit'), 'observation_unit')
            r['values'] = loader.vector(item, 'values', required=False)
            if r['values'] is not None and any(v is None for v in r['values']):
                raise ValueError('Group point values must be finite; retain excluded/missing rows in upstream analysis')
            r['summary'] = number(item.get('summary'), 'summary', missing=True)
            r['point_ids'] = copy.deepcopy(item.get('point_ids'))
            if item.get('point_id_column') is not None:
                table=loader.table(item);col=item['point_id_column']
                if table is None or col not in table[0]:raise ValueError('point_id_column must exist in csv')
                r['point_ids']=[row[col] for row in table[1]]
            if r['point_ids'] is not None:
                if not isinstance(r['point_ids'],list) or r['values'] is None or len(r['point_ids'])!=len(r['values']):raise ValueError('point_ids must match the supplied points')
                for ident in r['point_ids']:text(ident,'point id')
                if len(set(r['point_ids']))!=len(r['point_ids']):raise ValueError('Duplicate point_ids within group')
            if not r['values'] and r['summary'] is None:
                raise ValueError('A group needs raw points or a supplied summary')
            r['error'] = copy.deepcopy(item.get('error'))
            if r['error'] is not None:
                e = r['error']
                if not isinstance(e, dict) or e.get('kind') not in {'SD','SEM','CI','measurement_uncertainty','range'} or r['summary'] is None:
                    raise ValueError('Supplied error needs summary and a supported kind')
                e['value'] = number(e.get('value'), 'error.value')
                if e['value'] < 0:
                    raise ValueError('error.value must be nonnegative')
                text(e.get('source'), 'error.source')
                if e['kind'] in {'SD','SEM','CI'}:
                    if isinstance(e.get('n'), bool) or not isinstance(e.get('n'), int) or e['n'] < (2 if e['kind'] in {'SD','SEM'} else 1):
                        raise ValueError('Supplied sample error needs valid actual n')
                    if r['values'] and e['n'] != len(r['values']):
                        raise ValueError('Error n differs from displayed complete point set')
                if e['kind'] == 'CI':
                    level = number(e.get('level'), 'CI.level')
                    if not 0 < level < 1:
                        raise ValueError('CI.level must be between 0 and 1')
                    text(e.get('method'), 'CI.method')
            clean['groups'].append(r)
        if not clean['groups']:
            raise ValueError('groups must not be empty')
    elif recipe == 'particle-distribution':
        clean['x'] = axis(spec, 'x')
        clean['size_definition'] = text(spec.get('size_definition'), 'size_definition')
        clean['bins'] = [number(v, 'bin edge') for v in spec.get('bins', [])]
        if len(clean['bins']) < 2 or any(b <= a for a,b in zip(clean['bins'], clean['bins'][1:])):
            raise ValueError('Explicit strictly increasing histogram bin edges are required')
        particles = spec.get('particles')
        if not isinstance(particles, list) or not particles:
            raise ValueError('particles must be a nonempty array of calibrated observations')
        clean['particles'] = []
        for item in particles:
            r = {k: text(item.get(k), k) for k in ('id','specimen_id','view_id','source','value_origin')}
            if r['id'] in seen:
                raise ValueError('Duplicate particle id')
            seen.add(r['id'])
            r['size'] = number(item.get('size'), 'calibrated size', positive=True)
            if not clean['bins'][0] <= r['size'] <= clean['bins'][-1]:
                raise ValueError('Histogram edges would omit particle observations')
            clean['particles'].append(r)
    else:
        clean['panels'] = []
        for item in spec.get('panels', []):
            r = identity(item, seen, diagnostic=clean['diagnostic'])
            r['sample_id'] = text(item.get('sample_id'), 'sample_id')
            r['view_id'] = text(item.get('view_id'), 'view_id')
            r['image'] = str(loader.path(item.get('image')))
            from PIL import Image
            with Image.open(r['image']) as im:
                r['image_size_px'], r['image_mode'] = list(im.size), im.mode
            if item.get('display_range') is not None:
                d = item['display_range']
                if not isinstance(d, list) or len(d) != 2:
                    raise ValueError('display_range needs [min,max]')
                r['display_range'] = [number(v,'display_range') for v in d]
                if r['display_range'][1] <= r['display_range'][0]:
                    raise ValueError('display_range must increase')
            if item.get('scale_bar_um') is not None:
                r['scale_bar_um'] = number(item['scale_bar_um'], 'scale_bar_um', positive=True)
                r['pixel_size_um'] = number(item.get('pixel_size_um'), 'pixel_size_um', positive=True)
                r['calibration_source'] = text(item.get('calibration_source'), 'calibration_source')
                if item.get('pixel_size_y_um', r['pixel_size_um']) != r['pixel_size_um']:
                    raise ValueError('Anisotropic calibration needs explicit upstream handling; scalar scale bar not applicable')
                if r['scale_bar_um']/r['pixel_size_um'] > 0.6*r['image_size_px'][0]:
                    raise ValueError('Scale bar is too long for this field')
            r['existing_scale_bar'] = item.get('existing_scale_bar', False)
            clean['panels'].append(r)
        if not clean['panels']:
            raise ValueError('panels must not be empty')
    return clean, loader


def _local(name):
    folder = Path(__file__).resolve().parent
    sys.path.insert(0, str(folder))
    try:
        spec = importlib.util.spec_from_file_location('steel_recipe_' + name, folder/(name+'.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.pop(0)


def _axis_label(a):
    return a['label'] if a['unit'] == '1' else a['label'] + ' / ' + a['unit']


def _plot_observations(ax, x, y, *, all_points=False, **kwargs):
    """Keep gaps; mark isolated finite observations even on line traces."""
    line, = ax.plot(x, y, **kwargs)
    valid = [a is not None and b is not None for a, b in zip(x, y)]
    if all_points:
        if not all(valid):
            line.set_markevery([i for i, pair in enumerate(valid) if pair])
        return line
    isolated = [i for i, v in enumerate(valid) if v
                and (i == 0 or not valid[i-1])
                and (i == len(valid)-1 or not valid[i+1])]
    if isolated:
        line.set_marker('o')
        line.set_markersize(3)
        line.set_markevery(isolated)
    return line


def render(clean):
    """Return Figure and normalized plotted rows; line order/gaps remain unchanged."""
    import numpy as np
    import matplotlib.pyplot as plt
    recipe, rows = clean['recipe'], []
    if recipe == 'spectrum':
        r = clean['series'][0]
        layout = _spectrum_layout(clean)
        if layout in FITTED_SPECTRUM_LAYOUTS:
            fig = _local('spectrum_layout').render_spectrum(clean, layout, _component_key(r),
                                                           _plot_observations, _axis_label)
        else:
            has_residual = r['residual'] is not None
            size = (5.2, 4.4 if has_residual else 3.5)
            if layout == 'observed':
                size = clean.get('size_inches', size)
            fig, axs = plt.subplots(2 if has_residual else 1, 1, figsize=size,
                                    squeeze=False, gridspec_kw={'height_ratios':[3,1]} if has_residual else None)
            ax = axs[0,0]
            _plot_observations(ax, r['x'], r['y'], label=('[diagnostic] ' if r['status']=='blocked' else '')+r['label'])
            if layout == 'classic' and r['model'] is not None:
                _plot_observations(ax,r['x'],r['model'],label='Supplied model',linestyle='--')
            for c in r['components']: _plot_observations(ax,r['x'],c['values'],label=c['label'],linewidth=1)
            if has_residual:
                _plot_observations(axs[1,0],r['x'],r['residual'],label='Residual')
                axs[1,0].axhline(0,color='0.5',linewidth=.6)
                axs[1,0].set_ylabel('Residual / '+r['residual_unit'])
                axs[1,0].set_xlabel(_axis_label(clean['x']))
            else: ax.set_xlabel(_axis_label(clean['x']))
            ax.set_ylabel(_axis_label(clean['y']));ax.legend()
        for i,(x,y) in enumerate(zip(r['x'],r['y'])):
            rows.append({'id':r['id'],'row':i,'x':x,'y':y,'model':None if r['model'] is None else r['model'][i],
                         'residual':None if r['residual'] is None else r['residual'][i]})
        if layout in FITTED_SPECTRUM_LAYOUTS:
            return fig, rows
    elif recipe == 'curve-overlay':
        fig,ax = plt.subplots(figsize=(5.2,3.6))
        for r in clean['series']:
            label = ('[diagnostic] ' if r['status']=='blocked' else '')+r['label']
            _plot_observations(ax,r['x'],r['y'],label=label)
            rows.extend({'id':r['id'],'sample_id':r.get('sample_id'),'row':i,'x':x,'y':y,'status':r['status']} for i,(x,y) in enumerate(zip(r['x'],r['y'])))
        ax.set_xlabel(_axis_label(clean['x']));ax.set_ylabel(_axis_label(clean['y']));ax.legend()
    elif recipe == 'group-comparison':
        fig,ax = plt.subplots(figsize=(5.2,3.6))
        labels=[]
        for i,r in enumerate(clean['groups']):
            labels.append(('[diagnostic] ' if r['status']=='blocked' else '')+r['label'])
            values=r['values'] or []
            if values:
                offsets=np.linspace(-.075,.075,len(values)) if len(values)>1 else [0]
                ax.scatter(i+np.asarray(offsets),values,s=22,label=None)
            if r['summary'] is not None:
                e=r['error'];ax.errorbar(i,r['summary'],yerr=None if e is None else e['value'],fmt='_',markersize=15,color='black',capsize=4)
            summary_row={'id':r['id'],'observation_unit':r['observation_unit'],'summary':r['summary'],
                         'error_kind':None if r['error'] is None else r['error']['kind'],
                         'error_value':None if r['error'] is None else r['error']['value'],
                         'error_n':None if r['error'] is None else r['error'].get('n')}
            rows.extend({**summary_row,'row':j,'point_id':None if r['point_ids'] is None else r['point_ids'][j],'value':v} for j,v in enumerate(values))
            if not values: rows.append({**summary_row,'row':None,'value':None})
        ax.set_xticks(range(len(labels)),labels);ax.set_xlabel(clean['x_label']);ax.set_ylabel(_axis_label(clean['y']))
    elif recipe == 'particle-distribution':
        ids=list(dict.fromkeys(r['specimen_id'] for r in clean['particles']))
        if len(ids)>8:raise ValueError('At most eight specimen panels per figure; split the figure explicitly')
        fig,axs=plt.subplots(1,len(ids),figsize=(max(4,3*len(ids)),3.4),squeeze=False)
        for ax,sid in zip(axs.flat,ids):
            particles=[r for r in clean['particles'] if r['specimen_id']==sid]
            ax.hist([r['size'] for r in particles],bins=clean['bins'],edgecolor='black')
            views=len({r['view_id'] for r in particles})
            ax.set_title(f'{sid}: {len(particles)} particles, {views} views')
            ax.set_xlabel(_axis_label(clean['x']));ax.set_ylabel('Particle count')
        rows=copy.deepcopy(clean['particles'])
    else:
        from PIL import Image
        count=len(clean['panels'])
        if count>12:raise ValueError('At most twelve image panels; split explicitly')
        columns=min(3,count);nrows=math.ceil(count/columns)
        fig,axs=plt.subplots(nrows,columns,figsize=(3*columns,2.6*nrows),squeeze=False)
        for ax in axs.flat:ax.set_axis_off()
        for ax,r in zip(axs.flat,clean['panels']):
            with Image.open(r['image']) as im:
                if im.mode == 'P':im=im.convert('RGBA')
                array=np.asarray(im)
                if array.ndim==3 and array.dtype!=np.uint8:raise ValueError('Only uint8 RGB/RGBA images supported without an explicit upstream conversion')
                if array.ndim==2:
                    if 'display_range' in r:lo,hi=r['display_range']
                    elif np.issubdtype(array.dtype,np.integer):lo,hi=np.iinfo(array.dtype).min,np.iinfo(array.dtype).max
                    else:raise ValueError('Floating grayscale images need an explicit display_range')
                    ax.imshow(array,cmap='gray',vmin=lo,vmax=hi,interpolation='nearest')
                else:ax.imshow(array,interpolation='nearest')
            if 'scale_bar_um' in r:
                w,h=r['image_size_px'];length=r['scale_bar_um']/r['pixel_size_um'];right=.94*w;y=.90*h
                ax.plot([right-length,right],[y,y],color='white',linewidth=3)
                ax.text(right-length/2,y-.04*h,f"{r['scale_bar_um']:g} μm",ha='center',va='bottom',color='white',fontsize=8)
            ax.set_title(r['label']);rows.append({k:r.get(k) for k in ('id','sample_id','view_id','image','scale_bar_um','pixel_size_um','calibration_source')})
    fig.suptitle(('[SYNTHETIC] ' if clean['synthetic_only'] else '')+('[DIAGNOSTIC] ' if clean['diagnostic'] else '')+clean['title'])
    fig.tight_layout(rect=(0,0,1,.94))
    return fig,rows


def caption(clean, *, component_key=None):
    """A factual caption aid from declared metadata, without a mechanism claim."""
    lines=[clean['title']]
    if clean['synthetic_only']:lines.append('Synthetic example only; not measured research evidence.')
    if clean['diagnostic']:lines.append('Diagnostic display; blocked entries are not valid comparative results.')
    recipe=clean['recipe']
    if recipe in {'curve-overlay','spectrum'}:
        lines.append(f"Axes: {clean['x']['definition']} [{clean['x']['unit']}]; {clean['y']['definition']} [{clean['y']['unit']}].")
        for r in clean['series']:
            lines.append(f"{r['label']}: source={r['source']}; origin={r['value_origin']}; status={r['status']}; input row order and missing intervals retained.")
        if recipe=='spectrum':
            lines.append('Model and component traces are supplied upstream; this recipe performs no fitting or phase/trap assignment.')
            r=clean['series'][0]
            keys = _component_key(r) if _spectrum_layout(clean) in FITTED_SPECTRUM_LAYOUTS else []
            for entry in keys:
                lines.append(f"{entry['key']} = {entry['label']}")
            if component_key:
                lines.append(f"See {component_key['file']} for the full visual key and individually keyed profiles.")
                if component_key['reused_encodings']:
                    lines.append('Some components share their style. See the individual profiles and the encoding groups in recipe-report.json.')
            if r['residual'] is not None:lines.append('Residual: '+r['residual_definition']+' ['+r['residual_unit']+'].')
    elif recipe=='group-comparison':
        lines.append(f"Y: {clean['y']['definition']} [{clean['y']['unit']}]. Point offsets separate overlapping categories; y values are unchanged.")
        for r in clean['groups']:
            e=r['error'];error='no error bar supplied' if e is None else f"{e['kind']}={e['value']}, n={e.get('n','not applicable')}, source={e['source']}"
            lines.append(f"{r['label']}: displayed points={len(r['values'] or [])}; observation unit={r['observation_unit']}; summary={r['summary']}; {error}; source={r['source']}.")
    elif recipe=='particle-distribution':
        lines.append(f"{clean['size_definition']} [{clean['x']['unit']}]; explicit bin edges={clean['bins']}. Panels are separate specimens; particle and view counts are not independent specimen replicates.")
    else:
        lines.append('Source images retain their bytes, geometry and display range; no contrast enhancement, segmentation or generative reconstruction is performed.')
        for r in clean['panels']:
            bar=(f"scale bar={r['scale_bar_um']} μm from declared {r['pixel_size_um']} μm/pixel, calibration source={r['calibration_source']}" if 'scale_bar_um' in r else 'no new physical scale bar')
            lines.append(f"{r['label']}: sample={r['sample_id']}, view={r['view_id']}; {bar}; source={r['source']}.")
    return '\n'.join(lines+clean['notes'])+'\n'


def run(input_path, output, *, config=None, formats=('png','pdf'), dpi=300, shared_font_path=None, grayscale_preview=False, qa=False):
    input_path=Path(input_path).resolve();output=Path(output).resolve()
    dpi=number(dpi,'dpi',positive=True)
    spec_path=Path(config).resolve() if config else input_path
    if input_path.suffix.casefold()=='.csv' and not config:raise ValueError('CSV input needs --config with explicit columns/units/identities')
    if input_path.suffix.casefold()!='.csv' and config:raise ValueError('--config is only for direct CSV input')
    spec=read_json(spec_path)
    if config and spec.get('recipe') not in {'curve-overlay','group-comparison','spectrum'}:
        raise ValueError('Direct CSV input is supported for curves, groups and spectra; use explicit JSON for particles/images')
    clean,loader=prepare(spec,spec_path.parent,str(input_path) if config else None)
    loader.path(spec_path)
    if config:loader.path(input_path)
    if output.exists():raise ValueError('Output directory already exists; use a new version')
    style=_local('style_presets');exporter=_local('figure_export')
    kwargs={}
    if shared_font_path is not None:
        if 'shared_font_path' not in inspect.signature(style.style_context).parameters:raise ValueError('This style helper does not support explicit shared_font_path')
        kwargs['shared_font_path']=shared_font_path
    if 'font_text' in inspect.signature(style.style_context).parameters:kwargs['font_text']=json.dumps(clean,ensure_ascii=False)
    import matplotlib.pyplot as plt
    with style.style_context(clean['style'],**kwargs):
        fig,rows=render(clean)
        try:
            spectrum_layout = _spectrum_layout(clean) if clean['recipe'] == 'spectrum' else None
            if 'size_inches' in clean and spectrum_layout in (None, 'classic'):
                fig.set_size_inches(clean['size_inches'])
                fig.tight_layout(rect=(0,0,1,.94))
            diagnosis=None
            if qa:diagnosis=_local('render_qa').audit_rendered_figure(fig)
            output.mkdir(parents=True,exist_ok=False)
            sources=[]
            for i,(original,source) in enumerate(loader.sources.items()):
                dest=output/'inputs'/f'{i:02d}-{Path(original).name}'
                dest.parent.mkdir(exist_ok=True);shutil.copyfile(original,dest)
                if sha(dest)!=source['sha256']:raise ValueError('Source changed during read/copy')
                sources.append({**source,'snapshot':str(dest.relative_to(output))})
            # Materialized arrays preserve gaps and make numeric recipes independent of source CSV paths.
            reproduction=copy.deepcopy(clean)
            if clean['recipe']=='spectrum':reproduction['spectrum']=reproduction.pop('series')[0]
            if clean['recipe']=='micrograph-panels':
                links={s['path']:s['snapshot'] for s in sources}
                for panel in reproduction['panels']:panel['image']=links[panel['image']]
            (output/'reproduce.json').write_text(json.dumps(reproduction,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
            if rows:
                fields=list(dict.fromkeys(k for row in rows for k in row))
                with (output/'plotted-values.csv').open('x',encoding='utf-8-sig',newline='') as f:
                    writer=csv.DictWriter(f,fields);writer.writeheader();writer.writerows(rows)
            component_key = None
            if getattr(fig, '_spectrum_key', None):
                mapping = _component_key(clean['series'][0])
                component_key = _local('spectrum_layout').save_component_key(fig, output, clean, mapping)
            (output/'caption.txt').write_text(caption(clean, component_key=component_key),encoding='utf-8')
            export_kwargs={'formats':formats,'dpi':dpi,'bbox_inches':None,'overwrite':False,'write_manifest':True,'provenance':{'recipe_version':VERSION,'recipe':clean['recipe'],'sources':sources,'synthetic_only':clean['synthetic_only']}}
            if grayscale_preview:
                if 'grayscale_preview' not in inspect.signature(exporter.export_figure).parameters:raise ValueError('Independent grayscale preview unavailable in this exporter')
                export_kwargs['grayscale_preview']=True
            exported=exporter.export_figure(fig,output/'figure',**export_kwargs)
            report={'schema_version':1,'recipe_version':VERSION,'recipe':clean['recipe'],'synthetic_only':clean['synthetic_only'],'sources':sources,'input_sha256':sha(input_path),'config_sha256':sha(spec_path),'export':exported,'render_qa':diagnosis,'transforms':['No smoothing, sorting, interpolation, baseline correction, normalization, fitting, significance tests or generated error bars.'],'notes':clean['notes'],'status_flags':[{'id':r['id'],'status':r['status'],'reason':r.get('status_reason'),'resolution':r.get('review_resolution')} for r in clean.get('series',clean.get('groups',clean.get('panels',[]))) if r.get('status')!='ready']}
            if spectrum_layout is not None:
                report['spectrum_layout'] = {'requested': clean['spectrum_layout'], 'effective': spectrum_layout,
                                             'version': clean['spectrum_layout_version'],
                                             'components': _component_key(clean['series'][0])
                                             if spectrum_layout in FITTED_SPECTRUM_LAYOUTS else []}
                if component_key:
                    report['spectrum_layout']['component_key'] = component_key
                if spec['spectrum'].get('compute_residual') is True:
                    report['transforms'].append('Residual = observed minus supplied model at the same rows; arithmetic only.')
            if clean['recipe']=='particle-distribution':report['transforms'].append('Histogram counts at explicitly supplied bin edges; particles/views are not independent specimens.')
            (output/'recipe-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
            return report
        finally:plt.close(fig)


def main(argv=None):
    os.environ.setdefault('MPLBACKEND','Agg')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True);p.add_argument('--config',type=Path)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--formats',nargs='+',default=['png','pdf'])
    p.add_argument('--dpi',type=float,default=300);p.add_argument('--shared-font-path',type=Path)
    p.add_argument('--grayscale-preview',action='store_true');p.add_argument('--qa',action='store_true')
    a=p.parse_args(argv)
    try:
        result=run(a.input,a.output,config=a.config,formats=a.formats,dpi=a.dpi,shared_font_path=a.shared_font_path,grayscale_preview=a.grayscale_preview,qa=a.qa)
        print(json.dumps({'recipe':result['recipe'],'outputs':result['export']['outputs'],'report':str(a.output/'recipe-report.json')},ensure_ascii=False));return 0
    except (ValueError,OSError,TypeError,KeyError,ImportError) as e:
        print(json.dumps({'status':'input_or_render_error','error':str(e)},ensure_ascii=False),file=sys.stderr);return 2

if __name__=='__main__':raise SystemExit(main())
