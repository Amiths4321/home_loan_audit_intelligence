"""Masking of personal identifiers (Step 2). Synthetic values only."""
from src.security.masking import mask_account, mask_aadhaar, mask_email, mask_pan, mask_phone, mask_text


def test_pan_keeps_only_last_four_characters():
    assert mask_pan("ABCDE1234F") == "******234F"
    assert mask_pan("ABCDE1234F").count("*") == 6
    assert "ABCDE" not in mask_pan("ABCDE1234F")


def test_aadhaar_keeps_only_last_four_digits():
    assert mask_aadhaar("1234 5678 9012") == "********9012"


def test_account_keeps_only_last_four_digits():
    assert mask_account("123456789012") == "********9012"


def test_phone_keeps_only_last_four_digits():
    assert mask_phone("+91 98765 43210") == "********3210"


def test_email_hides_local_part_but_keeps_domain():
    assert mask_email("alice.test@example.org") == "a*********@example.org"


def test_short_values_are_fully_hidden():
    assert mask_account("123") == "***"


def test_mask_text_masks_identifiers_in_running_text():
    text = ("Borrower PAN ABCDE1234F, Aadhaar 1234 5678 9012, a/c no 123456789012, "
            "mobile +91 98765 43210, email alice.test@example.org. Loan amount 5000000.")
    report = mask_text(text)
    assert "ABCDE1234F" not in report.text
    assert "1234 5678 9012" not in report.text
    assert "123456789012" not in report.text
    assert "98765 43210" not in report.text
    assert "alice.test@example.org" not in report.text
    assert "5000000" in report.text   # amounts are not identifiers
    assert report.counts["pan"] == 1 and report.counts["email"] == 1


def test_mask_text_leaves_plain_numbers_and_dates_alone():
    report = mask_text("EMI Rs 24,500 from 01-04-2026 for 240 months.")
    assert report.text == "EMI Rs 24,500 from 01-04-2026 for 240 months."
    assert sum(report.counts.values()) == 0


def test_mask_frame_masks_named_columns_and_leaves_original_unchanged():
    import pandas as pd
    from src.security.masking import mask_frame
    df = pd.DataFrame({"Value": ["ABCDE1234F", "5000000"], "Evidence": ["mobile 98765 43210", "x"], "Page": [1, 2]})
    masked = mask_frame(df, ["Value", "Evidence"])
    assert masked.loc[0, "Value"] == "******234F"
    assert "98765" not in masked.loc[0, "Evidence"]
    assert masked.loc[1, "Value"] == "5000000"
    assert df.loc[0, "Value"] == "ABCDE1234F"   # original unchanged
