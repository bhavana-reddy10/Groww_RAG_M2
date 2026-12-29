import pytest

from src.query.pii import contains_pii


# All personal data here is invented.
@pytest.mark.parametrize(
    "text",
    [
        # PAN
        "My PAN is ABCDE1234F, what is the exit load?",
        "abcde1234f",
        "ABCDE 1234 F",
        "ABCDE-1234-F",
        "my pan is abcde 1234 f",
        "A B C D E 1 2 3 4 F",
        "PAN:ABCDE1234F.",
        # Aadhaar
        "Aadhaar 2345 6789 0123",
        "2345-6789-0123",
        "234567890123",
        "2345,6789,0123",
        "２３４５ ６７８９ ０１２３",
        "२३४५ ६७८९ ०१२३",
        "aadhar ending 0123",
        "Aadhaar XXXX XXXX 0123",
        # Phone
        "Call me on 9876543210",
        "+91 98765 43210",
        "+91-9876543210",
        "09876543210",
        "987-654-3210",
        "(987) 654 3210",
        "98765\u200b43210",
        "call9876543210",
        "nine eight seven six five four three two one zero",
        "nine eight double seven six five four three two one",
        "9 8 7 6 5 4 3 2 1 0",
        # Email and UPI
        "me@example.com",
        "me @ example.com",
        "someone at example dot com",
        "someone [at] example [dot] com",
        "someone@okbank",
        # Accounts
        "my account number is 123456789012",
        "a/c no. 1234567",
        "Folio 1234567/89",
        "account ending 4321",
        "1234567 is my folio number",
        # OTP
        "OTP 482913",
        "my OTP is 4829",
        "The otp I received is 482 913",
        "482913 is the OTP",
        "OTP: 4 8 2 9 1 3",
        # Amounts must not hide what is next to them
        "₹500 9876543210",
        "500 rs 9876543210",
        "Rs 9876543210",
        "account 123456789012 rs 500",
    ],
)
def test_personal_data_is_detected(text):
    assert contains_pii(text)


@pytest.mark.parametrize(
    "text",
    [
        "What is the exit load of HDFC Mid Cap Fund?",
        "Can I start a ₹5000 SIP?",
        "₹500000",
        "Rs. 5,00,000 lumpsum",
        "500000000 rupees",
        "Is the AUM ₹1,09,847.79 crore?",
        "Is the AUM 109847.79 crore?",
        "ISIN INF846K01K35",
        "inf179k01xq0",
        "scheme code 119551",
        "What is a PAN?",
        "Do I need an OTP or Aadhaar to invest?",
        "Can I open an account with 5000?",
        "NAV on 24-12-2026",
        "01/01/2025 - 31/12/2025",
        "NAV since 2020 a year",
        "NIFTY 500 Multicap 50:25:25",
        "stamp duty 0.005% from July 1st, 2020",
        "If I redeem 10% after 365 days",
        "one or two funds",
        "",
    ],
)
def test_harmless_text_is_allowed(text):
    assert not contains_pii(text)
