import payments_analytics as pa


def test_every_registration_entry_counts_with_or_without_a_date():
    lead = {"enrolled_at": "2026-03-10", "registration_fees": 35000, "registration_payments": [
        {"amount": 10000, "date": None}, {"amount": 20000, "date": "2026-04-02"}, {"amount": 5000}]}
    events = pa.payment_events(lead)
    assert sum(e["amount"] for e in events) == 35000
    assert [(e["date"], e["approx"]) for e in events] == [
        ("2026-03-10", True), ("2026-04-02", False), ("2026-03-10", True)]
