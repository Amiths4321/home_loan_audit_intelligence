import pytest
from fastapi.testclient import TestClient

from src.security.auth import  decode_access_token
from src.security.rbac import (
    OrgLevel, Permission, Principal, UserRole,
    has_permission, is_within_scope,
)
from src.api.main import app


def principal(role=UserRole.BRANCH_MAKER, level=OrgLevel.BRANCH, unit="BR001"):
    return Principal("tester-01", role, level, unit)


def test_token_round_trip(keycloak_test_identity):
    token = keycloak_test_identity(
        role=UserRole.BRANCH_MAKER.value,
        org_level=OrgLevel.BRANCH.value,
        org_unit_id="BR001",
    )
    decoded = decode_access_token(token)
    assert decoded.user_id == "test-user"
    assert decoded.role == UserRole.BRANCH_MAKER
    assert decoded.org_level == OrgLevel.BRANCH
    assert decoded.org_unit_id == "BR001"


def test_tampered_token_rejected(keycloak_test_identity):
    token = keycloak_test_identity(
        role=UserRole.BRANCH_MAKER.value,
        org_level=OrgLevel.BRANCH.value,
        org_unit_id="BR001",
    )
    header, payload, signature = token.split(".")
    replacement = "B" if signature[0] != "B" else "A"
    tampered = f"{header}.{payload}.{replacement}{signature[1:]}"
    with pytest.raises((ValueError, Exception)):
        decode_access_token(tampered)


def test_branch_maker_permissions_are_limited():
    maker = principal()
    assert has_permission(maker, Permission.UPLOAD_DOCUMENT)
    assert has_permission(maker, Permission.RESPOND_TO_FINDING)
    assert not has_permission(maker, Permission.CLOSE_FINDING)
    assert not has_permission(maker, Permission.MANAGE_RULES)


def test_branch_scope_is_fail_closed():
    maker = principal()
    assert is_within_scope(maker, branch_id="BR001")
    assert not is_within_scope(maker, branch_id="BR002")
    assert not is_within_scope(maker, region_id="REG01")


def test_identity_endpoint_requires_bearer_token():
    client = TestClient(app)
    response = client.get("/api/v1/me")
    assert response.status_code == 401


def test_identity_endpoint_returns_claims(keycloak_test_identity):
    client = TestClient(app)
    token = keycloak_test_identity(
        role=UserRole.BRANCH_MAKER.value,
        org_level=OrgLevel.BRANCH.value,
        org_unit_id="BR001",
    )
    response = client.get(
        "/api/v1/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.json()["user_id"] == "test-user"

def test_branch_maker_cannot_be_assigned_zone_scope():
    with pytest.raises(ValueError):
        Principal(
            "maker-01",
            UserRole.BRANCH_MAKER,
            OrgLevel.ZONAL_OFFICE,
            "ZONE_WEST",
        )


def test_zonal_auditor_cannot_access_another_zone():
    zonal = Principal(
        "zonal-01",
        UserRole.ZONAL_AUDITOR,
        OrgLevel.ZONAL_OFFICE,
        "ZONE_WEST",
    )
    assert is_within_scope(zonal, zone_id="ZONE_WEST")
    assert not is_within_scope(zonal, zone_id="ZONE_NORTH")


def test_regional_auditor_cannot_access_another_region():
    regional = Principal(
        "regional-01",
        UserRole.REGIONAL_AUDITOR,
        OrgLevel.REGIONAL_OFFICE,
        "REG_WEST_1",
    )
    assert is_within_scope(regional, region_id="REG_WEST_1")
    assert not is_within_scope(regional, region_id="REG_NORTH_1")


def test_filter_authorized_records_excludes_other_branches():
    from src.security.rbac import filter_authorized_records

    maker = principal()
    records = [
        {"loan_id": "L001", "branch_id": "BR001"},
        {"loan_id": "L002", "branch_id": "BR002"},
    ]
    result = filter_authorized_records(maker, records)
    assert [row["loan_id"] for row in result] == ["L001"]


def test_filter_authorized_records_enforces_permission():
    from src.security.rbac import filter_authorized_records

    maker = principal()
    records = [{"loan_id": "L001", "branch_id": "BR001"}]

    with pytest.raises(PermissionError):
        filter_authorized_records(
            maker,
            records,
            required_permission=Permission.CLOSE_FINDING,
        )

def test_heron_developer_has_global_permissions_and_scope():
    developer = Principal(
        "developer-01", UserRole.HERON_DEVELOPER,
        OrgLevel.HEAD_OFFICE, "HERON_GLOBAL"
    )
    assert all(has_permission(developer, permission) for permission in Permission)
    assert is_within_scope(developer, branch_id="BR001")
    assert is_within_scope(developer, branch_id="BR999")


