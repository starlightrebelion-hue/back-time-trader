import pytest

from qmf.data.synthetic import synthetic_bars, feed_from_dataframe


@pytest.fixture(scope="session")
def synthetic_df():
    return synthetic_bars(n=4000, seed=7)


@pytest.fixture(scope="session")
def synthetic_feed(synthetic_df):
    return feed_from_dataframe(synthetic_df)
