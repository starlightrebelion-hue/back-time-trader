"""QMF-01..05: motor de trading "Quantum Market Field".

Conforma la convencion de plug-in de PYEABridge/Thinker:

    build_qmf_field(feed, params, extra_filters=None) -> StrategyDefinition

con ``entry_signal``, ``filters``, ``exit_signal``, ``sl_updater`` leyendo
unicamente ``visible[-1]`` / ``len(visible)`` (nunca el futuro). Este archivo
**no** implementa WFO/MCPT: eso ya existe en el framework del usuario
("Thinker"); aca solo vive el motor de senales.

Pipeline (cada etapa es causal y cacheada, ver ``_stage_*`` mas abajo):

  1. **field**     (QMF-01/02) volatilidad, ATR, grados de libertad Student-t,
                    deteccion de saltos (Lee-Mykland) e intensidad, regimenes
                    suaves (tendencia/lateral/estres).
  2. **liquidity**  (QMF-04, parcial) paisaje de liquidez: gradiente y "muros"
                    de volumen-por-precio hacia el stop/objetivo.
  3. **phase**      (QMF-03) flujo de ordenes (BVC o OFI de ticks si viene
                    inyectado), fase causal (ecHT) del flujo y del precio,
                    desfase/PLV -> senal de "lead".
  4. **drift**      deriva condicional (RLS causal con capa de calibracion, o
                    beta fijos) a partir de flujo, lead, gradiente de liquidez
                    y momentum.
  5. **decision**   (QMF-05) probabilidades de barrera doble (cierre analitico
                    + correccion de colas pesadas calibrada por MC), EV en
                    R-unidades, direccion y tamano (Kelly fraccional).

``bridge_barrier_probs`` (QMF-04 completo, puente de Schrodinger) queda
disponible como utilidad de diagnostico / uso puntual en vivo: es demasiado
caro (Sinkhorn por barra) para el loop vectorizado de backtest/WFO.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from typing import Any, Dict, List, Optional

import numpy as np

from qmf.field.volatility import log_returns, ewma_vol, atr_wilder, causal_student_df
from qmf.field.jumps import lee_mykland_causal, jump_intensity
from qmf.field.regimes import soft_regimes
from qmf.field.barriers import double_barrier_probs
from qmf.field.barrier_calibration import build_heavy_tail_correction
from qmf.liquidity.order_flow import bvc_order_flow, depth_proxy, pressure, causal_zscore
from qmf.liquidity.potential import liquidity_landscape
from qmf.phase.causal_hilbert import echt_phase
from qmf.phase.phase_lag import phase_difference, phase_locking, lead_signal
from qmf.bridge.schrodinger import build_reference_kernel, SchrodingerBridge
from qmf.drift import forward_return_sigma, rls_drift, fixed_drift
from qmf.decision.engine import expected_value_r, kelly_fraction, choose_direction
from qmf.strategy_api import StrategyDefinition, EntrySignal, visible_index, last_close

DEFAULT_PARAMS: Dict[str, Any] = dict(
    atr_period=14,
    atr_stop_mult=1.0,
    atr_target_mult=1.5,
    horizon=24,
    vol_lam=0.94,
    jump_window=96,
    jump_alpha=0.01,
    regimes_on=True,
    regime_fast=12,
    regime_slow=72,
    regime_vol_long=288,
    regime_persistence=0.85,
    regime_temperature=1.0,
    df_window=2000,
    df_floor=2.5,
    df_cap=30.0,
    liq_bin_atr=0.1,
    liq_halflife_bars=288,
    liq_band_atr=1.0,
    phase_window=128,
    phase_band_lo=1.0 / 48.0,
    phase_band_hi=1.0 / 6.0,
    phase_order=2,
    drift_mode="rls",
    beta_flow=0.4,
    beta_lead=0.3,
    beta_liq=-0.2,
    beta_mom=0.15,
    drift_forget=0.999,
    drift_ridge=50.0,
    drift_clip=3.0,
    drift_calibrate=True,
    drift_calib_forget=0.998,
    cost_r=0.08,
    min_ev_r=0.05,
    allow_short=True,
    kelly_fraction=0.25,
    kelly_cap=0.02,
    heavy_tail_correction=True,
    tail_n_paths=60000,
    tail_seed=0,
    exit_on_signal_flip=True,
)

_WARMUP = 300

STAGE_PARAMS = {
    "field": (
        "atr_period", "vol_lam", "jump_window", "jump_alpha", "regimes_on",
        "regime_fast", "regime_slow", "regime_vol_long", "regime_persistence",
        "regime_temperature", "df_window", "df_floor", "df_cap",
    ),
    "liquidity": ("liq_bin_atr", "liq_halflife_bars", "liq_band_atr", "atr_stop_mult", "atr_target_mult"),
    "phase": ("phase_window", "phase_band_lo", "phase_band_hi", "phase_order"),
    "drift": (
        "drift_mode", "beta_flow", "beta_lead", "beta_liq", "beta_mom",
        "drift_forget", "drift_ridge", "drift_clip", "drift_calibrate",
        "drift_calib_forget", "horizon",
    ),
    "decision": (
        "atr_stop_mult", "atr_target_mult", "horizon", "cost_r", "min_ev_r",
        "allow_short", "kelly_fraction", "kelly_cap", "heavy_tail_correction",
        "tail_n_paths", "tail_seed",
    ),
}

_CACHE: "OrderedDict[tuple, Any]" = OrderedDict()
_CACHE_MAX = 32
_TAIL_CACHE: Dict[Any, Any] = {}


def _cache_get(key):
    v = _CACHE.get(key)
    if v is not None:
        _CACHE.move_to_end(key)
    return v


def _cache_put(key, value):
    _CACHE[key] = value
    _CACHE.move_to_end(key)
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)


def _stage_key(stage: str, upstream, params: Dict[str, Any]):
    rel = STAGE_PARAMS[stage]
    pk = tuple((k, params.get(k)) for k in rel)
    return (stage, upstream, pk)


def _feed_array(feed, name: str, default: str = "closes") -> np.ndarray:
    v = getattr(feed, name, None)
    if v is None:
        base = np.asarray(getattr(feed, default), dtype=float)
        return np.zeros_like(base) if name == "volumes" else base
    return np.asarray(v, dtype=float)


def _data_fingerprint(feed, extra: Optional[Dict[str, Any]] = None) -> str:
    h = hashlib.blake2b(digest_size=16)
    for name in ("closes", "highs", "lows", "opens", "volumes"):
        h.update(np.ascontiguousarray(_feed_array(feed, name)).tobytes())
    if extra:
        for k in sorted(extra):
            v = extra[k]
            if v is None:
                continue
            h.update(k.encode("utf-8"))
            h.update(np.ascontiguousarray(np.asarray(v, dtype=float)).tobytes())
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Etapas
# ---------------------------------------------------------------------------

def _stage_field(feed, params, data_fp):
    key = _stage_key("field", data_fp, params)
    cached = _cache_get(key)
    if cached is not None:
        return key, cached
    closes = _feed_array(feed, "closes")
    highs = _feed_array(feed, "highs", "closes")
    lows = _feed_array(feed, "lows", "closes")
    r = log_returns(closes)
    vol = ewma_vol(r, params["vol_lam"])
    atr = atr_wilder(highs, lows, closes, params["atr_period"])
    z = r / np.maximum(vol, 1e-12)
    df = causal_student_df(z, params["df_window"], params["df_floor"], params["df_cap"])
    jflag, _, _ = lee_mykland_causal(r, params["jump_window"], params["jump_alpha"])
    jlam, jscale = jump_intensity(jflag, r)
    if params["regimes_on"]:
        regime_probs = soft_regimes(
            closes, vol, jflag, params["regime_fast"], params["regime_slow"],
            params["regime_vol_long"], params["regime_persistence"], params["regime_temperature"],
        )
    else:
        n = len(closes)
        regime_probs = np.tile(np.array([1.0, 0.0, 0.0]), (n, 1))
    out = dict(
        returns=r, vol=vol, atr=atr, student_df=df,
        jump_flag=jflag, jump_lambda=jlam, jump_scale=jscale, regime_probs=regime_probs,
    )
    _cache_put(key, out)
    return key, out


def _stage_liquidity(feed, params, field_key, field_out):
    key = _stage_key("liquidity", field_key, params)
    cached = _cache_get(key)
    if cached is not None:
        return key, cached
    atr = field_out["atr"]
    bin_points = max(float(atr[0]) * params["liq_bin_atr"], 1e-6)
    volumes = _feed_array(feed, "volumes")
    grad, wall_up, wall_dn = liquidity_landscape(
        _feed_array(feed, "highs", "closes"), _feed_array(feed, "lows", "closes"),
        _feed_array(feed, "closes"), volumes, atr, bin_points,
        halflife_bars=params["liq_halflife_bars"], band_atr=params["liq_band_atr"],
        d_target_atr=params["atr_target_mult"], d_stop_atr=params["atr_stop_mult"],
    )
    out = dict(grad=grad, wall_up=wall_up, wall_dn=wall_dn)
    _cache_put(key, out)
    return key, out


def _stage_phase(feed, params, field_key, field_out):
    key = _stage_key("phase", field_key, params)
    cached = _cache_get(key)
    if cached is not None:
        return key, cached
    atr = field_out["atr"]
    ext_ofi = params.get("_ext_ofi_l1")
    if ext_ofi is not None:
        ofi = np.asarray(ext_ofi, dtype=float)
    else:
        ofi = bvc_order_flow(
            _feed_array(feed, "opens", "closes"), _feed_array(feed, "closes"),
            _feed_array(feed, "highs", "closes"), _feed_array(feed, "lows", "closes"),
            _feed_array(feed, "volumes"), atr,
        )
    depth = depth_proxy(_feed_array(feed, "volumes"), _feed_array(feed, "closes"), atr)
    pi = pressure(ofi, depth)
    closes = _feed_array(feed, "closes")
    r = field_out["returns"]
    vel = r / np.maximum(atr / np.maximum(closes, 1e-12), 1e-12)
    band = (params["phase_band_lo"], params["phase_band_hi"])
    phi_flow, _ = echt_phase(pi, params["phase_window"], band, params["phase_order"])
    phi_price, _ = echt_phase(vel, params["phase_window"], band, params["phase_order"])
    dphi = phase_difference(phi_flow, phi_price)
    plv = phase_locking(dphi)
    lead = lead_signal(dphi, plv)
    out = dict(ofi=ofi, depth=depth, pressure=pi, dphi=dphi, plv=plv, lead=lead)
    _cache_put(key, out)
    return key, out


def _stage_drift(feed, params, field_key, field_out, liquidity_key, liquidity_out, phase_key, phase_out):
    upstream = (field_key, liquidity_key, phase_key)
    key = _stage_key("drift", upstream, params)
    cached = _cache_get(key)
    if cached is not None:
        return key, cached
    r = field_out["returns"]
    vol = field_out["vol"]
    pi = phase_out["pressure"]
    lead = phase_out["lead"]
    grad = liquidity_out["grad"]
    mom = causal_zscore(r)
    X = np.nan_to_num(np.stack([pi, lead, -grad, mom], axis=1))
    beta_prior = np.array([params["beta_flow"], params["beta_lead"], params["beta_liq"], params["beta_mom"]])
    h = params["horizon"]
    if params["drift_mode"] == "rls":
        y_fwd = forward_return_sigma(_feed_array(feed, "closes"), vol, h)
        mu, betas, gain = rls_drift(
            X, y_fwd, h, beta_prior, forget=params["drift_forget"], ridge=params["drift_ridge"],
            clip=params["drift_clip"], calibrate=params["drift_calibrate"], calib_forget=params["drift_calib_forget"],
        )
    else:
        mu = fixed_drift(X, beta_prior, h, clip=params["drift_clip"])
        betas = np.tile(beta_prior, (len(mu), 1))
        gain = np.ones(len(mu))
    out = dict(mu=mu, betas=betas, gain=gain)
    _cache_put(key, out)
    return key, out


def _get_heavy_tail_correction(params):
    rr = params["atr_target_mult"] / params["atr_stop_mult"]
    h = params["horizon"]
    key = ("tail", round(float(rr), 6), int(h), int(params["tail_n_paths"]), int(params["tail_seed"]))
    cached = _TAIL_CACHE.get(key)
    if cached is not None:
        return cached
    corr = build_heavy_tail_correction(rr, h, n_paths=params["tail_n_paths"], seed=params["tail_seed"])
    _TAIL_CACHE[key] = corr
    return corr


def _stage_decision(feed, params, field_key, field_out, liquidity_key, liquidity_out, drift_key, drift_out):
    upstream = (field_key, liquidity_key, drift_key)
    key = _stage_key("decision", upstream, params)
    cached = _cache_get(key)
    if cached is not None:
        return key, cached
    closes = _feed_array(feed, "closes")
    vol = field_out["vol"]
    atr = field_out["atr"]
    jlam = field_out["jump_lambda"]
    jscale_log = field_out["jump_scale"] / np.maximum(closes, 1e-12)
    df = field_out["student_df"]
    h = params["horizon"]
    stop = params["atr_stop_mult"] * atr / np.maximum(closes, 1e-12)
    target = params["atr_target_mult"] * atr / np.maximum(closes, 1e-12)
    mu_log = drift_out["mu"] * vol

    p_tp_l, p_sl_l, p_none_l = double_barrier_probs(mu_log, vol, stop, target, h, jump_lambda=jlam, jump_scale=jscale_log)
    p_tp_s, p_sl_s, p_none_s = double_barrier_probs(-mu_log, vol, stop, target, h, jump_lambda=jlam, jump_scale=jscale_log)

    if params["heavy_tail_correction"]:
        corr = _get_heavy_tail_correction(params)
        a_norm = stop / np.maximum(vol * np.sqrt(h), 1e-12)
        p_tp_l, p_sl_l, p_none_l = corr.apply(p_tp_l, p_sl_l, p_none_l, df, a_norm)
        p_tp_s, p_sl_s, p_none_s = corr.apply(p_tp_s, p_sl_s, p_none_s, df, a_norm)

    rr = params["atr_target_mult"] / params["atr_stop_mult"]
    ev_long = expected_value_r(p_tp_l, p_sl_l, p_none_l, rr, cost_r=params["cost_r"])
    ev_short = expected_value_r(p_tp_s, p_sl_s, p_none_s, rr, cost_r=params["cost_r"])
    direction = choose_direction(ev_long, ev_short, params["min_ev_r"], params["allow_short"])
    size_long = kelly_fraction(p_tp_l, p_sl_l, rr, params["kelly_fraction"], params["kelly_cap"])
    size_short = kelly_fraction(p_tp_s, p_sl_s, rr, params["kelly_fraction"], params["kelly_cap"])
    size = np.where(direction > 0, size_long, np.where(direction < 0, size_short, 0.0))

    out = dict(
        p_tp_long=p_tp_l, p_sl_long=p_sl_l, p_none_long=p_none_l,
        p_tp_short=p_tp_s, p_sl_short=p_sl_s, p_none_short=p_none_s,
        ev_long=ev_long, ev_short=ev_short, direction=direction, size=size,
        stop_dist=stop, target_dist=target,
    )
    _cache_put(key, out)
    return key, out


# ---------------------------------------------------------------------------
# Diagnostico: puente de Schrodinger (QMF-04 completo, una barra)
# ---------------------------------------------------------------------------

def bridge_barrier_probs(mu_log, vol, df, jump_lambda, jump_scale, stop, target, horizon,
                         n_grid: int = 161, span_sigma: float = 6.0) -> Dict[str, float]:
    """Probabilidades TP/SL/None via el puente de Schrodinger, para una sola
    barra (Sinkhorn es demasiado caro para el loop vectorizado de backtest).
    Pensado para cruzar el cierre analitico en vivo o en analisis puntuales.
    """
    sigma_h = max(float(vol) * np.sqrt(horizon), 1e-9)
    span = span_sigma * sigma_h
    grid = np.linspace(-span, span, n_grid)
    K = build_reference_kernel(grid, float(vol), df=float(df), jump_lambda=float(jump_lambda),
                               jump_scale=float(jump_scale), drift=float(mu_log))
    mu0 = np.zeros(n_grid)
    mu0[np.argmin(np.abs(grid))] = 1.0
    muH = np.exp(-0.5 * ((grid - float(mu_log) * horizon) / sigma_h) ** 2)
    bridge = SchrodingerBridge.solve(grid, K, int(horizon), mu0, muH)
    return bridge.absorbing_probabilities(0.0, -float(stop), float(target))


# ---------------------------------------------------------------------------
# Plug points de la estrategia
# ---------------------------------------------------------------------------

def _filter_min_bars(visible, params) -> bool:
    return len(_feed_array(visible, "closes")) >= _WARMUP


def _entry_signal(visible, params) -> Optional[EntrySignal]:
    i = visible_index(visible)
    dec = params["_decision"]
    d = int(dec["direction"][i])
    if d == 0:
        return None
    atr = params["_field"]["atr"][i]
    px = last_close(visible)
    stop_dist = params["atr_stop_mult"] * atr
    target_dist = params["atr_target_mult"] * atr
    if d > 0:
        return EntrySignal(is_long=True, sl_px=px - stop_dist, tp_px=px + target_dist)
    return EntrySignal(is_long=False, sl_px=px + stop_dist, tp_px=px - target_dist)


def _exit_signal(visible, state, params) -> bool:
    if not params.get("exit_on_signal_flip", True):
        return False
    i = visible_index(visible)
    d = int(params["_decision"]["direction"][i])
    is_long = bool(getattr(state, "is_long", getattr(state, "long", True)))
    if is_long and d < 0:
        return True
    if not is_long and d > 0:
        return True
    return False


def _sl_updater(visible, state, params) -> Optional[float]:
    return None


def build_qmf_field(feed, params: Optional[Dict[str, Any]] = None, extra_filters=None) -> StrategyDefinition:
    p = dict(DEFAULT_PARAMS)
    if params:
        p.update(params)

    ext = {k: v for k, v in p.items() if k.startswith("_ext_")}
    data_fp = _data_fingerprint(feed, ext)

    field_key, field_out = _stage_field(feed, p, data_fp)
    liq_key, liq_out = _stage_liquidity(feed, p, field_key, field_out)
    phase_key, phase_out = _stage_phase(feed, p, field_key, field_out)
    drift_key, drift_out = _stage_drift(feed, p, field_key, field_out, liq_key, liq_out, phase_key, phase_out)
    dec_key, dec_out = _stage_decision(feed, p, field_key, field_out, liq_key, liq_out, drift_key, drift_out)

    p["_field"] = field_out
    p["_liquidity"] = liq_out
    p["_phase"] = phase_out
    p["_drift"] = drift_out
    p["_decision"] = dec_out
    p["_n"] = len(_feed_array(feed, "closes"))

    filters: List = [_filter_min_bars]
    if extra_filters:
        filters.extend(extra_filters)

    return StrategyDefinition(
        name="qmf_field",
        entry_signal=_entry_signal,
        filters=filters,
        exit_signal=_exit_signal,
        sl_updater=_sl_updater,
        trailing=None,
        params=p,
        source_refs=[
            "qmf/field/barriers.py:94 (double_barrier_probs)",
            "qmf/field/barrier_calibration.py:98 (build_heavy_tail_correction)",
            "qmf/drift.py:40 (rls_drift)",
            "qmf/decision/engine.py:17 (expected_value_r)",
            "qmf/bridge/schrodinger.py:47 (build_reference_kernel, diagnostico)",
        ],
    )
