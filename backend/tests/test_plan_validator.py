from app.repositories import mock_repository
from app.validators import validate_plan


def test_demo_plan_passes_basic_validation():
    plan = mock_repository.get_plan_templates("demo-trip")[0]

    assert validate_plan(plan) == []
