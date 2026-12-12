import pytest
from conftest import verified_test_postgres_url


@pytest.mark.parametrize("url", [
    "postgresql://test@remote.example:55439/tracestory_test_async",
    "postgresql://test@127.0.0.1:5432/tracestory_test_async",
    "postgresql://test@127.0.0.1:55439/tracestory",
])
def test_production_or_ambiguous_database_targets_are_refused(url):
    with pytest.raises(RuntimeError):
        verified_test_postgres_url(url)
