"""Probabilidades de barrera: alcanzar el objetivo antes que el stop (y
viceversa) dentro de un horizonte.

Dos motores:

1. :func:`double_barrier_probs` -- **analitico, cerrado y vectorizado**.
   Para X_t = mu t + sigma W_t con barreras absorbentes en -a (stop) y +b
   (target) se usa:

   * la densidad de supervivencia por el metodo de las imagenes y Girsanov,
       p(x,T) = exp(mu x/sigma^2 - mu^2 T/(2 sigma^2)) * sum_n [phi(x-2nL) - phi(x+2a-2nL)],
   * la probabilidad de salida eventual por arriba desde x,
       h(x) = (1 - e^{-2 mu (x+a)/sigma^2}) / (1 - e^{-2 mu L/sigma^2}),
   * y la propiedad fuerte de Markov:
       P(TP antes de T) = h(0) - int_{-a}^{b} p(x,T) h(x) dx.

   La integral es una suma de gaussianas con exponenciales lineales y tiene
   forma cerrada en terminos de Phi. Se aplica la correccion de monitoreo
   discreto de Broadie-Glasserman-Kou (barreras desplazadas
   0.5826 sigma sqrt(dt) hacia afuera) y los saltos entran como varianza
   adicional lambda J^2 (aproximacion de segundo orden). Es lo que la
   estrategia evalua en *todas* las barras.

2. :func:`simulate_barrier_mc` -- Monte Carlo del jump-diffusion con
   innovaciones Student-t y mezcla de regimenes. Mas fiel pero caro: valida
   el analitico (tests) y sirve para investigacion.
"""

from __future__ import annotations

import numpy as np
from scipy import stats

BGK_BETA = 0.5826  # -zeta(1/2)/sqrt(2*pi)
_N_IMAGES = 8


def _exp_gauss_integral(c, m, s, lo, hi):
    """int_lo^hi e^{c x} phi_s(x - m) dx (phi_s: densidad N(0, s^2))."""
    pref = np.exp(np.clip(c * m + 0.5 * c ** 2 * s ** 2, -700, 700))
    return pref * (stats.norm.cdf((hi - m - c * s ** 2) / s) - stats.norm.cdf((lo - m - c * s ** 2) / s))


def _upper_exit_prob(mu, sig, a, b, T):
    """P(tau_b < tau_{-a}, tau_b <= T) para X_t = mu t + sig W_t, X_0 = 0."""
    mu = np.asarray(mu, dtype=float)
    sig = np.asarray(sig, dtype=float)
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    T = np.asarray(T, dtype=float)
    L = a + b
    s = sig * np.sqrt(T)
    c0 = mu / sig ** 2
    # evita la singularidad mu=0 (la expresion es continua en mu)
    tiny = 1e-7 / np.maximum(L, 1e-12)
    c0 = np.where(np.abs(c0) < tiny, tiny, c0)
    den = 1.0 - np.exp(np.clip(-2 * c0 * L, -700, 700))
    A = 1.0 / den
    B = np.exp(np.clip(-2 * c0 * a, -700, 700)) / den
    h0 = A - B                                      # h(0): salida eventual por arriba
    K = np.exp(np.clip(-(mu ** 2) * T / (2 * sig ** 2), -700, 700))

    integral = np.zeros(np.broadcast(mu, sig, a, b, T).shape)
    for n in range(-_N_IMAGES, _N_IMAGES + 1):
        m1 = 2 * n * L
        m2 = 2 * n * L - 2 * a
        integral = integral + (
            A * _exp_gauss_integral(c0, m1, s, -a, b)
            - B * _exp_gauss_integral(-c0, m1, s, -a, b)
            - A * _exp_gauss_integral(c0, m2, s, -a, b)
            + B * _exp_gauss_integral(-c0, m2, s, -a, b)
        )
    p = h0 - K * integral
    return np.clip(p, 0.0, 1.0)


def survival_prob(mu, sigma, stop, target, horizon, dt: float = 1.0):
    """P(ninguna barrera tocada antes de T) = int p(x,T) dx (sin correccion BGK)."""
    mu = np.asarray(mu, dtype=float)
    sig = np.maximum(np.asarray(sigma, dtype=float), 1e-12)
    a = np.asarray(stop, dtype=float)
    b = np.asarray(target, dtype=float)
    T = np.asarray(horizon, dtype=float) * dt
    L = a + b
    s = sig * np.sqrt(T)
    c0 = mu / sig ** 2
    K = np.exp(np.clip(-(mu ** 2) * T / (2 * sig ** 2), -700, 700))
    tot = np.zeros(np.broadcast(mu, sig, a, b, T).shape)
    for n in range(-_N_IMAGES, _N_IMAGES + 1):
        tot = tot + _exp_gauss_integral(c0, 2 * n * L, s, -a, b) - _exp_gauss_integral(c0, 2 * n * L - 2 * a, s, -a, b)
    return np.clip(K * tot, 0.0, 1.0)


def double_barrier_probs(mu, sigma, stop, target, horizon, dt: float = 1.0,
                         jump_lambda=0.0, jump_scale=0.0, discrete_correction: bool = True):
    """P(target primero), P(stop primero), P(ninguno) para una posicion **larga**.

    Parametros (arrays broadcastables; unidades de log-precio por barra):
      mu, sigma      deriva y volatilidad por barra
      stop, target   distancias positivas al stop y al objetivo (log-precio)
      horizon        barras hasta el time-stop
      jump_lambda    probabilidad de salto por barra
      jump_scale     desvio tipico del tamano del salto

    Para una posicion corta llamar con ``-mu`` y las distancias intercambiadas
    (ver :func:`barrier_probs_both_sides`).
    """
    mu = np.asarray(mu, dtype=float)
    var = np.asarray(sigma, dtype=float) ** 2 + np.asarray(jump_lambda, dtype=float) * np.asarray(jump_scale, dtype=float) ** 2
    sig = np.sqrt(np.maximum(var, 1e-24))
    a = np.asarray(stop, dtype=float)
    b = np.asarray(target, dtype=float)
    T = np.asarray(horizon, dtype=float) * dt
    if discrete_correction:
        shift = BGK_BETA * sig * np.sqrt(dt)
        a = a + shift
        b = b + shift
    p_tp = _upper_exit_prob(mu, sig, a, b, T)
    p_sl = _upper_exit_prob(-mu, sig, b, a, T)
    p_sl = np.minimum(p_sl, 1.0 - p_tp)
    p_none = np.clip(1.0 - p_tp - p_sl, 0.0, 1.0)
    return p_tp, p_sl, p_none


def barrier_probs_both_sides(mu, sigma, stop, target, horizon, **kw):
    """Devuelve dict con probabilidades para largo y corto."""
    lt, ls, ln = double_barrier_probs(mu, sigma, stop, target, horizon, **kw)
    st, ss, sn = double_barrier_probs(-np.asarray(mu, dtype=float), sigma, stop, target, horizon, **kw)
    return {"long": (lt, ls, ln), "short": (st, ss, sn)}


def simulate_barrier_mc(
    mu, sigma, stop, target, horizon: int, df: float = 6.0,
    jump_lambda: float = 0.0, jump_scale: float = 0.0,
    n_paths: int = 20000, seed: int = 0, regime_probs=None,
    regime_vol_mult=(1.0, 0.8, 1.8), n_sub: int = 1,
):
    """Monte Carlo de barreras para una posicion larga.

        X_{t+1} = X_t + mu + sigma_k eps_t + J_t 1{U_t < lambda}

    con eps ~ t_df estandarizada (o normal si df=inf), k el regimen muestreado
    por trayectoria y J ~ N(0, jump_scale). ``n_sub`` subdivide cada barra
    para aproximar monitoreo continuo. Devuelve ``(p_tp, p_sl, p_none, x_T)``.
    """
    rng = np.random.default_rng(seed)
    if regime_probs is None:
        vol = np.full(n_paths, float(sigma))
    else:
        rp = np.asarray(regime_probs, dtype=float)
        rp = rp / rp.sum()
        k = rng.choice(len(rp), size=n_paths, p=rp)
        vol = float(sigma) * np.asarray(regime_vol_mult)[k]
    use_t = np.isfinite(df) and df > 2
    scale_t = np.sqrt((df - 2.0) / df) if use_t else 1.0
    dt = 1.0 / n_sub
    x = np.zeros(n_paths)
    alive = np.ones(n_paths, dtype=bool)
    hit_tp = np.zeros(n_paths, dtype=bool)
    hit_sl = np.zeros(n_paths, dtype=bool)
    for _ in range(int(horizon) * n_sub):
        eps = (rng.standard_t(df, size=n_paths) * scale_t) if use_t else rng.standard_normal(n_paths)
        jumps = (rng.random(n_paths) < jump_lambda * dt) * rng.normal(0.0, jump_scale, size=n_paths)
        x = x + alive * (mu * dt + vol * np.sqrt(dt) * eps + jumps)
        up = alive & (x >= target)
        dn = alive & (x <= -stop) & ~up
        hit_tp |= up
        hit_sl |= dn
        alive &= ~(up | dn)
    return hit_tp.mean(), hit_sl.mean(), alive.mean(), x
