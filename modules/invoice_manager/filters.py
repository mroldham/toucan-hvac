from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

def normalize(value):
    return str(value or "").strip().casefold()

def parse_date(value):
    for pattern in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y"):
        try:
            return datetime.strptime(
                str(value or "").strip(), pattern
            ).date()
        except ValueError:
            continue
    return None

def money(value):
    return Decimal(str(value or 0)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

def filter_invoices(invoices, customers, properties,
                    query="", start="", end="",
                    status="all", sort="newest"):

    query = normalize(query).lstrip("#")
    status = normalize(status)
    start_date = parse_date(start)
    end_date = parse_date(end)

    if start and not start_date:
        raise ValueError("Invalid beginning date.")

    if end and not end_date:
        raise ValueError("Invalid ending date.")

    if start_date and end_date and start_date > end_date:
        raise ValueError("Beginning date must precede ending date.")

    def customer_name(inv):
        c = customers.get(inv.customer_id)
        if not c:
            return ""
        return f"{c.first_name or ''} {c.last_name or ''}"

    def invoice_status(inv):
        return normalize(inv.status)

    results = []

    for inv in invoices:
        c = customers.get(inv.customer_id)
        p = properties.get(inv.property_id)
        date = parse_date(inv.invoice_date)

        searchable = " ".join([
            str(inv.invoice_number or ""),
            str(inv.invoice_date or ""),
            customer_name(inv),
            str(c.phone or "") if c else "",
            str(c.mailing_address or "") if c else "",
            str(p.property_name or "") if p else "",
            str(p.address or "") if p else ""
        ])

        if query and query not in normalize(searchable):
            continue

        if start_date and (not date or date < start_date):
            continue

        if end_date and (not date or date > end_date):
            continue

        results.append(inv)

    paid_statuses = {"paid"}
    unpaid_statuses = {"unpaid", "sent", "open", "overdue", "past due"}
    draft_statuses = {"draft"}

    buckets = {
        "paid": paid_statuses,
        "unpaid": unpaid_statuses,
        "draft": draft_statuses
    }

    if status not in {"all", "paid", "unpaid", "draft", "other"}:
        raise ValueError("Invalid invoice status filter.")

    known = paid_statuses | unpaid_statuses | draft_statuses

    if status in buckets:
        results = [
            i for i in results
            if invoice_status(i) in buckets[status]
        ]
    elif status == "other":
        results = [
            i for i in results
            if invoice_status(i) not in known
        ]

    def date_key(inv):
        date = parse_date(inv.invoice_date)
        return date.toordinal() if date else 0

    if sort == "oldest":
        results.sort(key=lambda i: (date_key(i), i.id))
    elif sort == "customer":
        results.sort(key=lambda i: (
            normalize(getattr(customers.get(i.customer_id),
                              "last_name", "")),
            normalize(customer_name(i)),
            i.id
        ))
    elif sort == "highest":
        results.sort(key=lambda i: money(i.total), reverse=True)
    elif sort == "lowest":
        results.sort(key=lambda i: money(i.total))
    elif sort == "number":
        def number_key(inv):
            value = str(inv.invoice_number or "")
            if value.isdecimal():
                return (0, int(value), "")
            return (1, 0, value.casefold())
        results.sort(key=number_key)
    else:
        results.sort(
            key=lambda i: (date_key(i), i.id),
            reverse=True
        )

    totals = {
        "count": len(results),
        "paid": Decimal("0.00"),
        "unpaid": Decimal("0.00"),
        "draft": Decimal("0.00"),
        "other": Decimal("0.00")
    }

    for inv in results:
        value = invoice_status(inv)
        amount = money(inv.total)

        if value in paid_statuses:
            totals["paid"] += amount
        elif value in unpaid_statuses:
            totals["unpaid"] += amount
        elif value in draft_statuses:
            totals["draft"] += amount
        else:
            totals["other"] += amount

    totals["invoiced"] = totals["paid"] + totals["unpaid"]

    return results, totals
