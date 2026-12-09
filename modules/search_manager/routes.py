from datetime import datetime
import re

from flask import Blueprint, render_template, request, url_for, abort
from sqlalchemy import String, cast, func, or_, and_


def create_blueprint(
    Customer, Property, Equipment, ServiceJob,
    ToucanInvoice, login_required, admin_required,
    current_user
):
    bp = Blueprint("search_manager", __name__)

    def match(column, value):
        value = value.replace("\\", "\\\\")
        value = value.replace("%", "\\%")
        value = value.replace("_", "\\_")
        return cast(column, String).ilike(
            "%" + value + "%", escape="\\"
        )

    def name_match(q):
        full_name = (
            Customer.first_name + " " + Customer.last_name
        )
        return or_(
            match(Customer.first_name, q),
            match(Customer.last_name, q),
            match(full_name, q)
        )

    def customer_match(q):
        conditions = [
            name_match(q),
            match(Customer.phone, q),
            match(Customer.secondary_phone, q),
            match(Customer.company_name, q),
            match(Customer.email, q),
            match(Customer.mailing_address, q)
        ]
        digits = re.sub(r"\D", "", q)
        if len(digits) >= 7 and re.fullmatch(
            r"[\d\s()+.-]+", q
        ):
            for column in (
                Customer.phone,
                Customer.secondary_phone
            ):
                phone = column
                for char in (" ", "-", "(", ")", "+", "."):
                    phone = func.replace(phone, char, "")
                conditions.append(match(phone, digits))
        return or_(*conditions)

    def customer_name(customer):
        if not customer:
            return "Unknown customer"
        return (
            customer.first_name + " " + customer.last_name
        )

    def property_match(q):
        return or_(
            match(Property.address, q),
            match(Property.property_name, q)
        )

    def date_match(column, q):
        conditions = [match(column, q)]

        for pattern in (
            "%m/%d/%Y", "%Y-%m-%d",
            "%B %d, %Y", "%b %d, %Y"
        ):
            try:
                date = datetime.strptime(q, pattern)
            except ValueError:
                continue

            conditions.extend([
                match(column, date.strftime("%Y-%m-%d")),
                match(column, date.strftime("%m/%d/%Y")),
                match(
                    column,
                    f"{date.month}/{date.day}/{date.year}"
                )
            ])

        for pattern in ("%B %Y", "%b %Y", "%Y-%m"):
            try:
                date = datetime.strptime(q, pattern)
            except ValueError:
                continue

            conditions.append(
                or_(
                    match(column, date.strftime("%Y-%m")),
                    and_(
                        match(column, date.strftime("%m/")),
                        match(column, str(date.year))
                    )
                )
            )

        return or_(*conditions)

    @bp.get("/admin/search")
    @login_required
    @admin_required
    def search():
        q = request.args.get("q", "").strip()

        if len(q) > 150:
            abort(400)

        groups = []

        if len(q) >= 2:
            customer_ids = Customer.query.filter(
                customer_match(q)
            ).with_entities(Customer.id)

            property_ids = Property.query.filter(
                or_(
                    property_match(q),
                    Property.customer_id.in_(customer_ids)
                )
            ).with_entities(Property.id)

            linked_customers = Property.query.filter(
                Property.id.in_(property_ids)
            ).with_entities(Property.customer_id)

            customers = Customer.query.filter(
                or_(
                    customer_match(q),
                    Customer.id.in_(linked_customers)
                )
            ).order_by(Customer.last_name).limit(51).all()

            properties = Property.query.filter(
                Property.id.in_(property_ids)
            ).order_by(Property.id.desc()).limit(51).all()

            invoices = ToucanInvoice.query.filter(
                or_(
                    match(
                        ToucanInvoice.invoice_number,
                        q.lstrip("#")
                    ),
                    date_match(ToucanInvoice.invoice_date, q),
                    ToucanInvoice.customer_id.in_(customer_ids),
                    ToucanInvoice.property_id.in_(property_ids)
                )
            ).order_by(
                ToucanInvoice.id.desc()
            ).limit(51).all()

            jobs = ServiceJob.query.filter(
                or_(
                    match(ServiceJob.description, q),
                    date_match(ServiceJob.scheduled_date, q),
                    ServiceJob.customer_id.in_(customer_ids),
                    ServiceJob.property_id.in_(property_ids)
                )
            ).order_by(
                ServiceJob.id.desc()
            ).limit(51).all()

            fields = [
                Equipment.unit_name,
                Equipment.heat_type,
                Equipment.filter_size,
                Equipment.refrigerant_type,
                Equipment.model_number,
                Equipment.serial_number,
                Equipment.furnace_model,
                Equipment.furnace_serial,
                Equipment.evaporator_model,
                Equipment.evaporator_serial,
                Equipment.condenser_model,
                Equipment.condenser_serial,
                Equipment.air_handler_model,
                Equipment.air_handler_serial
            ]

            equipment = Equipment.query.filter(
                or_(
                    Equipment.property_id.in_(property_ids),
                    *[match(field, q) for field in fields]
                )
            ).order_by(
                Equipment.id.desc()
            ).limit(51).all()

            def add_group(title, records, formatter):
                groups.append({
                    "title": title,
                    "more": len(records) > 50,
                    "items": [
                        formatter(item)
                        for item in records[:50]
                    ]
                })

            add_group(
                "Customers",
                customers,
                lambda c: {
                    "title": customer_name(c),
                    "detail": c.phone or c.email or "",
                    "url": url_for(
                        "customer_detail",
                        customer_id=c.id
                    )
                }
            )

            add_group(
                "Properties",
                properties,
                lambda p: {
                    "title": p.address,
                    "detail": customer_name(
                        Customer.query.get(p.customer_id)
                    ),
                    "url": url_for(
                        "property_detail",
                        property_id=p.id
                    )
                }
            )

            add_group(
                "Invoices",
                invoices,
                lambda i: {
                    "title": "Invoice #" + (
                        i.invoice_number or str(i.id)
                    ),
                    "detail": " | ".join([
                        customer_name(
                            Customer.query.get(i.customer_id)
                            if i.customer_id else None
                        ),
                        i.invoice_date or "",
                        i.status or "",
                        f"${i.total or 0:,.2f}"
                    ]),
                    "url": url_for(
                        "toucan_invoice_detail",
                        invoice_id=i.id
                    )
                }
            )

            add_group(
                "Service Jobs",
                jobs,
                lambda j: {
                    "title": f"Job #{j.id}",
                    "detail": " | ".join([
                        customer_name(
                            Customer.query.get(j.customer_id)
                            if j.customer_id else None
                        ),
                        j.scheduled_date or "",
                        j.status or ""
                    ]),
                    "url": url_for(
                        "service_job_detail",
                        job_id=j.id
                    )
                }
            )

            add_group(
                "Equipment",
                equipment,
                lambda e: {
                    "title": e.unit_name,
                    "detail": " | ".join(
                        str(value) for value in [
                            e.model_number,
                            e.serial_number,
                            e.filter_size,
                            e.refrigerant_type
                        ] if value
                    ),
                    "url": url_for(
                        "equipment_detail",
                        equipment_id=e.id
                    )
                }
            )

        response = render_template(
            "universal_search.html",
            q=q,
            groups=groups,
            user=current_user()
        )

        return response, 200, {
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer"
        }

    return bp
