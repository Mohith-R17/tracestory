import pytest
from backend.services.rca import calculate_rca, calculate_severity, detect_incident


@pytest.mark.parametrize("duration,expected", [(100, 60), (100.01, 61.0001), (3000, 90), (4000, 90)])
def test_original_score_weights_and_absolute_latency_boundary(duration, expected):
    root, _ = calculate_rca([dict(span_id="s", duration_ms=duration, status="OK", attributes={})], duration)
    assert root["score"] == pytest.approx(expected)


def test_original_error_attribute_and_leaf_bonuses():
    root, _ = calculate_rca([dict(span_id="s", duration_ms=100, status="ERROR", attributes={"error": "x"})], 100)
    assert root["score"] == 180


@pytest.mark.parametrize("total,expected", [(150, False), (150.01, True)])
def test_original_latency_dominance_minimum(total, expected):
    spans = [dict(duration_ms=total * 0.7, status="OK"), dict(duration_ms=total * 0.3, status="OK")]
    assert detect_incident(spans, total)[0] is expected


@pytest.mark.parametrize("errors,share,total,average,expected", [
    (2, .5, 100, 0, "CRITICAL"), (2, .49, 1500, 0, "MEDIUM"),
    (2, .49, 1500.01, 0, "CRITICAL"), (1, .5, 100, 0, "HIGH"),
    (1, .49, 100, 0, "MEDIUM"), (0, .7, 500, 0, "LOW"),
    (0, .7, 500.01, 0, "MEDIUM"), (0, .2, 2500, 0, "MEDIUM"),
    (0, .2, 2500.01, 0, "HIGH"), (0, .2, 2100, 1000, "HIGH"),
])
def test_original_severity_thresholds(errors, share, total, average, expected):
    assert calculate_severity(errors, share, total, average) == expected
