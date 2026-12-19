import numpy as np

from qmf.phase.causal_hilbert import echt_phase
from qmf.phase.phase_lag import phase_locking, lead_signal, lead_lag_xcorr


def test_echt_phase_causal_prefix_invariant():
    rng = np.random.default_rng(0)
    x = np.sin(2 * np.pi * np.arange(2000) / 20.0) + 0.1 * rng.standard_normal(2000)
    phi_full, amp_full = echt_phase(x, window=64, band=(1 / 40.0, 1 / 10.0))
    phi_pref, amp_pref = echt_phase(x[:1000], window=64, band=(1 / 40.0, 1 / 10.0))
    valid = ~np.isnan(phi_pref)
    assert np.allclose(phi_full[:1000][valid], phi_pref[valid])
    assert np.allclose(amp_full[:1000][valid], amp_pref[valid])


def test_lead_lag_recovers_known_lag():
    rng = np.random.default_rng(1)
    n, lag = 3000, 5
    a = rng.standard_normal(n)
    b = np.zeros(n)
    b[lag:] = a[:-lag]
    b += 0.01 * rng.standard_normal(n)
    best_lag, _ = lead_lag_xcorr(a, b, window=200, max_lag=12)
    tail = best_lag[500:]
    vals, counts = np.unique(tail, return_counts=True)
    assert vals[np.argmax(counts)] == lag


def test_phase_locking_in_unit_interval():
    dphi = np.array([0.1, np.nan, 0.2, 0.15, 0.3])
    plv = phase_locking(dphi)
    valid = ~np.isnan(plv)
    assert np.all((plv[valid] >= 0) & (plv[valid] <= 1))


def test_lead_signal_shape_and_bounds():
    dphi = np.linspace(-np.pi, np.pi, 50)
    plv = np.linspace(0, 1, 50)
    lead = lead_signal(dphi, plv)
    assert lead.shape == (50,)
    assert np.all(np.abs(lead) <= 1.0 + 1e-9)
