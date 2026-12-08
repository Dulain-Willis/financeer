"""Matching: the key a transaction is matched on.

The key is Plaid's clean merchant name when there is one. Otherwise it is the
transaction's description with every word that contains a digit removed, so
reference numbers and payment IDs don't stop two payments from matching.
Matching is by exact equality of keys.

The description used is Plaid's `name`, not the raw bank description: on the
owner's real data it groups payroll, Zelle and Venmo the way a person would.
"""


def matching_key(merchant_name: str | None, description: str) -> str:
    if merchant_name and merchant_name.strip():
        return " ".join(merchant_name.split())
    return without_digit_words(description)


def without_digit_words(text: str) -> str:
    """'ZELLE PAYMENT ID 8812 TO' -> 'ZELLE PAYMENT ID TO'."""
    return " ".join(word for word in text.split() if not any(c.isdigit() for c in word))

