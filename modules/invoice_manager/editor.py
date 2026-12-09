from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
STATUSES = {"Draft", "Unpaid", "Paid", "Void"}


def decimal_value(value, label, maximum):
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"Invalid {label}.")

    if not number.is_finite():
        raise ValueError(f"Invalid {label}.")

    if number < 0 or number > Decimal(str(maximum)):
        raise ValueError(f"{label} is outside the allowed range.")

    return number


def cents(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def validate_invoice(form):

    invoice_date = form.get("invoice_date", "").strip()

    try:
        date.fromisoformat(invoice_date)
    except ValueError:
        raise ValueError("Please enter a valid invoice date.")

    status = form.get("status", "").strip()

    if status not in STATUSES:
        raise ValueError("Invalid invoice status.")

    notes = form.get("notes", "").strip()

    if len(notes) > 10000:
        raise ValueError("Invoice notes are too long.")

    descriptions = form.getlist("description[]")
    quantities = form.getlist("quantity[]")
    prices = form.getlist("unit_price[]")

    if not (
        len(descriptions) == len(quantities) == len(prices)
    ):
        raise ValueError("Invoice service lines are incomplete.")

    if len(descriptions) > 100:
        raise ValueError("Too many invoice service lines.")

    items = []
    subtotal = Decimal("0.00")

    for desc, qty, price in zip(
        descriptions, quantities, prices
    ):
        desc = desc.strip()

        if not desc:
            if price.strip() and decimal_value(
                price, "unit price", 1000000
            ) != 0:
                raise ValueError(
                    "Every priced line needs a description."
                )
            continue

        if len(desc) > 255:
            raise ValueError(
                "Service descriptions cannot exceed 255 characters."
            )

        quantity = decimal_value(qty, "quantity", 10000)
        unit_price = cents(
            decimal_value(price, "unit price", 1000000)
        )

        if quantity <= 0:
            raise ValueError("Quantity must be greater than zero.")

        line_total = cents(quantity * unit_price)
        subtotal += line_total

        items.append({
            "description": desc,
            "quantity": float(quantity),
            "unit_price": float(unit_price),
            "line_total": float(line_total)
        })

    if not items and status in {"Unpaid", "Paid"}:
        raise ValueError(
            "A finalized invoice needs at least one service line."
        )

    tax_rate = decimal_value(
        form.get("tax_rate", "0"),
        "tax rate",
        100
    )

    tax = cents(subtotal * tax_rate / Decimal("100"))
    total = cents(subtotal + tax)

    return {
        "invoice_date": invoice_date,
        "status": status,
        "notes": notes,
        "items": items,
        "subtotal": float(subtotal),
        "tax": float(tax),
        "total": float(total)
    }
