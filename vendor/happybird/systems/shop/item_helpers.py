"""Small pure helpers shared by the purchase, bundle and catalog code."""


def apply_discount(price, percent):
    """Price after a percentage discount: every currency is reduced but never below 1."""
    if not percent:
        return dict(price)
    return {c: max(1, int(round(a * (100 - percent) / 100.0))) for c, a in price.items()}


def multiply_price(price, qty):
    return {c: a * qty for c, a in price.items()}
