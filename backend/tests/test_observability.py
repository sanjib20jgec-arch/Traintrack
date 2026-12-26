from app.observability import RequestMetrics


def test_request_metrics_include_latency_and_errors():
    metrics = RequestMetrics()
    metrics.record("/api/v1/trains/{train_number}", 200, 125)
    metrics.record("/api/v1/trains/{train_number}", 500, 250)

    snap = metrics.snapshot()
    assert snap["requests"] == 2
    assert snap["errors"] == 1
    assert snap["by_status"] == {200: 1, 500: 1}
    latency = snap["latency_seconds"]["/api/v1/trains/{train_number}"]
    assert latency["count"] == 2
    assert latency["sum"] == 0.375
    assert latency["max"] == 0.25

    text = metrics.prometheus({"simulator_tick_age_seconds": 2.5})
    assert 'traintrack_http_request_duration_seconds_count{path="/api/v1/trains/{train_number}"} 2' in text
    assert "traintrack_simulator_tick_age_seconds 2.5" in text


def test_metric_labels_are_escaped():
    metrics = RequestMetrics()
    metrics.record('/bad"path\n', 200, 1)
    text = metrics.prometheus()
    assert 'path="/bad\\"path\\n"' in text
