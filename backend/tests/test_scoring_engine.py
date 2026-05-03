from app.services.scoring_engine import ScoringEngine


def test_weight_normalization_sums_to_one():
    normalized = ScoringEngine.normalize_weights(
        {"growth": 0.9, "stability": 0.3, "concentration": 0.0, "geo": 0.0, "ops": 0.0}
    )
    total = sum(normalized.values())
    assert abs(total - 1.0) < 1e-9
    assert normalized["growth"] > normalized["stability"]


def test_compute_rdi_with_explicit_weights():
    score = ScoringEngine.compute_rdi(
        growth_score=80.0,
        stability_score=70.0,
        product_score=60.0,
        geo_score=50.0,
        ops_score=40.0,
        weights={"growth": 1.0, "stability": 0.0, "concentration": 0.0, "geo": 0.0, "ops": 0.0},
    )
    assert score == 80.0

