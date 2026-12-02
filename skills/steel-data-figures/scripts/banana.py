"""Traceable UTS-elongation scatter and PSE contours; no invented class envelopes."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from pathlib import Path
import textwrap
import numpy as np

DEFINITIONS={
    'A':'Post-fracture elongation A',
    'Ag':'Plastic extension at maximum force Ag',
    'Agt':'Total extension at maximum force Agt',
    'operational_pre_drop_extensometer':'Operational pre-drop extensometer extension (not A)',
}


def number(v,key,positive=False):
    if isinstance(v,bool): raise ValueError(key+': boolean is not numerical')
    v=float(v)
    if not np.isfinite(v) or (positive and v<=0): raise ValueError(key+': invalid value')
    return v


def nonempty(record,key):
    value=record.get(key)
    if not isinstance(value,str) or not value.strip(): raise ValueError('missing '+key)
    return value


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tensile_record(spec,base):
    path=Path(spec['metrics_path'])
    if not path.is_absolute(): path=base/path
    metrics=json.loads(path.read_text(encoding='utf-8-sig'))
    extension=metrics['elongation_for_comparison']
    if extension['definition']!='engineering_extensometer_strain_at_last_record_before_terminal_force_drop':
        raise ValueError('unsupported tensile extension definition; map explicitly in records')
    L0=number(spec['gauge_length_mm'],'gauge',True)
    nonempty(spec,'gauge_source')
    record={'id':spec['id'],'label':spec.get('label',spec['id']),
            'UTS_MPa':metrics['observed_UTS_MPa'],'stress_definition':'engineering_UTS',
            'elongation_percent':extension['value_percent'],
            'elongation_definition':'operational_pre_drop_extensometer',
            'gauge_length_mm':L0,'gauge_source':spec['gauge_source'],
            'source':str(path.resolve()),'source_anchor':'/observed_UTS_MPa; /elongation_for_comparison/value_percent',
            'source_sha256':sha(path),'value_origin':'measured_derived',
            'conditions':spec['conditions'],'review_required':True,
            'notes':'Operational pre-drop metric; not post-fracture A or certified At. '+str(metrics.get('UTS_basis','')),
            'tensile_source':metrics.get('source'),
            'upstream_provenance':metrics.get('provenance')}
    return record


def prepare(cfg,base=Path('.')):
    if 'synthetic_only' in cfg and not isinstance(cfg['synthetic_only'],bool):
        raise ValueError('synthetic_only must be boolean')
    rows=list(cfg.get('records',[]))
    rows.extend(tensile_record(spec,base) for spec in cfg.get('tensile_metrics',[]))
    if not rows: raise ValueError('at least one explicit record required')
    ids=set(); prepared=[]; groups={}
    for row in rows:
        row=dict(row)
        rid=nonempty(row,'id')
        if rid in ids: raise ValueError('duplicate record id: '+rid)
        ids.add(rid)
        for key in ['label','source','source_anchor','conditions','value_origin','gauge_source']:
            nonempty(row,key)
        if row['stress_definition']!='engineering_UTS':
            raise ValueError('use engineering UTS only; convert outside drawing skill')
        if row['value_origin'] not in ('measured_derived','measured_report','literature_report','digitized','synthetic'):
            raise ValueError('unrecognized value_origin')
        if row['value_origin']=='synthetic' and cfg.get('synthetic_only') is not True:
            raise ValueError('synthetic records require explicitly synthetic figure')
        definition=row['elongation_definition']
        if definition not in DEFINITIONS:
            raise ValueError('unsupported elongation definition; no implicit A/At conversion')
        row['UTS_MPa']=number(row['UTS_MPa'],'UTS',True)
        row['elongation_percent']=number(row['elongation_percent'],'elongation')
        if row['elongation_percent']<0: raise ValueError('elongation must be nonnegative')
        gauge=row.get('gauge_length_mm')
        if gauge is not None: gauge=number(gauge,'gauge',True)
        row['gauge_length_mm']=gauge
        if not isinstance(row.get('review_required',False),bool): raise ValueError('review_required must be boolean')
        issues=[]
        if gauge is None: issues.append('gauge_length_unknown_not_direct_comparison')
        if definition=='operational_pre_drop_extensometer': issues.append('operational_extension_not_A_or_At')
        if row['value_origin']=='digitized': issues.append('digitized_value_uncertainty_not_inferred')
        if row.get('review_required'): issues.append('upstream_review_required')
        for axis in ('UTS','elongation'):
            key=axis+'_error'
            if key in row:
                error=row[key]
                if not isinstance(error,dict): raise ValueError(key+' must declare kind/source/value')
                nonempty(error,'source'); nonempty(error,'kind')
                if error['kind'] not in ('measurement_standard_uncertainty','SD','SEM','CI95_halfwidth'):
                    raise ValueError('unknown error kind')
                val=number(error['value'],key)
                if val<0: raise ValueError('negative error')
                if error['kind'] in ('SD','SEM','CI95_halfwidth') and (not isinstance(error.get('n'),int) or isinstance(error.get('n'),bool) or error['n']<2):
                    raise ValueError('sample-based error requires n>=2')
                if error['kind']=='CI95_halfwidth': nonempty(error,'method')
                error=dict(error); error['value']=val; row[key]=error
        row['PSE_GPa_percent']=row['UTS_MPa']*row['elongation_percent']/1000
        row['PSE_definition']='UTS_MPa * specified_elongation_percent / 1000; not common PSE if definitions differ'
        row['issues']=issues
        # Unknown-gauge records remain separate to avoid suggesting comparability.
        group=(definition,gauge, rid if gauge is None else '')
        groups.setdefault(group,[]).append(row)
        prepared.append(row)
    levels=[number(x,'PSE contour',True) for x in cfg.get('pse_levels_GPa_percent',[10,20,30,40,50])]
    if len(levels)!=len(set(levels)): raise ValueError('duplicate PSE contour levels')
    return prepared,groups,levels


def contour_y(uts,pse):
    a=np.asarray(uts,dtype=float)
    if np.any(a<=0) or not np.all(np.isfinite(a)) or not np.isfinite(pse) or pse<=0:
        raise ValueError('positive finite contour values required')
    return 1000*pse/a


def render(cfg,base,out):
    rows,groups,levels=prepare(cfg,base)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    with plt.rc_context({'font.family':'DejaVu Sans','svg.fonttype':'none','pdf.fonttype':42}):
        ncols=min(2,len(groups)); nrows=int(np.ceil(len(groups)/ncols))
        fig,axs=plt.subplots(nrows,ncols,figsize=(6*ncols,5*nrows),squeeze=False)
        plot_groups=[]
        for ax,(key,records) in zip(axs.flat,groups.items()):
            definition,gauge,_=key
            ux=np.array([r['UTS_MPa'] for r in records]); ey=np.array([r['elongation_percent'] for r in records])
            xe=np.array([r.get('UTS_error',{}).get('value',0) for r in records])
            ye=np.array([r.get('elongation_error',{}).get('value',0) for r in records])
            xmax=max(float(max(ux+xe))*1.18,100.); xmin=min(0.,float(min(ux-xe))*1.1) if np.any(ux-xe<0) else float(min(ux-xe))*.55
            ymax=max(float(max(ey+ye))*1.3,5.);ymin=min(0.,float(min(ey-ye))*1.1)
            grid=np.linspace(max(xmin,xmax/1000),xmax,600)
            for level in levels:
                yy=contour_y(grid,level)
                good=(yy<=ymax)&(yy>=0)
                if np.any(good):
                    ax.plot(grid[good],yy[good],color='0.78',lw=.8,ls='--',zorder=0)
                    j=np.flatnonzero(good)[-1]
                    ax.text(grid[j]*.995,yy[j],f'{level:g}',color='0.4',ha='right',va='bottom',fontsize=7)
            for i,r in enumerate(records):
                xerr=r.get('UTS_error',{}).get('value'); yerr=r.get('elongation_error',{}).get('value')
                suffix=' [review]' if r['issues'] else ''
                ax.errorbar(r['UTS_MPa'],r['elongation_percent'],xerr=xerr,yerr=yerr,
                            fmt=['o','s','^','D','v','P','X'][i%7],capsize=3,ms=7,label=r['label']+suffix)
            ax.set_xlim(xmin,xmax);ax.set_ylim(ymin,ymax)
            ax.set_xlabel('Engineering UTS / MPa')
            ax.set_ylabel('\n'.join(textwrap.wrap(DEFINITIONS[definition],40))+' / %')
            gt=f'L0 = {gauge:g} mm' if gauge is not None else 'L0 unknown — separate panel'
            ax.set_title(gt+'; PSE contours / GPa %',fontsize=10)
            ax.legend(fontsize=8,loc='best');ax.grid(alpha=.15)
            plot_groups.append({'elongation_definition':definition,'gauge_length_mm':gauge,'record_ids':[r['id'] for r in records]})
        for ax in list(axs.flat)[len(groups):]:ax.set_visible(False)
        title=cfg.get('title','Strength–elongation map')
        if cfg.get('synthetic_only'): title='SYNTHETIC VALIDATION — '+title
        fig.suptitle(title,fontsize=12);fig.tight_layout(rect=[0,0,1,.94])
        for ext in ('png','svg','pdf'):fig.savefig(out/('banana.'+ext),dpi=180)
        plt.close(fig)
    caption=[cfg.get('title','Strength–elongation map'),'',
             'Points are supplied records, not inferred class ranges. No banana envelope or literature values were invented.',
             'Panels separate elongation definitions and gauge lengths. Unknown gauge lengths are isolated.',
             'Dashed curves show UTS(MPa) × the panel-specific extension(%) / 1000 in GPa %. They are arithmetic contours, not material class boundaries.','']
    for r in rows:
        caption.append(f"- {r['id']}: {r['label']}; {r['value_origin']}; {r['conditions']}; source={r['source']} [{r['source_anchor']}]; L0={r['gauge_length_mm']} mm ({r['gauge_source']}).")
        if r['issues']:caption.append('  Review: '+', '.join(r['issues'])+'.')
        for axis in ('UTS','elongation'):
            if axis+'_error' in r:caption.append('  '+axis+' error: '+json.dumps(r[axis+'_error'],ensure_ascii=False))
    (out/'caption.md').write_text('\n'.join(caption)+'\n',encoding='utf-8')
    return {'schema_version':1,'records':rows,'panels':plot_groups,'pse_levels_GPa_percent':levels,
            'envelope_generated':False,'new_statistics_inferred':False,'synthetic_only':cfg.get('synthetic_only',False),
            'review_required':any(r['issues'] for r in rows),'figure_definition':'Engineering UTS versus explicitly specified extension; not automatically post-fracture elongation'}


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--input',type=Path,required=True);ap.add_argument('--out',type=Path,required=True)
    args=ap.parse_args()
    if args.out.exists():raise SystemExit('output directory exists; choose a new directory')
    cfg=json.loads(args.input.read_text(encoding='utf-8-sig'))
    try:
        prepare(cfg,args.input.parent)
    except (ValueError,KeyError,TypeError) as e:raise SystemExit('input error: '+str(e))
    args.out.mkdir(parents=True)
    r=render(cfg,args.input.parent,args.out)
    r['input_sha256']=sha(args.input);r['script_sha256']=sha(__file__)
    (args.out/'report.json').write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    with (args.out/'plot-data.csv').open('w',encoding='utf-8',newline='') as f:
        keys=['id','label','UTS_MPa','elongation_percent','elongation_definition','gauge_length_mm','PSE_GPa_percent','value_origin','source']
        w=csv.DictWriter(f,keys,extrasaction='ignore');w.writeheader();w.writerows(r['records'])
    print(json.dumps({'output':str(args.out.resolve()),'records':len(r['records']),'panels':len(r['panels']),'review_required':r['review_required']}))


if __name__=='__main__':main()
