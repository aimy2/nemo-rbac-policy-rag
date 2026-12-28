from app.services import groundedness, pii


def test_pii_scan_detects_types():
    text = "Mail jane.doe@corp.com or call (555) 123-4567; SSN 123-45-6789; card 4111 1111 1111 1111"
    found = pii.scan(text)
    assert {"email", "phone", "ssn", "credit_card"} <= set(found)


def test_pii_ignores_non_luhn_numbers_and_plain_text():
    assert not pii.has_pii("Policy 1234 5678 9012 3456 applies from 2024-01-15.")
    assert not pii.has_pii("What is the NIST AI RMF govern function?")


def test_pii_mask():
    masked = pii.mask("Contact jane.doe@corp.com now")
    assert "jane.doe" not in masked and "[EMAIL]" in masked


def test_groundedness_supported_vs_unsupported():
    ctx = "Employees must complete annual security awareness training and report incidents within 24 hours."
    assert groundedness.is_grounded("Employees must report incidents within 24 hours.", ctx, 0.35)
    assert not groundedness.is_grounded("Quarterly dividends are paid to shareholders in cash.", ctx, 0.35)


def test_groundedness_not_found_always_ok_and_empty_context_fails():
    assert groundedness.is_grounded("I cannot find this information in your accessible documents.", "", 0.35)
    assert not groundedness.is_grounded("Some claim about policy.", "", 0.35)
