import numpy as np

from qmf.field.barrier_calibration import build_heavy_tail_correction


def test_correction_runs_small_grid():
    df_grid = np.array([3.0, 6.0, 20.0])
    a_grid = np.array([0.3, 0.5, 1.0])
    corr = build_heavy_tail_correction(rr=1.5, horizon=20, df_grid=df_grid, a_norm_grid=a_grid, n_paths=8000, seed=0)
    assert corr.r_tp.shape == (3, 3)
    assert np.all(corr.r_tp > 0) and np.all(corr.r_sl > 0)


def test_apply_keeps_probabilities_valid():
    df_grid = np.array([3.0, 6.0, 20.0])
    a_grid = np.array([0.3, 0.5, 1.0])
    corr = build_heavy_tail_correction(rr=1.5, horizon=20, df_grid=df_grid, a_norm_grid=a_grid, n_paths=8000, seed=1)
    p_tp = np.array([0.3, 0.4])
    p_sl = np.array([0.5, 0.45])
    p_none = 1.0 - p_tp - p_sl
    df = np.array([5.0, 6.0])
    a_norm = np.array([0.4, 0.6])
    tp2, sl2, none2 = corr.apply(p_tp, p_sl, p_none, df, a_norm)
    assert np.allclose(tp2 + sl2 + none2, 1.0, atol=1e-9)
    assert np.all(tp2 >= 0) and np.all(sl2 >= 0) and np.all(none2 >= 0)


def test_correction_near_one_at_high_df_small_distance():
    corr = build_heavy_tail_correction(rr=1.5, horizon=30, df_grid=np.array([20.0, 40.0]),
                                       a_norm_grid=np.array([0.1, 0.2]), n_paths=40000, seed=2)
    assert np.all(np.abs(corr.r_tp - 1.0) < 0.3)
    assert np.all(np.abs(corr.r_sl - 1.0) < 0.3)
