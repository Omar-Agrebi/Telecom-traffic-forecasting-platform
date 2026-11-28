import pandas as pd

from forecast_platform.evaluation.splits import check_no_overlap, make_folds, normalise_window_end


def test_default_standard_window_has_28_origins_and_weekly_refits():
    end = normalise_window_end("2026-09-30", "h")
    folds = make_folds("2026-09-03", end, "h", 24, 24, 168)
    assert len(folds) == 28
    assert sum(f.refit for f in folds) == 4
    assert folds[-1].eval_end == pd.Timestamp("2026-09-30 23:00")
    check_no_overlap(folds)


def test_train_end_before_eval_and_no_target_overlap():
    folds = make_folds("2026-09-03", "2026-09-10 23:00", "h", 24, 24, 168)
    for f in folds:
        assert f.train_end < f.eval_start
        assert f.fit_origin <= f.origin
    for a, b in zip(folds, folds[1:]):
        assert a.eval_end < b.eval_start


def test_refit_once():
    folds = make_folds("2026-09-24", "2026-09-30 23:00", "h", 24, 24, 10**6)
    assert len(folds) == 7 and sum(f.refit for f in folds) == 1


def test_window_cut_by_data_end():
    folds = make_folds("2026-09-24", "2026-09-30 23:00", "h", 24, 24, 168, data_end="2026-09-28 12:00")
    assert folds[-1].eval_end <= pd.Timestamp("2026-09-28 12:00")
