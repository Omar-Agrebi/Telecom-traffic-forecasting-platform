import numpy as np

from forecast_platform.models.baseline import SeasonalNaive
from tests.conftest import make_series


def _hist():
    s = make_series()
    h = s.rename(columns={"cell_id": "unique_id", "timestamp": "ds", "traffic_mb": "y"})[["unique_id", "ds", "y"]]
    return h.assign(unique_id=h.unique_id.astype(str))


def test_matches_statsforecast_seasonal_naive():
    from statsforecast import StatsForecast
    from statsforecast.models import SeasonalNaive as SFSN
    h = _hist()
    m = SeasonalNaive({"season": "weekly"})
    cfg = {"freq": "h", "freq_alias": "h"}
    m.cfg = cfg
    m.fit(h, None, cfg)
    ours = m.predict(24, None, history=h).set_index(["unique_id", "ds"])["p50"]
    sf = StatsForecast(models=[SFSN(season_length=168)], freq="h").forecast(df=h, h=24)
    sf = sf.reset_index() if "unique_id" not in sf.columns else sf
    sf["unique_id"] = sf["unique_id"].astype(str)
    theirs = sf.set_index(["unique_id", "ds"])["SeasonalNaive"]
    np.testing.assert_allclose(ours.loc[theirs.index].to_numpy(), theirs.to_numpy())
