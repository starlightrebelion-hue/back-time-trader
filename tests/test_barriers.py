import numpy as np

from qmf.field.barriers import double_barrier_probs, simulate_barrier_mc


def test_zero_drift_matches_mc():
    sigma, stop, target, horizon = 0.01, 0.012, 0.018, 20
    p_tp, p_sl, p_none = double_barrier_probs(0.0, sigma, stop, target, horizon, discrete_correction=False)
    m_tp, m_sl, m_none, _ = simulate_barrier_mc(0.0, sigma, stop, target, horizon, df=np.inf,
                                                n_paths=200000, seed=1, n_sub=4)
    assert abs(p_tp - m_tp) < 0.02
    assert abs(p_sl - m_sl) < 0.02
    assert abs(p_none - m_none) < 0.02


def test_drifted_matches_mc():
    # El analitico es la probabilidad en tiempo continuo; el MC con
    # monitoreo discreto converge a el a medida que crece n_sub (mas
    # subdivisiones por barra), pero lentamente (sesgo de discretizacion
    # tipo Euler-Maruyama). n_sub=24 deja un sesgo residual de ~0.015-0.02.
    mu, sigma, stop, target, horizon = 0.0015, 0.01, 0.012, 0.018, 20
    p_tp, p_sl, p_none = double_barrier_probs(mu, sigma, stop, target, horizon, discrete_correction=False)
    m_tp, m_sl, m_none, _ = simulate_barrier_mc(mu, sigma, stop, target, horizon, df=np.inf,
                                                n_paths=200000, seed=2, n_sub=24)
    assert abs(p_tp - m_tp) < 0.025
    assert abs(p_sl - m_sl) < 0.025
    assert abs(p_none - m_none) < 0.01


def test_probabilities_sum_to_one():
    p_tp, p_sl, p_none = double_barrier_probs(0.0005, 0.01, 0.012, 0.018, 20)
    assert abs(p_tp + p_sl + p_none - 1.0) < 1e-9


def test_discrete_correction_and_jumps_stay_valid():
    p_tp, p_sl, p_none = double_barrier_probs(0.0003, 0.01, 0.012, 0.018, 20,
                                              discrete_correction=True, jump_lambda=0.01, jump_scale=0.02)
    assert abs(p_tp + p_sl + p_none - 1.0) < 1e-9
    assert 0.0 <= p_tp <= 1.0 and 0.0 <= p_sl <= 1.0 and 0.0 <= p_none <= 1.0


def test_discrete_monitoring_reduces_touches_vs_continuous():
    m_tp_d, m_sl_d, _, _ = simulate_barrier_mc(0.0, 0.01, 0.012, 0.018, 20, df=np.inf, n_paths=100000, seed=3, n_sub=1)
    m_tp_c, m_sl_c, _, _ = simulate_barrier_mc(0.0, 0.01, 0.012, 0.018, 20, df=np.inf, n_paths=100000, seed=3, n_sub=8)
    assert m_tp_c + m_sl_c >= m_tp_d + m_sl_d - 0.01
