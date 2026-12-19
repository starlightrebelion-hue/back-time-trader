import numpy as np

from qmf.bridge.schrodinger import build_reference_kernel, SchrodingerBridge, classify_scenarios


def test_kernel_rows_sum_to_one():
    grid = np.linspace(-0.1, 0.1, 81)
    K = build_reference_kernel(grid, sigma=0.01, df=6.0)
    assert np.allclose(K.sum(axis=1), 1.0, atol=1e-6)


def test_bridge_matches_marginals():
    grid = np.linspace(-0.1, 0.1, 81)
    K = build_reference_kernel(grid, sigma=0.01, df=6.0)
    mu0 = np.zeros(81)
    mu0[40] = 1.0
    muH = np.exp(-0.5 * (grid / 0.03) ** 2)
    muH /= muH.sum()
    bridge = SchrodingerBridge.solve(grid, K, horizon=10, mu0=mu0, muH=muH)
    assert bridge.converged
    assert np.allclose(bridge.marginal(0), mu0, atol=1e-6)
    assert np.max(np.abs(bridge.marginal(10) - muH)) < 1e-3


def test_absorbing_probabilities_sum_to_one():
    grid = np.linspace(-0.1, 0.1, 121)
    K = build_reference_kernel(grid, sigma=0.008, df=6.0)
    mu0 = np.zeros(121)
    mu0[60] = 1.0
    bridge = SchrodingerBridge.solve(grid, K, horizon=15, mu0=mu0, muH=mu0.copy())
    res = bridge.absorbing_probabilities(0.0, -0.02, 0.03)
    assert abs(res["p_tp"] + res["p_sl"] + res["p_none"] - 1.0) < 1e-6


def test_sample_paths_and_classify():
    grid = np.linspace(-0.1, 0.1, 81)
    K = build_reference_kernel(grid, sigma=0.01, df=6.0, drift=0.0005)
    mu0 = np.zeros(81)
    mu0[40] = 1.0
    muH = np.exp(-0.5 * ((grid - 0.005) / 0.03) ** 2)
    muH /= muH.sum()
    bridge = SchrodingerBridge.solve(grid, K, horizon=10, mu0=mu0, muH=muH)
    paths = bridge.sample_paths(2000, seed=5)
    assert paths.shape == (2000, 11)
    scen = classify_scenarios(paths, x0=0.0, sigma_h=0.01 * np.sqrt(10))
    for k, v in scen.items():
        if k != "n":
            assert 0.0 <= v <= 1.0
