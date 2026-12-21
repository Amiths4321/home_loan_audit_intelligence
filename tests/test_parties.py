"""Party extraction and reconciliation on fictional documents."""
from src.audit_engine import parties as pt

AGREEMENT = """Page 1
LOAN AGREEMENT
Loan Account No: HL-2026-004218

Role                Name                 Capacity
Borrower            Aarav Mehta          Individual
Co-borrower         Nisha Mehta          Joint
Co-borrower         Rohan Mehta          Joint
Guarantor           Vikram Shah          Guarantor
Lender              First Fictional Bank Lender
Witness             Rakesh Kumar         Witness
Date of Birth: 14/03/1985
Address: 12 Lake View Road, Pune 411001
"""


def one(text, doc="a.pdf"):
    return pt.extract_parties([text], doc)


def roles(ex):
    return {(p.name, p.role) for p in ex.parties}


def test_table_roles_multiple_coborrowers_and_guarantor():
    ex = one(AGREEMENT)
    assert roles(ex) == {
        ("Aarav Mehta", pt.BORROWER), ("Nisha Mehta", pt.CO_BORROWER),
        ("Rohan Mehta", pt.CO_BORROWER), ("Vikram Shah", pt.GUARANTOR),
    }


def test_guarantor_never_becomes_coborrower_and_lender_witness_excluded():
    ex = one(AGREEMENT)
    names = {p.name for p in ex.parties}
    assert "Vikram Shah" in names and not any(p.role == pt.CO_BORROWER and p.name == "Vikram Shah" for p in ex.parties)
    assert "First Fictional Bank" not in " ".join(names) and "Rakesh Kumar" not in names


def test_evidence_page_document_and_confidence_are_kept():
    ex = pt.extract_parties(["intro", AGREEMENT], "agreement.pdf")
    p = next(p for p in ex.parties if p.name == "Aarav Mehta")
    assert p.document == "agreement.pdf" and p.page == 2 and "Aarav Mehta" in p.source_text
    assert 0 < p.confidence <= 0.9 and p.verification_status == "UNVERIFIED" and p.capacity == "Individual"


def test_loan_reference_with_evidence():
    ex = one(AGREEMENT)
    assert [(r.value, r.page) for r in ex.loan_references] == [("HL-2026-004218", 1)]
    assert one("Loan Number: ABCDEF").loan_references == ()  # no digit -> not accepted


def test_dob_and_address_attach_only_to_the_nearby_party():
    text = "Borrower: Aarav Mehta\nDate of Birth: 14/03/1985\nAddress: 12 Lake View Road, Pune 411001\n"
    p = one(text).parties[0]
    assert p.dob == "14/03/1985" and p.address.startswith("12 Lake View") and "14/03/1985" in p.dob_evidence


def test_unattributed_dob_is_reported_not_guessed():
    ex = one("Some narrative.\nDate of Birth: 14/03/1985\n")
    assert not ex.parties and ex.issues


def test_label_then_name_on_next_line():
    ex = one("Primary Borrower\nAarav Mehta\n")
    assert roles(ex) == {("Aarav Mehta", pt.BORROWER)} and ex.parties[0].confidence == 0.8


def test_same_line_pair_is_not_merged():
    ex = one("Borrower: Aarav Mehta  |  Co-borrower: Nisha Mehta\n")
    assert ex.parties == ()  # ambiguous single-line pair is left for human review, never guessed


def test_negative_cases():
    for text in [
        "The borrower shall repay the amount on demand.",
        "Borrower: the Bank",
        "Borrower: Not Applicable",
        "Borrower: aarav mehta",
        "Guarantee: Vikram Shah",
        "Authorised Signatory: Rakesh Kumar",
        "Borrower\nLoan Amount",
        "Borrower       Nisha Mehta     Co-borrower",   # role/capacity contradiction
        "Guarantor      Nisha Mehta     Co-borrower",
    ]:
        assert one(text).parties == (), text


def test_honorific_removed_and_initials_accepted():
    ex = one("Borrower: Mr. Aarav Mehta\nCo-applicant: A. Mehta\n")
    assert {p.name for p in ex.parties} == {"Aarav Mehta", "A. Mehta"}


def test_name_relations():
    r = pt.name_relation
    assert r("Aarav Mehta", "AARAV MEHTA") == "EXACT"
    assert r("Mehta Aarav", "Aarav Mehta") == "SAME_TOKENS"
    assert r("A. Mehta", "Aarav Mehta") == "POSSIBLE"
    assert r("Aarav Mehta", "Aryan Mehta") == "DIFFERENT"
    assert r("Aarav Mehta", "Nisha Mehta") == "DIFFERENT"
    assert r("Mr. Aarav Mehta", "Aarav Mehta") == "EXACT"


def _doc(*pairs, doc="d"):
    return [pt.Party(n, r, doc, 1, n, 0.9) for n, r in pairs]


def test_reconcile_consistent_across_documents_and_corroboration():
    docs = {"sanction": _doc(("Aarav Mehta", pt.BORROWER), ("Nisha Mehta", pt.CO_BORROWER), doc="sanction"),
            "agreement": _doc(("Aarav Mehta", pt.BORROWER), ("Nisha Mehta", pt.CO_BORROWER), doc="agreement")}
    rec = pt.reconcile_parties(docs)
    assert all(i.status == "CONSISTENT" for i in rec.identities) and not rec.conflicts
    marked = pt.mark_corroborated(docs)
    assert all(p.verification_status == "CORROBORATED" for plist in marked.values() for p in plist)
    assert all(p.verification_status == "UNVERIFIED" for plist in docs.values() for p in plist)  # input unchanged


def test_reconcile_flags_initials_and_role_conflict_and_two_primary_borrowers():
    docs = {"a": _doc(("Aarav Mehta", pt.BORROWER), ("Vikram Shah", pt.GUARANTOR), doc="a"),
            "b": _doc(("A. Mehta", pt.BORROWER), ("Vikram Shah", pt.CO_BORROWER), doc="b")}
    rec = pt.reconcile_parties(docs)
    statuses = {i.names[0]: i.status for i in rec.identities}
    assert statuses["A. Mehta"] == "NEEDS_REVIEW"
    assert statuses["Vikram Shah"] == "ROLE_CONFLICT" and any("Vikram Shah" in c for c in rec.conflicts)
    other = pt.reconcile_parties({"a": _doc(("Aarav Mehta", pt.BORROWER)), "b": _doc(("Rohan Verma", pt.BORROWER))})
    assert any("2 different people" in c for c in other.conflicts)
    assert pt.mark_corroborated(docs)["a"][1].verification_status == "UNVERIFIED"


def test_real_style_sample_text():
    # table text as produced by PDF text extraction (label and value on separate lines)
    text = "Role\nName\nCapacity\nBorrower\nAarav Mehta\nIndividual\n"
    # separate-line tables are only accepted when label and name are on adjacent lines
    ex = one(text)
    assert ("Aarav Mehta", pt.BORROWER) in roles(ex)
