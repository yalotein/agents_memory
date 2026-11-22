from agents_memory.platform.gateway.policy import DENIED_FAMILIES


def test_cases_cover_every_denied_family_exactly():
    from scripts.acceptance.scenarios import repros

    denied = {(c.method, c.path) for c in repros.CASES if c.kind == "denied"}
    assert denied == set(DENIED_FAMILIES)
    assert all(
        c.expect_status == 403 and c.expect_code == "ROUTE_NOT_ALLOWED"
        for c in repros.CASES
        if c.kind == "denied"
    )


def test_named_cases_present():
    from scripts.acceptance.scenarios import repros

    assert {
        "own_team_documents_control",
        "removed_pinned_key_agent",
        "removed_pinned_key_prompt_templates",
        "service_token_never_returned",
        "dead_platform_503",
        "session_survives_platform_restart",
    } <= {c.name for c in repros.CASES}
