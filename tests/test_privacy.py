from pathlib import Path

import pytest

from app.privacy import HIDDEN, mask, phone


@pytest.mark.parametrize(
    "secret",
    [
        "My OTP is 482913",
        "otp: 4821",
        "UPI pin 1234",
        "మా ఓటీపీ 4821",
        "मेरा ओटीपी है 482913",
        "मेरा ओटीपी ४८२९१३",
        "My Aadhaar is 2345 6789 0123",
        "2345-6789-0123",
        "account number 123456789012",
        "खाता नंबर 12345678901",
        "UAN 100123456789",
        "card 4111 1111 1111 1111",
    ],
)
def test_hides_secrets(secret):
    masked = mask(secret)
    assert HIDDEN in masked
    assert sum(c.isdigit() for c in masked) == 0


@pytest.mark.parametrize(
    "useful",
    [
        "I shared the OTP and lost 25000 rupees",
        "pin code 506004",
        "UTR 412345678901",
        "UPI transaction id 412345678901",
        "call me on 9876543210",
        "+919876543210",
        "PNR 4512345678",
        "train 12723 on 22 December 2026",
        "The bill is 14000, normally 900",
    ],
)
def test_keeps_useful_numbers(useful):
    assert mask(useful) == useful


@pytest.mark.parametrize(
    "typed", ["9876543210", "+91 98765 43210", "09876543210", "919876543210", "९८७६५४३२१०"]
)
def test_reads_mobile_numbers(typed):
    assert phone(typed) == "+919876543210"


@pytest.mark.parametrize("typed", ["", "12345", "1234567890", "987654321", "98765432101", "hello"])
def test_refuses_other_numbers(typed):
    assert phone(typed) == ""


def test_only_the_app_is_uploaded_to_vercel():
    """Vercel's tool ignores .gitignore. Without this list it uploads .env and local.db too."""
    lines = (Path(__file__).parent.parent / ".vercelignore").read_text(encoding="utf-8").splitlines()
    rules = [line for line in lines if line and not line.startswith("#")]
    assert rules == ["/*", "!/app", "!/requirements.txt", "!/schema.sql", "!/vercel.json"]
