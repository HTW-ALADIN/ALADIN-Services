from src.graph_assessment_service.cli import ROUTES, parser


def test_cli_mirrors_every_assessment_route() -> None:
    assert set(ROUTES) == {
        "isomorphism",
        "edit-distance",
        "mapping",
        "catalogue-feedback",
        "llm-feedback",
        "normalize-labels",
        "validate-notation",
        "transform-notation",
    }


def test_cli_accepts_health_command() -> None:
    args = parser().parse_args(["health"])
    assert args.command == "health"
