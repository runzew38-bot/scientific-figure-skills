"""Local materials-analysis helpers. No automatic causal or phase identification.

Input arrays must have explicit units and calibrated meaning. Outputs are derived
data; raw inputs are never changed. See references/tools.md for scientific limits.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.optimize import least_squares


def _vector(values, label, minimum=1):
    if np.iscomplexobj(values) or np.ma.isMaskedArray(values):
        raise ValueError(f'{label}: expected real, unmasked data')
    a = np.asarray(values, dtype=float)
    if a.ndim != 1 or len(a) < minimum or not np.isfinite(a).all():
        raise ValueError(f'{label}: expected at least {minimum} finite 1D values; resolve missing values explicitly')
    return a


def tensile_metrics(strain, stress_mpa, *, strain_unit, elastic_window=None):
    """Metrics from monotonic calibrated engineering strain and engineering MPa.

    elastic_window uses dimensionless strain regardless of input display unit.
    All intersections with the fitted line shifted right by 0.002 are listed,
    after the fit window and no later than maximum engineering stress. A single
    positive-to-negative crossing is selected; ambiguous intersections require
    review and leave the legacy scalar proof-stress field null.
    """
    e = _vector(strain, 'strain', 5).copy()
    s = _vector(stress_mpa, 'stress_MPa', 5)
    if len(e) != len(s):
        raise ValueError('strain and stress must have the same length')
    if strain_unit not in ('fraction', 'percent'):
        raise ValueError('strain_unit must be fraction or percent')
    if strain_unit == 'percent': e /= 100.0
    if np.any(e < 0) or np.any(np.diff(e) <= 0):
        raise ValueError('strain must be nonnegative and strictly increasing; do not silently sort a loading cycle')
    if np.any(s < 0):
        raise ValueError('negative stress: review baseline and loading direction before analysis')
    i = int(np.argmax(s))
    warnings = ['Maximum engineering stress is an operational uniform-deformation boundary, not independent proof of necking onset.',
                'Last recorded strain is not reported as fracture or post-fracture elongation.']
    if i == len(s)-1:
        warnings.append('Maximum occurs at record end: measured maximum may not be the full-test UTS.')
    result = {'n_points': len(e), 'input_strain_unit': strain_unit,
              'maximum_engineering_stress_MPa': float(s[i]),
              'engineering_strain_at_maximum_fraction': float(e[i]),
              'maximum_index': i, 'fracture_elongation': None,
              'true_conversion_end_index': i,
              'true_strain_to_maximum': np.log1p(e[:i+1]).tolist(),
              'true_stress_MPa_to_maximum': (s[:i+1]*(1+e[:i+1])).tolist(),
              'proof_stress_0p2_MPa': None, 'proof_strain_fraction': None,
              'proof_candidates': [], 'proof_selected_candidate': None,
              'proof_selection_basis': 'not_estimated_without_elastic_window',
              'proof_review_required': True, 'warnings': warnings}
    if elastic_window is not None:
        lo, hi = map(float, elastic_window)
        if not np.isfinite([lo, hi]).all() or not 0 <= lo < hi or hi > e[i]:
            raise ValueError('elastic_window must be finite, increasing and no later than maximum stress')
        mask = (e >= lo) & (e <= hi)
        if int(mask.sum()) < 3:
            raise ValueError('elastic fit needs at least 3 points in the specified window')
        slope, intercept = np.polyfit(e[mask], s[mask], 1)
        if slope <= 0:
            raise ValueError('elastic fit has nonpositive slope')
        pred = slope*e[mask] + intercept
        ss = float(np.sum((s[mask]-np.mean(s[mask]))**2))
        r2 = 1-float(np.sum((s[mask]-pred)**2))/ss if ss > 0 else None
        result['elastic_fit'] = {'window_fraction':[lo,hi], 'n':int(mask.sum()),
                                 'modulus_MPa':float(slope), 'intercept_MPa':float(intercept), 'r_squared':r2}
        delta = s - (slope*(e-.002)+intercept)
        candidates = _offset_intersections(e, s, delta, hi, i)
        result['proof_candidates'] = candidates
        if len(candidates) == 1 and candidates[0]['direction'] == 'positive_to_negative' and candidates[0]['kind'] != 'coincident_interval':
            chosen = candidates[0]
            result['proof_stress_0p2_MPa'] = chosen['stress_MPa']
            result['proof_strain_fraction'] = chosen['strain_fraction']
            result['proof_selected_candidate'] = chosen['candidate_id']
            result['proof_selection_basis'] = 'unique_positive_to_negative_intersection_after_elastic_window_and_before_maximum'
            result['proof_review_required'] = r2 is None or r2 < .995
        elif candidates:
            result['proof_selection_basis'] = 'ambiguous_intersections_or_contact; no_automatic_selection; review_loading_segment_and_measurement_method'
            warnings.append('Multiple or ambiguous offset intersections/contact: all candidates retained; no scalar proof stress selected. Review required.')
        else:
            result['proof_selection_basis'] = 'no_intersection_in_eligible_interval'
            warnings.append('No valid 0.2% offset crossing before maximum stress; no proof stress reported.')
        if r2 is None or r2 < .995:
            warnings.append('Elastic fit has limited linearity; inspect the specified window and instrument compliance.')
    else:
        warnings.append('No elastic window supplied: modulus and proof stress not estimated.')
    return result


def _offset_intersections(e, s, delta, lo, end):
    """Enumerate isolated crossings/contacts and co-linear intervals once.

    A roundoff-only tolerance recognizes exact sampled intersections; it is not
    noise smoothing. Interior opposite-direction crossings remain visible.
    """
    tolerance = 64 * np.finfo(float).eps * max(1., float(np.max(np.abs(s[:end+1]))), float(np.max(np.abs(delta[:end+1]))))
    signs = np.sign(delta).astype(int)
    signs[np.abs(delta) <= tolerance] = 0
    candidates = []
    # Enumerate whole segments, then filter their actual intersection. Starting
    # at the first sample >= lo loses a valid root in the segment spanning lo.
    j = 0
    while j <= end:
        if signs[j] == 0:
            k = j
            while k < end and signs[k+1] == 0:
                k += 1
            if e[k] < lo:
                j = k + 1
                continue
            left = signs[j-1] if j > 0 else 0
            right = signs[k+1] if k < end else 0
            # At the endpoint the outgoing branch is not observed.
            direction = ('positive_to_negative' if left > 0 and right < 0 else
                         'negative_to_positive' if left < 0 and right > 0 else 'contact_or_endpoint')
            interval_start = max(float(e[j]), float(lo))
            interval_stress = (float(s[j]) if j == k else
                               float(s[j] + (interval_start-e[j]) / (e[k]-e[j]) * (s[k]-s[j])))
            candidates.append({'candidate_id': len(candidates), 'kind': 'sampled_intersection' if j == k else 'coincident_interval',
                               'direction': direction, 'indices': [j, k],
                               'strain_fraction': float(e[j]) if j == k else None,
                               'stress_MPa': float(s[j]) if j == k else None,
                               'strain_interval_fraction': [interval_start, float(e[k])],
                               'stress_interval_MPa': [interval_stress, float(s[k])],
                               'interval_clipped_to_window': bool(e[j] < lo),
                               'zero_tolerance_MPa': tolerance})
            j = k + 1
            continue
        if j < end and signs[j] * signs[j+1] < 0:
            f = delta[j] / (delta[j] - delta[j+1])
            root_strain = float(e[j]+f*(e[j+1]-e[j]))
            if root_strain < lo:
                j += 1
                continue
            candidates.append({'candidate_id': len(candidates), 'kind': 'interpolated_crossing',
                               'direction': 'positive_to_negative' if signs[j] > 0 else 'negative_to_positive',
                               'indices': [j, j+1], 'strain_fraction': root_strain,
                               'stress_MPa': float(s[j]+f*(s[j+1]-s[j])),
                               'zero_tolerance_MPa': tolerance})
        j += 1
    return candidates


def _describe(a):
    return {'n':len(a),'mean':float(np.mean(a)),
            'sd':float(np.std(a, ddof=1)) if len(a)>1 else None,
            'values':a.tolist()}


def _missing_condition(value):
    """Recognize unreported metadata; identical blanks are not matched evidence."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().casefold() in {'', 'na', 'n/a', 'unknown', 'not reported', 'not measured', '未知', '未报告', '未测量'}
    if isinstance(value, dict):
        return not value or any(_missing_condition(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return not value or any(_missing_condition(v) for v in value)
    if isinstance(value, (int, float, np.number)):
        return not np.isfinite(value)
    raise ValueError('condition metadata must contain JSON-compatible scalar, list or dict values')


def hydrogen_comparison(control, charged, *, metric, unit, control_ids, charged_ids,
                        control_conditions=None, charged_conditions=None):
    """Descriptive loss of group means: 100*(mean(control)-mean(charged))/mean(control).

    One value per independent specimen required. This helper is for independent
    groups; a genuine paired design needs a different explicit estimator/model.
    Matching metadata is not a test of causal identifiability.
    """
    a = _vector(control,'control'); b = _vector(charged,'charged')
    ids = list(control_ids)+list(charged_ids)
    if len(control_ids)!=len(a) or len(charged_ids)!=len(b):
        raise ValueError('each value requires one specimen ID')
    if any(not isinstance(i,str) or not i.strip() or i != i.strip() for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('independent groups require distinct nonempty specimen IDs without surrounding whitespace; explicitly reconcile IDs and repeated/paired designs before analysis')
    if not metric or not unit: raise ValueError('metric definition and unit are required')
    if np.any(a<0) or np.any(b<0) or np.mean(a)<=0:
        raise ValueError('ductility metric must be nonnegative with positive reference mean')
    fields = ['composition','heat_treatment','geometry','orientation','temperature_K','strain_rate_s-1','measurement_definition']
    ca = {} if control_conditions is None else control_conditions
    cb = {} if charged_conditions is None else charged_conditions
    if not isinstance(ca, dict) or not isinstance(cb, dict):
        raise ValueError('condition records must be dictionaries')
    missing = [k for k in fields if _missing_condition(ca.get(k)) or _missing_condition(cb.get(k))]
    different = [k for k in fields if k not in missing and ca[k] != cb[k]]
    status = 'mismatch' if different else ('incomplete' if missing else 'recorded_conditions_match')
    return {'metric':metric,'unit':unit,'control':_describe(a),'charged':_describe(b),
            'estimator':'relative loss of group means, not mean of paired losses',
            'relative_loss_percent':float(100*(a.mean()-b.mean())/a.mean()),
            'comparability':status,'missing_condition_fields':missing,'different_condition_fields':different,
            'interpretation':'Descriptive difference. Metadata equality alone does not establish a hydrogen causal effect.',
            'uncertainty':'SD describes specimen spread; no CI or test computed.'}


def specimen_summary(frame, *, specimen_col, condition_col, value_col):
    """Equal-weight mean of finite technical observations within each specimen.

    Returns one row per specimen. Does not establish independence between batches
    or represent an area-weighted phase fraction for unequal observed areas.
    Missing values fail explicitly; resolve and document missingness beforehand.
    """
    needed = [specimen_col, condition_col, value_col]
    if frame.empty or frame[needed].isna().any().any():
        raise ValueError('nonempty data and complete specimen/condition/value fields required')
    for key in [specimen_col, condition_col]:
        labels=frame[key].astype('string')
        if (labels.str.strip() == '').any() or (labels != labels.str.strip()).any():
            raise ValueError('specimen/condition labels must be nonempty without surrounding whitespace; resolve the identity mapping explicitly')
    _vector(frame[value_col],value_col)
    counts=frame.groupby(specimen_col,sort=False)[condition_col].nunique()
    if (counts>1).any():
        raise ValueError('specimen spans conditions: use a repeated-measures design, not independent aggregation')
    return (frame.groupby([specimen_col,condition_col],sort=False,observed=True)[value_col]
            .agg(value_mean='mean',technical_observations='size',technical_sd='std').reset_index())


def _pseudo_voigt(x, height, center, fwhm, eta, background, slope):
    z=(x-center)/fwhm
    return height*((1-eta)*np.exp(-4*np.log(2)*z*z)+eta/(1+4*z*z))+background+slope*(x-x.mean())


def fit_xrd_peak(two_theta_deg, intensity, *, window_deg):
    """Unweighted single isolated peak fit; no phase/size/fraction inference.

    Fits height, center, FWHM (degrees 2theta), Lorentzian fraction eta and a
    linear background. Inspect residuals; no parameter CI is claimed because
    the measurement noise model is unspecified.
    """
    x = _vector(two_theta_deg,'two_theta_deg',10); y = _vector(intensity,'intensity',10)
    if len(x)!=len(y) or np.any(np.diff(x)<=0):
        raise ValueError('aligned, strictly increasing 2theta required')
    lo,hi = map(float,window_deg)
    if not np.isfinite([lo,hi]).all() or lo>=hi: raise ValueError('invalid window')
    keep=(x>=lo)&(x<=hi); x=x[keep]; y=y[keep]
    if len(x)<10 or np.ptp(y)<=0:
        raise ValueError('window needs at least 10 points and varying intensity')
    span=float(np.ptp(x)); step=float(np.min(np.diff(x)))
    bg=float(np.percentile(y,10)); height=float(y.max()-bg)
    lower=[0,x[0],step/2,0,-np.inf,-np.inf]
    upper=[np.inf,x[-1],span,1,np.inf,np.inf]
    start=[height,float(x[np.argmax(y)]),max(step,min(span/5,span*.9)),.5,bg,0]
    fit=least_squares(lambda p:_pseudo_voigt(x,*p)-y,start,bounds=(lower,upper),x_scale='jac',max_nfev=5000)
    if not fit.success: raise ValueError('peak optimizer did not converge: '+fit.message)
    fitted=_pseudo_voigt(x,*fit.x); residual=y-fitted
    keys=['height','center_deg_2theta','fwhm_deg_2theta','lorentzian_fraction','background','background_slope']
    warnings=['Single isolated peak model; no phase identification, phase fraction or crystallite/grain size.',
              'Unweighted fit; parameter confidence intervals not computed without a justified noise model.']
    if np.any(fit.active_mask): warnings.append('One or more fitted parameters hit bounds; inspect identifiability/model choice.')
    if fit.x[2] < 2*step: warnings.append('Width is poorly resolved by the angular sampling.')
    return {'parameters':dict(zip(keys,map(float,fit.x))), 'n':len(x),
            'rmse':float(np.sqrt(np.mean(residual**2))), 'jacobian_rank':int(np.linalg.matrix_rank(fit.jac)),
            'window_deg':[lo,hi], 'two_theta_deg':x.tolist(),'intensity':y.tolist(),
            'fitted':fitted.tolist(),'residual':residual.tolist(), 'warnings':warnings}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv',type=Path); p.add_argument('--strain-column',required=True)
    p.add_argument('--stress-column',required=True,help='Calibrated engineering stress in MPa')
    p.add_argument('--strain-unit',required=True,choices=['fraction','percent'])
    p.add_argument('--elastic-window',type=float,nargs=2,help='Bounds in strain fraction')
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    if args.output.exists(): p.error('output exists; choose a new version name')
    frame=pd.read_csv(args.csv)
    out=tensile_metrics(frame[args.strain_column],frame[args.stress_column],
                        strain_unit=args.strain_unit,elastic_window=args.elastic_window)
    out['provenance']={'input_sha256':hashlib.sha256(args.csv.read_bytes()).hexdigest(),
                       'strain_column':args.strain_column,'stress_column':args.stress_column,
                       'elastic_window_fraction':args.elastic_window,'numpy_version':np.__version__}
    with args.output.open('x',encoding='utf-8') as f:
        json.dump(out,f,indent=2,allow_nan=False)


if __name__=='__main__': main()
