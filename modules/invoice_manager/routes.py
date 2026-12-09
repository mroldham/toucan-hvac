import hashlib
import json
import secrets

from datetime import datetime, timezone
from decimal import Decimal

from flask import (
    Blueprint, render_template, request,
    session, abort, redirect, url_for, flash
)

from .editor import validate_invoice, cents
from .filters import parse_date

STATUSES = ("Draft", "Unpaid", "Paid", "Void")


def snapshot(invoice, items):
    fields = (
        "invoice_number", "invoice_date",
        "customer_id", "property_id", "job_id",
        "status", "notes", "subtotal", "tax", "total"
    )

    data = {
        field: getattr(invoice, field)
        for field in fields
    }

    data["items"] = [
        {
            "description": item.description,
            "quantity": item.quantity,
            "unit_price": item.unit_price,
            "line_total": item.line_total
        }
        for item in items
    ]

    return data


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(
            data, sort_keys=True, default=str
        ).encode("utf-8")
    ).hexdigest()


def create_blueprint(
    db, Customer, Property,
    ToucanInvoice, ToucanInvoiceItem,
    InvoiceRevision,
    login_required, admin_required, current_user
):

    bp = Blueprint("invoice_manager", __name__)

    @bp.route(
        "/invoice-center/<int:invoice_id>/edit",
        methods=["GET", "POST"]
    )
    @login_required
    @admin_required
    def edit_invoice(invoice_id):


        if request.method == "POST":
            import sqlalchemy as sa

            if db.engine.dialect.name == "sqlite":
                db.session.execute(sa.text("BEGIN IMMEDIATE"))

        invoice = ToucanInvoice.query.get_or_404(invoice_id)

        items = ToucanInvoiceItem.query.filter_by(
            invoice_id=invoice.id
        ).order_by(ToucanInvoiceItem.id).all()

        before = snapshot(invoice, items)
        version = fingerprint(before)

        customers = Customer.query.order_by(
            Customer.last_name, Customer.first_name
        ).all()

        properties = Property.query.order_by(
            Property.address
        ).all()

        status = (invoice.status or "").strip()

        if status.lower() in {
            "sent", "past due", "open", "overdue"
        }:
            status = "Unpaid"

        date_value = parse_date(invoice.invoice_date)

        tax_rate = (
            Decimal(str(invoice.tax or 0))
            / Decimal(str(invoice.subtotal))
            * 100
            if invoice.subtotal else Decimal("0")
        )

        values = {
            "customer_id": invoice.customer_id,
            "property_id": invoice.property_id,
            "invoice_date": (
                date_value.isoformat() if date_value else ""
            ),
            "status": status,
            "notes": invoice.notes or "",
            "tax_rate": format(tax_rate, ".12f"),
            "items": before["items"]
        }

        error = None

        if request.method == "POST":

            expected = session.get("invoice_csrf_token", "")
            supplied = request.form.get("csrf_token", "")

            if (
                not expected or not supplied
                or not supplied.isascii()
                or not secrets.compare_digest(expected, supplied)
            ):
                abort(403)

            if request.form.get("version") != version:
                abort(
                    409,
                    description="Invoice has changed. Please reopen it."
                )

            for key in (
                "customer_id", "property_id",
                "invoice_date", "status", "notes", "tax_rate"
            ):
                values[key] = request.form.get(key, "")

            values["items"] = [
                {
                    "description": d,
                    "quantity": q,
                    "unit_price": p
                }
                for d, q, p in zip(
                    request.form.getlist("description[]"),
                    request.form.getlist("quantity[]"),
                    request.form.getlist("unit_price[]")
                )
            ]

            try:

                # Initialize only the invoice history table.
                InvoiceRevision.__table__.create(
                    bind=db.session.connection(),
                    checkfirst=True
                )

                data = validate_invoice(request.form)

                customer_id = int(values["customer_id"] or 0)
                property_id = int(values["property_id"] or 0)

                customer = (
                    db.session.get(Customer, customer_id)
                    if customer_id else None
                )

                prop = (
                    db.session.get(Property, property_id)
                    if property_id else None
                )

                if customer_id and not customer:
                    raise ValueError("Customer not found.")

                if property_id and not prop:
                    raise ValueError("Property not found.")

                if prop and prop.customer_id != customer_id:
                    raise ValueError(
                        "Select a property belonging to this customer."
                    )

                if data["status"] in {"Paid", "Unpaid"} and not customer:
                    raise ValueError(
                        "Please select a customer."
                    )

                old_amounts = [
                    (
                        Decimal(str(i.quantity or 0)),
                        Decimal(str(i.unit_price or 0))
                    )
                    for i in items
                ]

                new_amounts = [
                    (
                        Decimal(str(i["quantity"])),
                        Decimal(str(i["unit_price"]))
                    )
                    for i in data["items"]
                ]

                same_amounts = old_amounts == new_amounts

                same_rate = (
                    Decimal(values["tax_rate"])
                    == Decimal(format(tax_rate, ".12f"))
                )

                if same_amounts:

                    data["subtotal"] = invoice.subtotal

                    for old, new in zip(items, data["items"]):
                        new["line_total"] = old.line_total

                    if same_rate:
                        data["tax"] = invoice.tax
                        data["total"] = invoice.total
                    else:
                        subtotal = Decimal(
                            str(invoice.subtotal or 0)
                        )
                        tax = cents(
                            subtotal
                            * Decimal(values["tax_rate"])
                            / 100
                        )
                        data["tax"] = float(tax)
                        data["total"] = float(
                            cents(subtotal + tax)
                        )

                invoice.customer_id = customer_id or None
                invoice.property_id = property_id or None

                for key in (
                    "invoice_date", "status", "notes",
                    "subtotal", "tax", "total"
                ):
                    setattr(invoice, key, data[key])

                new_items = []

                for index, row in enumerate(data["items"]):

                    if index < len(items):
                        item = items[index]
                        for key, value in row.items():
                            setattr(item, key, value)
                    else:
                        item = ToucanInvoiceItem(
                            invoice_id=invoice.id,
                            **row
                        )
                        db.session.add(item)

                    new_items.append(item)

                for item in items[len(new_items):]:
                    db.session.delete(item)

                db.session.flush()

                after = snapshot(invoice, new_items)

                if before != after:

                    db.session.add(
                        InvoiceRevision(
                            invoice_id=invoice.id,
                            actor_id=current_user().id,
                            changed_at=datetime.now(timezone.utc),
                            reason="Invoice edited",
                            before_json=json.dumps(before, default=str),
                            after_json=json.dumps(after, default=str)
                        )
                    )

                db.session.commit()

                flash("Invoice updated successfully.")

                return redirect(
                    url_for(
                        "toucan_invoice_detail",
                        invoice_id=invoice.id
                    )
                )

            except (ValueError, ArithmeticError) as exc:
                db.session.rollback()
                error = str(exc)

            except Exception:
                db.session.rollback()
                raise

        return render_template(
            "edit_toucan_invoice.html",
            invoice=invoice,
            customers=customers,
            properties=properties,
            values=values,
            version=version,
            error=error,
            user=current_user(),
            statuses=STATUSES
        ), 200, {
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer"
        }

    return bp
