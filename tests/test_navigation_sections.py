"""The ten navigation sections and role visibility (pure logic)."""
from src.ui import nav


def test_there_are_exactly_ten_sections_in_blueprint_order():
    titles = [s.title for s in nav.SECTIONS]
    assert titles == [
        "Executive overview", "Loan portfolio", "Document intelligence", "Audit findings",
        "Risk monitoring", "Workflow tasks", "Maker-checker queue", "Identity and security",
        "Reports", "Administration",
    ]


def test_admin_sees_everything():
    assert len(nav.visible_sections(["admin"])) == 10


def test_viewer_sees_only_read_sections():
    keys = nav.section_keys(["viewer"])
    assert keys == ["portfolio", "findings", "reports"]


def test_maker_cannot_see_executive_or_identity():
    keys = nav.section_keys(["maker"])
    assert "executive" not in keys and "identity" not in keys and "administration" not in keys
    assert "documents" in keys and "maker_checker" in keys


def test_checker_has_queue_and_tasks_but_no_document_intelligence():
    keys = nav.section_keys(["checker"])
    assert "maker_checker" in keys and "tasks" in keys
    assert "documents" not in keys


def test_identity_provider_role_names_are_normalised():
    assert nav.normalise_roles(["audit-approver", "AUDIT-USER", "/admin"]) == frozenset({"checker", "maker", "admin"})


def test_unknown_or_missing_roles_see_nothing():
    assert nav.visible_sections([]) == []
    assert nav.visible_sections(["something-else"]) == []
    assert nav.visible_sections(None) == []
