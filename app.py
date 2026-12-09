
def vip_customer_summary(customer):
    invoice_total = 0
    invoice_count = 0

    try:
        invoices = ToucanInvoice.query.filter_by(customer_id=customer.id).all()
        invoice_count = len(invoices)
        for inv in invoices:
            invoice_total += float(getattr(inv, "total", 0) or getattr(inv, "amount", 0) or 0)
    except Exception:
        pass

    filter_monthly = float(getattr(customer, "filter_monthly_price", 0) or 0)

    years_active = 0
    try:
        since = getattr(customer, "customer_since", None)
        if since:
            years_active = max(0, (datetime.utcnow() - since).days / 365)
    except Exception:
        pass

    score = 0
    score += min(40, invoice_total / 250)
    score += min(20, invoice_count * 2)
    score += 20 if getattr(customer, "filter_club_member", False) else 0
    score += min(20, years_active * 5)

    if score >= 85:
        tier = "VIP"
    elif score >= 60:
        tier = "Strong"
    elif score >= 35:
        tier = "Growing"
    else:
        tier = "New"

    return {
        "invoice_total": invoice_total,
        "invoice_count": invoice_count,
        "filter_monthly": filter_monthly,
        "filter_annual": filter_monthly * 12,
        "years_active": years_active,
        "score": int(min(score, 100)),
        "tier": tier
    }

import os
import stripe
from datetime import datetime, timedelta
from functools import wraps

from urllib.parse import quote_plus
from geopy.geocoders import Nominatim
import sqlite3
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from PIL import Image
from PIL.ExifTags import TAGS, GPSTAGS


app = Flask(__name__)
app.permanent_session_lifetime = timedelta(hours=8)

geolocator = Nominatim(user_agent="toucan_hvac")
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "toucan-secret-key")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///hvac.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
# Centralized photo storage
if os.environ.get("RENDER") == "true":
    if not os.path.ismount("/var/data"):
        raise RuntimeError("Required persistent disk is unavailable")
    app.config["UPLOAD_FOLDER"] = "/var/data/uploads"
else:
    app.config["UPLOAD_FOLDER"] = os.path.join(
        app.root_path, "static", "uploads"
    )
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024

from modules.photo_manager.formats import SUPPORTED_FORMATS, save_photo

ALLOWED_EXTENSIONS = set(SUPPORTED_FORMATS)

db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(50), default="admin", nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    first_name = db.Column(db.String(120), nullable=False)
    last_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(50))
    company_name = db.Column(db.String(150))
    secondary_phone = db.Column(db.String(50))
    notes = db.Column(db.Text)
    email = db.Column(db.String(120))
    mailing_address = db.Column(db.String(255))
    birthday = db.Column(db.String(20))

    filter_club_member = db.Column(db.Boolean, default=False)
    filter_size = db.Column(db.String(80), nullable=True)
    filter_frequency_days = db.Column(db.Integer, nullable=True)
    filter_monthly_price = db.Column(db.Float, nullable=True)
    filter_last_service = db.Column(db.DateTime, nullable=True)
    filter_next_due = db.Column(db.DateTime, nullable=True)
    customer_since = db.Column(db.DateTime, default=datetime.utcnow)




class FilterClubSignup(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    first_name = db.Column(db.String(120), nullable=False)
    last_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(50), nullable=True)
    email = db.Column(db.String(120), nullable=True)
    address = db.Column(db.String(255), nullable=True)
    filter_size = db.Column(db.String(80), nullable=True)
    frequency_days = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(40), default="New")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class CustomerPhoto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    caption = db.Column(db.String(255))
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class Property(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    property_name = db.Column(db.String(120), nullable=False)
    address = db.Column(db.String(200), nullable=False)
    access_instructions = db.Column(db.Text)
    notes = db.Column(db.Text)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False)
    archived = db.Column(db.Boolean, default=False)

class MonitoringDevice(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id"), nullable=True)

    device_name = db.Column(db.String(100), nullable=False, default="Toucan Monitor")
    device_uid = db.Column(db.String(100), unique=True, nullable=False)
    api_key = db.Column(db.String(100), nullable=True)

    firmware_version = db.Column(db.String(50), nullable=True)
    last_seen = db.Column(db.DateTime, nullable=True)

    notes = db.Column(db.Text, nullable=True)


class SensorReading(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    device_id = db.Column(db.Integer, db.ForeignKey("monitoring_device.id"), nullable=False)

    timestamp = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    supply_temp = db.Column(db.Float, nullable=True)
    return_temp = db.Column(db.Float, nullable=True)
    attic_temp = db.Column(db.Float, nullable=True)
    humidity = db.Column(db.Float, nullable=True)

    temp_split = db.Column(db.Float, nullable=True)

    overflow_alert = db.Column(db.Boolean, default=False)
    system_running = db.Column(db.Boolean, default=False)

    compressor_amps = db.Column(db.Float, nullable=True)
    blower_amps = db.Column(db.Float, nullable=True)
    condenser_fan_amps = db.Column(db.Float, nullable=True)
    total_amps = db.Column(db.Float, nullable=True)

    compressor_running = db.Column(db.Boolean, default=False)
    blower_running = db.Column(db.Boolean, default=False)

    runtime_minutes = db.Column(db.Float, nullable=True)
    voltage = db.Column(db.Float, nullable=True)

    suction_pressure = db.Column(db.Float, nullable=True)
    liquid_pressure = db.Column(db.Float, nullable=True)
    suction_line_temp = db.Column(db.Float, nullable=True)
    liquid_line_temp = db.Column(db.Float, nullable=True)
    superheat = db.Column(db.Float, nullable=True)
    subcooling = db.Column(db.Float, nullable=True)
    refrigerant_type = db.Column(db.String(30), nullable=True)

    vibration_x = db.Column(db.Float, nullable=True)
    vibration_y = db.Column(db.Float, nullable=True)
    vibration_z = db.Column(db.Float, nullable=True)
    vibration_rms = db.Column(db.Float, nullable=True)
    vibration_peak = db.Column(db.Float, nullable=True)

    raw_json = db.Column(db.Text, nullable=True)



class MonitorBaseline(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("monitoring_device.id"), nullable=False)

    avg_delta_t = db.Column(db.Float, nullable=True)
    avg_humidity = db.Column(db.Float, nullable=True)
    avg_compressor_amps = db.Column(db.Float, nullable=True)
    avg_blower_amps = db.Column(db.Float, nullable=True)
    avg_vibration_rms = db.Column(db.Float, nullable=True)
    avg_superheat = db.Column(db.Float, nullable=True)
    avg_subcooling = db.Column(db.Float, nullable=True)

    sample_count = db.Column(db.Integer, default=0)
    established_at = db.Column(db.DateTime, default=datetime.utcnow)
    notes = db.Column(db.Text, nullable=True)


class PropertyPhoto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    caption = db.Column(db.String(255))
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class Equipment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False)
    unit_name = db.Column(db.String(120), nullable=False)
    heat_type = db.Column(db.String(50))
    filter_size = db.Column(db.String(50))
    refrigerant_type = db.Column(db.String(50))
    model_number = db.Column(db.String(120))
    serial_number = db.Column(db.String(120))
    notes = db.Column(db.Text)

    furnace_model = db.Column(db.String(120))
    furnace_serial = db.Column(db.String(120))
    evaporator_model = db.Column(db.String(120))
    evaporator_serial = db.Column(db.String(120))
    condenser_model = db.Column(db.String(120))
    condenser_serial = db.Column(db.String(120))
    air_handler_model = db.Column(db.String(120))
    air_handler_serial = db.Column(db.String(120))

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

class ServiceJob(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'))
    property_id = db.Column(db.Integer, db.ForeignKey('property.id'))

    description = db.Column(db.Text)
    scheduled_date = db.Column(db.String(50))
    status = db.Column(db.String(50), default="Scheduled")
    priority = db.Column(db.String(50), default="Normal")

    technician = db.Column(db.String(100))

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    notes = db.Column(db.Text)
    work_performed = db.Column(db.Text)
    equipment_id = db.Column(db.Integer)
    service_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime)
    created_by_user_id = db.Column(db.Integer)



class PriceItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    part_name = db.Column(db.String(200))
    category = db.Column(db.String(100))
    price = db.Column(db.Float, default=0)
    notes = db.Column(db.Text)

class FilterProduct(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    size = db.Column(db.String(80), nullable=False)
    description = db.Column(db.String(200))
    price = db.Column(db.Float, nullable=False, default=0.0)
    active = db.Column(db.Boolean, default=True)


class FilterOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150))
    phone = db.Column(db.String(50))
    email = db.Column(db.String(150))
    address = db.Column(db.String(255))
    filter_size = db.Column(db.String(80))
    quantity = db.Column(db.String(50))
    frequency = db.Column(db.String(80))
    notes = db.Column(db.Text)


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)



def admin_required(f):
    from functools import wraps
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user.role != "admin":
            flash("Access denied")
            return redirect("/my-jobs")
        return f(*args, **kwargs)
    return wrapper

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not current_user():
            flash("Please log in.")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def _convert_to_degrees(value):
    try:
        d = value[0][0] / value[0][1]
        m = value[1][0] / value[1][1]
        s = value[2][0] / value[2][1]
        return d + (m / 60.0) + (s / 3600.0)
    except Exception:
        try:
            d = float(value[0])
            m = float(value[1])
            s = float(value[2])
            return d + (m / 60.0) + (s / 3600.0)
        except Exception:
            return None


from modules.photo_manager.metadata import extract_gps_coordinates


@app.route("/uploads/<path:filename>")
@login_required
def uploaded_photo(filename):
    from flask import send_from_directory, abort

    if Path(filename).name != filename:
        abort(404)
    user = current_user()

    if not user:
        abort(403)

    if user.role != "admin":

        job_photos = ServiceJobPhoto.query.filter_by(
            filename=filename
        ).all()

        for job_photo in job_photos:
            authorized_service_job(job_photo.job_id)

    response = send_from_directory(
        app.config["UPLOAD_FOLDER"], filename
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def save_uploaded_photo(file_storage, prefix):
    return save_photo(
        file_storage,
        prefix,
        app.config["UPLOAD_FOLDER"],
        extract_gps_coordinates
    )



def google_geocode_address(address):
    import os
    import requests

    api_key = os.environ.get("GOOGLE_MAPS_API_KEY") or "AIzaSyAXWVwu7HbOrOSeol7FzneHmUpah1iMg6g"

    url = "https://maps.googleapis.com/maps/api/geocode/json"
    params = {"address": address, "key": api_key}

    r = requests.get(url, params=params, timeout=15)
    data = r.json()

    if data.get("status") == "OK" and data.get("results"):
        loc = data["results"][0]["geometry"]["location"]
        return loc["lat"], loc["lng"]

    raise RuntimeError(data.get("status", "Google geocode failed"))


@app.route("/")
def public_root_home():
    return render_template("public_home.html")

@app.route("/dashboard")
@login_required
def home():
    customer_count = Customer.query.count()
    property_count = Property.query.count()
    equipment_count = Equipment.query.count()
    recent_customers = Customer.query.order_by(Customer.id.desc()).limit(8).all()
    return render_template(
        "dashboard.html",
        user=current_user(),
        customer_count=customer_count,
        property_count=property_count,
        equipment_count=equipment_count,
        recent_customers=recent_customers
    )



def ensure_property_archived_column():
    with app.app_context():
        try:
            db.session.execute(db.text("ALTER TABLE property ADD COLUMN archived BOOLEAN DEFAULT 0"))
            db.session.commit()
            print("Added property.archived column.")
        except Exception as e:
            db.session.rollback()
            print("property.archived column already exists or could not be added:", e)

ensure_property_archived_column()

@app.route("/favicon.ico")
def favicon():
    return app.send_static_file("favicon.ico")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            session.permanent = True
            session["user_id"] = user.id
            session["user_role"] = user.role
            session["user_email"] = user.email
            record_event(
                "login", "success", account=user.email
            )
            flash("Logged in successfully.")
            return redirect(url_for("home"))
        record_event(
            "login", "failed", details="Invalid credentials"
        )
        flash("Invalid email or password.")
    return render_template("login.html")



@app.route("/admin/recover-login")
def recover_login():
    return "Not found", 404


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.")
    return redirect(url_for("login"))




def ensure_filter_club_columns():
    from sqlalchemy import text as sa_text, inspect
    try:
        inspector = inspect(db.engine)
        cols = [c["name"] for c in inspector.get_columns("customer")]
        needed = {
            "filter_club_member": "BOOLEAN DEFAULT 0",
            "filter_size": "VARCHAR(80)",
            "filter_frequency_days": "INTEGER",
            "filter_monthly_price": "FLOAT",
            "filter_last_service": "DATETIME",
            "filter_next_due": "DATETIME",
            "customer_since": "DATETIME"
        }
        with db.engine.begin() as conn:
            for col, sql_type in needed.items():
                if col not in cols:
                    conn.execute(sa_text(f"ALTER TABLE customer ADD COLUMN {col} {sql_type}"))
    except Exception as e:
        print("Filter Club column check skipped:", e)


def customer_value_summary(customer_id):
    total = 0
    invoice_count = 0

    try:
        invoices = ToucanInvoice.query.filter_by(customer_id=customer_id).all()
        invoice_count = len(invoices)
        for inv in invoices:
            total += float(getattr(inv, "total", 0) or getattr(inv, "amount", 0) or 0)
    except Exception:
        pass

    customer = Customer.query.get(customer_id)
    filter_revenue = 0
    if customer and customer.filter_club_member and customer.filter_monthly_price:
        filter_revenue = float(customer.filter_monthly_price or 0) * 12

    return {
        "lifetime_revenue": total,
        "invoice_count": invoice_count,
        "filter_revenue_estimate": filter_revenue,
        "vip_score": int(min(100, (total / 100) + (invoice_count * 3) + (20 if customer and customer.filter_club_member else 0)))
    }


@app.route("/customers", methods=["GET", "POST"])
@login_required
def customers():
    customer_list = Customer.query.order_by(Customer.last_name.asc(), Customer.first_name.asc()).all()
    photo_counts = {}
    missing_photo_counts = {}

    photo_rows = db.session.query(
        CustomerPhoto.customer_id,
        CustomerPhoto.filename
    ).all()

    photo_rows += db.session.query(
        Property.customer_id,
        PropertyPhoto.filename
    ).join(
        Property, Property.id == PropertyPhoto.property_id
    ).all()

    for customer_id, filename in photo_rows:
        photo_counts[customer_id] = (
            photo_counts.get(customer_id, 0) + 1
        )

        if not filename or not os.path.isfile(
            os.path.join(app.config["UPLOAD_FOLDER"], filename)
        ):
            missing_photo_counts[customer_id] = (
                missing_photo_counts.get(customer_id, 0) + 1
            )
    return render_template(
        "customers.html",
        user=current_user(),
        customers=customer_list,
        customer_list=customer_list,
        photo_counts=photo_counts,
        missing_photo_counts=missing_photo_counts
    )


@app.route("/customers/new", methods=["POST"])
@login_required
def create_customer():
    first_name = request.form.get("first_name", "").strip()
    last_name = request.form.get("last_name", "").strip()
    phone = request.form.get("phone", "").strip()
    email = request.form.get("email", "").strip().lower()
    mailing_address = request.form.get("mailing_address", "").strip()
    birthday = request.form.get("birthday", "").strip()

    if not first_name or not last_name:
        flash("First and last name are required.")
        return redirect(url_for("customers"))

    customer = Customer(
        first_name=first_name,
        last_name=last_name,
        phone=phone,
        email=email,
        mailing_address=mailing_address,
        birthday=birthday
    )
    customer.company_name = request.form.get(
        "company_name", ""
    ).strip()[:150]

    customer.secondary_phone = request.form.get(
        "secondary_phone", ""
    ).strip()[:50]

    customer.notes = request.form.get(
        "notes", ""
    ).strip()[:10000]

    db.session.add(customer)
    db.session.commit()
    flash("Customer created.")
    return redirect(url_for(
        "customer_detail",
        customer_id=customer.id
    ))

    customer = Customer(
        first_name=first_name,
        last_name=last_name,
        phone=phone,
        email=email,
        mailing_address=mailing_address,
        birthday=birthday
    )
    db.session.add(customer)
    db.session.commit()
    flash("Customer created.")
    return redirect(url_for("customers"))

@app.route('/service-jobs')
@login_required
def service_jobs():
    user = current_user()
    query = ServiceJob.query

    if user.role != "admin":
        query = query.filter_by(technician=user.name)

    jobs = query.all()
    customers = {c.id: c for c in Customer.query.all()}
    properties = {p.id: p for p in Property.query.all()}
    return render_template(
        'service_jobs.html',
        jobs=jobs,
        customers=customers,
        properties=properties,
        equipment_by_property={},
        user=current_user()
    )


@app.route("/customers/<int:customer_id>")
@login_required
def customer_detail(customer_id):
    customer = Customer.query.get_or_404(customer_id)

    properties = Property.query.filter_by(
        customer_id=customer.id
    ).filter(
        db.or_(Property.archived == False,
               Property.archived.is_(None))
    ).order_by(Property.id.desc()).all()

    equipment_by_property = {}
    for prop in properties:
        equipment_by_property[prop.id] = Equipment.query.filter_by(property_id=prop.id).order_by(Equipment.id.desc()).all()

    photos = CustomerPhoto.query.filter_by(customer_id=customer.id).order_by(CustomerPhoto.id.desc()).all()

    user = current_user()
    is_admin = user.role == "admin"

    property_ids = db.session.query(Property.id).filter_by(
        customer_id=customer.id
    )

    job_query = ServiceJob.query.filter(
        db.or_(
            ServiceJob.customer_id == customer.id,
            db.and_(
                ServiceJob.customer_id.is_(None),
                ServiceJob.property_id.in_(property_ids)
            )
        )
    )

    if not is_admin:
        job_query = job_query.filter(
            ServiceJob.technician == user.name
        )

    jobs = job_query.order_by(ServiceJob.id.desc()).all()

    invoices = []
    if is_admin:
        invoices = ToucanInvoice.query.filter(
            db.or_(
                ToucanInvoice.customer_id == customer.id,
                db.and_(
                    ToucanInvoice.customer_id.is_(None),
                    ToucanInvoice.property_id.in_(property_ids)
                )
            )
        ).order_by(ToucanInvoice.id.desc()).all()

    return render_template(
        "customer_detail.html",
        vip=vip_customer_summary(customer) if is_admin else {},
        user=current_user(),
        customer=customer,
        properties=properties,
        equipment_by_property=equipment_by_property,
        photos=photos,
        jobs=jobs,
        invoices=invoices,
        is_admin=is_admin
    )

@app.route("/customers/<int:customer_id>/photos/upload", methods=["POST"])
@login_required
def upload_customer_photos(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    files = request.files.getlist("photos")
    caption = request.form.get("caption", "").strip()

    valid_files = [f for f in files if f and f.filename]
    if not valid_files:
        flash("Please choose at least one photo.")
        return redirect(url_for("customer_detail", customer_id=customer.id))

    uploaded = 0
    for photo in valid_files:
        if not allowed_file(photo.filename):
            flash(f"Unsupported photo format: {photo.filename}")
            continue

        try:
            filename, latitude, longitude = save_uploaded_photo(
                photo, f"customer_{customer.id}"
            )
        except (ValueError, OSError, Image.DecompressionBombError,
                Image.DecompressionBombWarning):
            flash(f"Unable to process photograph: {photo.filename}")
            continue
        record = CustomerPhoto(
            customer_id=customer.id,
            filename=filename,
            caption=caption,
            latitude=latitude,
            longitude=longitude
        )
        db.session.add(record)
        uploaded += 1

    db.session.commit()

    if uploaded:
        flash(f"{uploaded} customer photo(s) uploaded.")
    else:
        flash("No allowed photo files were uploaded.")

    return redirect(url_for("customer_detail", customer_id=customer.id))


@app.route("/customer-photos/<int:photo_id>")
@login_required
def customer_photo_view(photo_id):
    photo = CustomerPhoto.query.get_or_404(photo_id)
    customer = Customer.query.get_or_404(photo.customer_id)
    return render_template(
        "photo_view.html",
        user=current_user(),
        photo_url=url_for("uploaded_photo", filename=photo.filename),
        rotation=photo_rotation("customer_photo", photo.id),
        title=f"{customer.first_name} {customer.last_name} photo",
        caption=photo.caption,
        latitude=photo.latitude,
        longitude=photo.longitude,
        back_url=url_for("customer_detail", customer_id=customer.id)
    )


@app.route("/customer-photos/<int:photo_id>/delete", methods=["POST"])
@login_required
def delete_customer_photo(photo_id):
    photo = CustomerPhoto.query.get_or_404(photo_id)
    customer_id = photo.customer_id
    filepath = os.path.join(app.config["UPLOAD_FOLDER"], photo.filename)

    if os.path.exists(filepath):
        try:
            os.remove(filepath)
        except OSError:
            pass

    db.session.delete(photo)
    db.session.commit()
    flash("Customer photo deleted.")
    return redirect(url_for("customer_detail", customer_id=customer_id))


@app.route("/customers/<int:customer_id>/add-property", methods=["GET", "POST"])
@app.route("/customers/<int:customer_id>/properties/new", methods=["GET", "POST"])
@login_required
def create_property(customer_id):
    customer = Customer.query.get_or_404(customer_id)

    if request.method == "POST":
        property_name = request.form.get("property_name", "").strip()
        address = request.form.get("address", "").strip()

        if not property_name or not address:
            flash("Property name and address are required.")
            return redirect(url_for("create_property", customer_id=customer.id))

        prop = Property(
            property_name=property_name,
            address=address,
            customer_id=customer.id
        )
        prop.access_instructions = request.form.get(
            "access_instructions", ""
        ).strip()[:10000]

        prop.notes = request.form.get(
            "notes", ""
        ).strip()[:10000]

        db.session.add(prop)
        db.session.commit()
        flash("Property added.")
        return redirect(url_for("property_detail", property_id=prop.id))

    return render_template("create_property.html", user=current_user(), customer=customer)



@app.route("/properties")
@admin_required
@login_required
def properties():
    props = Property.query.order_by(Property.id.desc()).all()
    return render_template("properties.html", properties=props)


@app.route("/properties/<int:property_id>")
@login_required
def property_detail(property_id):
    prop = Property.query.get_or_404(property_id)
    customer = Customer.query.get(prop.customer_id) if prop.customer_id else None

    equipment = Equipment.query.filter_by(property_id=prop.id).order_by(Equipment.id.desc()).all()
    equipment_list = equipment

    photos = PropertyPhoto.query.filter_by(property_id=prop.id).order_by(PropertyPhoto.id.desc()).all()

    from modules.equipment_manager.lifecycle import split_equipment

    equipment, historical_equipment = split_equipment(
        db, equipment
    )

    return render_template(
        "property_detail.html",
        service_history=service_history_for(
            current_user(), prop.id
        ),
        user=current_user(),
        property=prop,
        prop=prop,
        customer=customer,
        equipment=equipment,
        historical_equipment=historical_equipment,
        equipment_list=equipment_list,
        photos=photos
    )


@app.route("/properties/<int:property_id>/edit", methods=["GET", "POST"])
@login_required
def edit_property(property_id):
    prop = Property.query.get_or_404(property_id)
    customer = Customer.query.get(prop.customer_id) if prop.customer_id else None

    if request.method == "POST":
        previous_address = (prop.address or "").strip()
        prop.property_name = request.form.get("property_name", "").strip()
        prop.address = request.form.get("address", "").strip()

        if not prop.property_name or not prop.address:
            flash("Property name and address are required.")
            return redirect(url_for("edit_property", property_id=prop.id))

        if previous_address != prop.address:
            prop.latitude = None
            prop.longitude = None

        for field in ("access_instructions", "notes"):
            if field in request.form:
                setattr(
                    prop,
                    field,
                    request.form[field].strip()[:10000]
                )

        db.session.commit()
        flash("Property updated.")
        return redirect(url_for("property_detail", property_id=prop.id))

    return render_template("edit_property.html", user=current_user(), property=prop, prop=prop, customer=customer)


@app.route("/properties/<int:property_id>/archive", methods=["POST", "GET"])
@login_required
def archive_property(property_id):
    prop = Property.query.get_or_404(property_id)
    customer_id = prop.customer_id

    prop.archived = True
    db.session.commit()

    flash("Property archived.")
    return redirect(url_for("customer_detail", customer_id=customer_id))

@app.route("/properties/<int:property_id>/photos/upload", methods=["POST"])
@login_required
def upload_property_photos(property_id):
    prop = Property.query.get_or_404(property_id)
    files = request.files.getlist("photos")
    caption = request.form.get("caption", "").strip()

    valid_files = [f for f in files if f and f.filename]
    if not valid_files:
        flash("Please choose at least one photo.")
        return redirect(url_for("property_detail", property_id=prop.id))

    uploaded = 0
    for photo in valid_files:
        if not allowed_file(photo.filename):
            flash(f"Unsupported photo format: {photo.filename}")
            continue

        try:
            filename, latitude, longitude = save_uploaded_photo(
                photo, f"property_{prop.id}"
            )
        except (ValueError, OSError, Image.DecompressionBombError,
                Image.DecompressionBombWarning):
            flash(f"Unable to process photograph: {photo.filename}")
            continue
        record = PropertyPhoto(
            property_id=prop.id,
            filename=filename,
            caption=caption,
            latitude=latitude,
            longitude=longitude
        )
        db.session.add(record)
        uploaded += 1

    db.session.commit()

    if uploaded:
        flash(f"{uploaded} property photo(s) uploaded.")
    else:
        flash("No allowed photo files were uploaded.")

    return redirect(url_for("property_detail", property_id=prop.id))


@app.route("/property-photos/<int:photo_id>")
@login_required
def property_photo_view(photo_id):
    photo = PropertyPhoto.query.get_or_404(photo_id)
    prop = Property.query.get_or_404(photo.property_id)
    customer = Customer.query.get_or_404(prop.customer_id)
    return render_template(
        "photo_view.html",
        user=current_user(),
        photo_url=url_for("uploaded_photo", filename=photo.filename),
        rotation=photo_rotation("property_photo", photo.id),
        title=f"{prop.property_name} photo",
        caption=photo.caption,
        latitude=photo.latitude,
        longitude=photo.longitude,
        back_url=url_for("property_detail", property_id=prop.id),
        subtitle=f"{customer.first_name} {customer.last_name} • {prop.address}"
    )


@app.route("/property-photos/<int:photo_id>/delete", methods=["POST"])
@login_required
def delete_property_photo(photo_id):
    photo = PropertyPhoto.query.get_or_404(photo_id)
    property_id = photo.property_id
    filepath = os.path.join(app.config["UPLOAD_FOLDER"], photo.filename)

    if os.path.exists(filepath):
        try:
            os.remove(filepath)
        except OSError:
            pass

    db.session.delete(photo)
    db.session.commit()
    flash("Property photo deleted.")
    return redirect(url_for("property_detail", property_id=property_id))


@app.route("/properties/<int:property_id>/equipment/new", methods=["GET", "POST"])
@login_required
def create_equipment(property_id):
    prop = Property.query.get_or_404(property_id)
    customer = Customer.query.get_or_404(prop.customer_id)

    if request.method == "POST":
        unit_name = request.form.get("unit_name", "").strip()
        heat_type = request.form.get("heat_type", "").strip()
        filter_size = request.form.get("filter_size", "").strip()
        model_number = request.form.get("model_number", "").strip()
        serial_number = request.form.get("serial_number", "").strip()
        notes = request.form.get("notes", "").strip()

        if not unit_name:
            flash("Unit name is required.")
            return redirect(url_for("create_equipment", property_id=prop.id))

        item = Equipment(
            property_id=prop.id,
            unit_name=unit_name,
            heat_type=heat_type,
            filter_size=filter_size,
            model_number=model_number,
            serial_number=serial_number,
            notes=notes
        )
        db.session.add(item)
        db.session.commit()
        flash("Equipment added.")
        return redirect(url_for("property_detail", property_id=prop.id))

    return render_template(
        "create_equipment.html",
        user=current_user(),
        property=prop,
        customer=customer
    )


@app.route("/equipment")
@admin_required
@login_required
def equipment():
    from modules.equipment_manager.lifecycle import (
        filter_equipment,
        get_lifecycle_statuses,
        equipment_status
    )

    selected_status = request.args.get("status", "active")

    if selected_status not in {
        "active", "all", "history",
        "inactive", "retired", "archived"
    }:
        selected_status = "active"

    equipment_list = Equipment.query.order_by(
        Equipment.id.desc()
    ).all()

    equipment_list = filter_equipment(
        db, equipment_list, selected_status
    )

    statuses = get_lifecycle_statuses(db)

    rows = []

    for item in equipment_list:
        prop = db.session.get(Property, item.property_id)

        customer = (
            db.session.get(Customer, prop.customer_id)
            if prop else None
        )

        rows.append({
            "equipment": item,
            "property": prop,
            "customer": customer,
            "status": equipment_status(item, statuses)
        })

    return render_template(
        "equipment.html",
        user=current_user(),
        rows=rows,
        selected_status=selected_status
    )


def ensure_customer_filter_columns():
    columns = [
        ("filter_club_member", "BOOLEAN DEFAULT 0"),
        ("filter_size", "VARCHAR(100)"),
        ("filter_frequency_days", "INTEGER DEFAULT 30"),
        ("filter_monthly_price", "FLOAT DEFAULT 0"),
        ("filter_last_service", "DATE"),
        ("filter_next_due", "DATE"),
        ("customer_since", "DATE"),
    ]

    for name, coltype in columns:
        try:
            db.session.execute(text(f"ALTER TABLE customer ADD COLUMN {name} {coltype}"))
            db.session.commit()
            print(f"Added customer column: {name}")
        except Exception:
            db.session.rollback()

def repair_live_database():
    repairs = {
        "property": [
            ("archived", "BOOLEAN DEFAULT 0"),
        ],
        "equipment": [
            ("refrigerant_type", "VARCHAR(50)"),
        ],
        "customer": [
            ("filter_club_member", "BOOLEAN DEFAULT 0"),
            ("filter_size", "VARCHAR(100)"),
            ("filter_frequency_days", "INTEGER DEFAULT 30"),
            ("filter_monthly_price", "FLOAT DEFAULT 0"),
            ("filter_last_service", "DATE"),
            ("filter_next_due", "DATE"),
            ("customer_since", "DATE"),
        ]
    }

    for table, columns in repairs.items():
        for name, coltype in columns:
            try:
                db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {coltype}"))
                db.session.commit()
                print(f"REPAIRED DATABASE: added {table}.{name}")
            except Exception:
                db.session.rollback()


with app.app_context():
        os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
        db.create_all()

        ensure_customer_filter_columns()
        repair_live_database()

        admin = User.query.filter_by(email="admin@toucanhvac.local").first()
        if not admin:
            admin = User(
                name="Stephen Oldham",
                email="admin@toucanhvac.local",
                role="admin"
            )
            admin.set_password("CHANGE_THIS_PASSWORD")
            db.session.add(admin)
            db.session.commit()




@app.route("/filter-order", methods=["GET", "POST"])
def filter_order():
    db.create_all()

    if request.method == "POST":
        order = FilterOrder(
            name=request.form.get("name"),
            phone=request.form.get("phone"),
            email=request.form.get("email"),
            address=request.form.get("address"),
            filter_size=request.form.get("filter_size"),
            quantity=request.form.get("quantity"),
            frequency=request.form.get("frequency"),
            notes=request.form.get("notes"),
        )
        db.session.add(order)
        db.session.commit()
        flash("Filter order submitted.")
        return redirect(url_for("filter_order"))

    products = FilterProduct.query.filter_by(active=True).order_by(FilterProduct.size.asc()).all()
    return render_template("filter_order.html", products=products)


@app.route("/filter-orders")
@login_required
def filter_orders():
    db.create_all()
    orders = FilterOrder.query.order_by(FilterOrder.id.desc()).all()
    return render_template("filter_orders.html", orders=orders)



@app.route("/filter-products", methods=["GET", "POST"])
@login_required
def filter_products():
    db.create_all()

    if request.method == "POST":
        product = FilterProduct(
            size=request.form.get("size"),
            description=request.form.get("description"),
            price=float(request.form.get("price") or 0),
            active=True
        )
        db.session.add(product)
        db.session.commit()
        flash("Filter product added.")
        return redirect(url_for("filter_products"))

    products = FilterProduct.query.order_by(FilterProduct.size.asc()).all()
    return render_template("filter_products.html", products=products)


@app.route("/filter-products/<int:product_id>/edit", methods=["POST"])
@login_required
def edit_filter_product(product_id):
    product = FilterProduct.query.get_or_404(product_id)
    product.size = request.form.get("size")
    product.description = request.form.get("description")
    product.price = float(request.form.get("price") or 0)
    product.active = True if request.form.get("active") == "on" else False
    db.session.commit()
    flash("Filter product updated.")
    return redirect(url_for("filter_products"))




# ===== CUSTOMER EDIT =====
@app.route("/customers/<int:customer_id>/edit", methods=["GET", "POST"])
@login_required
def edit_customer(customer_id):
    customer = Customer.query.get_or_404(customer_id)

    if request.method == "POST":
        customer.first_name = request.form.get("first_name", "").strip()
        customer.last_name = request.form.get("last_name", "").strip()
        customer.phone = request.form.get("phone", "").strip()
        customer.email = request.form.get("email", "").strip()
        customer.mailing_address = request.form.get("mailing_address", "").strip()
        customer.birthday = request.form.get("birthday", "").strip()

        for field, limit in (
            ("company_name", 150),
            ("secondary_phone", 50),
            ("notes", 10000)
        ):
            if field in request.form:
                setattr(
                    customer,
                    field,
                    request.form[field].strip()[:limit]
                )

        db.session.commit()
        flash("Customer updated.")
        return redirect(url_for("customer_detail", customer_id=customer.id))

    return render_template("edit_customer.html", customer=customer)


# ===== CUSTOMER DELETE =====
@app.route("/customers/<int:customer_id>/delete")
@login_required
def delete_customer(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    db.session.delete(customer)
    db.session.commit()
    flash("Customer deleted.")
    return redirect(url_for("customers"))


# ===== PROPERTY DELETE =====
@app.route("/properties/<int:property_id>/delete")
@login_required
def delete_property(property_id):
    prop = Property.query.get_or_404(property_id)
    db.session.delete(prop)
    db.session.commit()
    flash("Property deleted.")
    return redirect(url_for("properties"))



# ===== EQUIPMENT LIFECYCLE =====

from modules.equipment_manager.lifecycle import (
    lifecycle_available,
    get_lifecycle,
    archive_equipment,
    restore_equipment
)

from modules.equipment_manager.replacement import (
    replace_system,
    EQUIPMENT_FIELDS
)

from modules.photo_manager.editing import (
    csrf_token as equipment_csrf_token,
    valid_csrf as valid_equipment_csrf
)


@app.route("/equipment/<int:equipment_id>/delete")
@login_required
@admin_required
def delete_equipment(equipment_id):
    flash("Permanent equipment deletion is disabled. Use Archive Equipment.")
    return redirect(url_for(
        "equipment_detail", equipment_id=equipment_id
    ))


@app.route("/equipment/<int:equipment_id>/archive", methods=["POST"])
@login_required
@admin_required
def archive_equipment_record(equipment_id):
    from flask import abort

    Equipment.query.get_or_404(equipment_id)

    if not valid_equipment_csrf(request.form.get("csrf_token")):
        abort(403)

    if not lifecycle_available(db):
        abort(503)

    try:
        archive_equipment(db, equipment_id, current_user().id)
        flash("Equipment archived. Historical information preserved.")
    except (ValueError, LookupError) as error:
        flash(str(error))

    return redirect(url_for(
        "equipment_detail", equipment_id=equipment_id
    ))


@app.route("/equipment/<int:equipment_id>/restore", methods=["POST"])
@login_required
@admin_required
def restore_equipment_record(equipment_id):
    from flask import abort

    Equipment.query.get_or_404(equipment_id)

    if not valid_equipment_csrf(request.form.get("csrf_token")):
        abort(403)

    if not lifecycle_available(db):
        abort(503)

    try:
        restore_equipment(db, equipment_id, current_user().id)
        flash("Equipment restored to active status.")
    except (ValueError, LookupError) as error:
        flash(str(error))

    return redirect(url_for(
        "equipment_detail", equipment_id=equipment_id
    ))


@app.route(
    "/equipment/<int:equipment_id>/replace",
    methods=["GET", "POST"]
)
@login_required
@admin_required
def replace_equipment(equipment_id):
    from flask import abort
    from datetime import date
    from sqlalchemy.exc import SQLAlchemyError

    eq = Equipment.query.get_or_404(equipment_id)

    if not lifecycle_available(db):
        abort(503)

    lifecycle = get_lifecycle(db, equipment_id)

    if lifecycle["status"] != "active":
        flash("Only active equipment can be replaced.")
        return redirect(url_for(
            "equipment_detail", equipment_id=equipment_id
        ))

    if request.method == "POST":

        if not valid_equipment_csrf(request.form.get("csrf_token")):
            abort(403)

        if request.form.get("confirmed") != "yes":
            flash("Please confirm the equipment replacement.")
        else:
            try:
                values = {
                    field: request.form.get(field, "").strip()
                    for field in EQUIPMENT_FIELDS
                }

                for field, value in values.items():
                    if field != "notes" and len(value) > 120:
                        raise ValueError("Equipment field too long.")

                    if field in (
                        "heat_type", "filter_size", "refrigerant_type"
                    ) and len(value) > 50:
                        raise ValueError("Equipment field too long.")

                installed = date.fromisoformat(
                    request.form.get("installed_on", "")
                )

                retired = date.fromisoformat(
                    request.form.get("retired_on", "")
                )

                reason = request.form.get(
                    "retirement_reason", ""
                ).strip()

                if not reason:
                    raise ValueError("Replacement reason is required.")

                new_id = replace_system(
                    db,
                    equipment_id,
                    values,
                    current_user().id,
                    installed_on=installed,
                    retired_on=retired,
                    reason=reason
                )

                flash(
                    "Replacement created. "
                    "Original equipment history preserved."
                )

                return redirect(url_for(
                    "equipment_detail", equipment_id=new_id
                ))

            except (ValueError, LookupError) as error:
                flash(str(error))

            except SQLAlchemyError:
                db.session.rollback()
                app.logger.exception("Equipment replacement failed")
                flash("Replacement unsuccessful. No changes saved.")

    return render_template(
        "equipment_replace.html",
        unit=eq,
        fields=EQUIPMENT_FIELDS,
        csrf=equipment_csrf_token(),
        user=current_user(),
        today=date.today().isoformat()
    )


# ===== CLEAN EQUIPMENT UI ROUTES =====
@app.route("/ui/properties/<int:property_id>/equipment/add", methods=["GET", "POST"])
@login_required
def ui_add_equipment(property_id):
    property = Property.query.get_or_404(property_id)

    if request.method == "POST":
        scan_requested = request.form.get("next_action") == "scan"

        if scan_requested:
            from flask import abort

            if current_user().role != "admin":
                abort(403)

            if not valid_equipment_csrf(
                request.form.get("scan_csrf_token")
            ):
                abort(403)

            if property.archived:
                abort(404)

            from modules.equipment_manager.scan_history import (
                scan_history_available
            )

            if not photo_links_available(db):
                abort(503)

            if not scan_history_available(db):
                abort(503)

        eq = Equipment(
            property_id=property.id,
            unit_name=request.form.get("unit_name") or "HVAC Unit",
            heat_type=request.form.get("heat_type"),
            filter_size=request.form.get("filter_size"),
            refrigerant_type=request.form.get("refrigerant_type"),
            model_number=request.form.get("condenser_model") or request.form.get("furnace_model") or request.form.get("air_handler_model"),
            serial_number=request.form.get("condenser_serial") or request.form.get("furnace_serial") or request.form.get("air_handler_serial"),
            furnace_model=request.form.get("furnace_model"),
            furnace_serial=request.form.get("furnace_serial"),
            evaporator_model=request.form.get("evaporator_model"),
            evaporator_serial=request.form.get("evaporator_serial"),
            condenser_model=request.form.get("condenser_model"),
            condenser_serial=request.form.get("condenser_serial"),
            air_handler_model=request.form.get("air_handler_model"),
            air_handler_serial=request.form.get("air_handler_serial"),
            notes=request.form.get("notes")
        )

        db.session.add(eq)
        db.session.commit()
        flash("Equipment added.")

        if scan_requested:
            return redirect(url_for(
                "quick_nameplate_upload",
                equipment_id=eq.id
            ))
        return redirect(url_for("property_detail", property_id=property.id))

    return render_template(
        "ui_equipment_form.html",
        property=property,
        equipment=None,
        title="Add Equipment",
        user=current_user(),
        scan_csrf=equipment_csrf_token()
    )


@app.route("/ui/equipment/<int:equipment_id>/edit", methods=["GET", "POST"])
@login_required
def ui_edit_equipment(equipment_id):
    equipment = Equipment.query.get_or_404(equipment_id)
    property = Property.query.get_or_404(equipment.property_id)

    if request.method == "POST":
        equipment.unit_name = request.form.get("unit_name") or "HVAC Unit"
        equipment.heat_type = request.form.get("heat_type")
        equipment.filter_size = request.form.get("filter_size")
        equipment.refrigerant_type = request.form.get("refrigerant_type")
        equipment.furnace_model = request.form.get("furnace_model")
        equipment.furnace_serial = request.form.get("furnace_serial")
        equipment.evaporator_model = request.form.get("evaporator_model")
        equipment.evaporator_serial = request.form.get("evaporator_serial")
        equipment.condenser_model = request.form.get("condenser_model")
        equipment.condenser_serial = request.form.get("condenser_serial")
        equipment.air_handler_model = request.form.get("air_handler_model")
        equipment.air_handler_serial = request.form.get("air_handler_serial")
        equipment.model_number = request.form.get("condenser_model") or request.form.get("furnace_model") or request.form.get("air_handler_model")
        equipment.serial_number = request.form.get("condenser_serial") or request.form.get("furnace_serial") or request.form.get("air_handler_serial")
        equipment.notes = request.form.get("notes")

        db.session.commit()
        flash("Equipment updated.")
        return redirect(url_for("property_detail", property_id=equipment.property_id))

    return render_template("ui_equipment_form.html", property=property, equipment=equipment, title="Edit Equipment")



@app.route("/ui/equipment/<int:equipment_id>/archive")
@login_required
@admin_required
def ui_archive_equipment(equipment_id):
    return redirect(url_for(
        "equipment_detail", equipment_id=equipment_id
    ))


def resolve_service_equipment(values, property_id):
    from flask import abort

    raw = values.get("equipment_id", "")

    if not raw or not str(raw).strip():
        return None

    try:
        equipment_id = int(raw)
    except (TypeError, ValueError):
        abort(400, description="Invalid equipment selection.")

    if equipment_id <= 0:
        abort(400, description="Invalid equipment selection.")

    equipment = db.session.get(Equipment, equipment_id)

    if equipment is None:
        abort(404, description="Equipment not found.")

    if not property_id or equipment.property_id != int(property_id):
        abort(400, description="Equipment belongs to another property.")

    return equipment


def service_history_for(user, property_id, equipment_id=None):
    from sqlalchemy import func

    if not user or (user.role != "admin" and not user.name):
        return []

    query = ServiceJob.query.filter_by(
        property_id=property_id
    )

    if equipment_id is not None:
        query = query.filter_by(
            equipment_id=equipment_id
        )

    if user.role != "admin":
        query = query.filter_by(
            technician=user.name
        )

    jobs = query.order_by(
        func.coalesce(
            ServiceJob.service_at,
            ServiceJob.created_at
        ).desc(),
        ServiceJob.id.desc()
    ).all()

    return [
        {
            "job": job,
            "service_time": service_local_datetime(job.service_at),
            "created_time": service_local_datetime(job.created_at)
        }
        for job in jobs
    ]


def service_local_datetime(value):
    from datetime import timezone
    from zoneinfo import ZoneInfo

    if value is None:
        return ""

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(
        ZoneInfo("America/Chicago")
    ).strftime("%Y-%m-%dT%H:%M")


def parse_service_datetime(value):
    from flask import abort
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    if not value or not value.strip():
        return None

    try:
        local_time = datetime.strptime(
            value.strip(), "%Y-%m-%dT%H:%M"
        )
    except ValueError:
        abort(400, description="Invalid service date or time.")

    zone = ZoneInfo("America/Chicago")
    aware = local_time.replace(tzinfo=zone)

    utc_time = aware.astimezone(timezone.utc)

    if utc_time.astimezone(zone).replace(tzinfo=None) != local_time:
        abort(400, description="Invalid local service time.")

    if (
        local_time.replace(tzinfo=zone, fold=0).utcoffset()
        != local_time.replace(tzinfo=zone, fold=1).utcoffset()
    ):
        abort(400, description="Ambiguous daylight saving time.")

    return utc_time.replace(tzinfo=None)


@app.route("/service-jobs/new", methods=["GET", "POST"])
@login_required
def new_service_job():
    db.create_all()

    customer, property = resolve_customer_property(
        request.form if request.method == "POST"
        else request.args
    )

    quick_mode = (
        request.form.get("quick_mode") == "1"
        if request.method == "POST"
        else request.args.get("quick") == "1"
    )

    if request.method == "POST":
        require_service_csrf()
        from flask import abort

        next_action = request.form.get("next_action", "")

        if (
            next_action == "invoice"
            and current_user().role != "admin"
        ):
            abort(403)

        if quick_mode and customer is None:
            abort(400, description="Please select a customer.")

        if quick_mode and not request.form.get(
            "work_performed", ""
        ).strip():
            abort(400, description="Please describe the work performed.")

        job = ServiceJob(
            customer_id=customer.id if customer else None,
            property_id=property.id if property else None,
            description=request.form.get("description"),
            scheduled_date=request.form.get("scheduled_date"),
            status=request.form.get("status") or "Scheduled",
            priority=request.form.get("priority") or "Normal",
            technician=(
                request.form.get("technician")
                if current_user().role == "admin"
                else current_user().name
            )
        )
        job.notes = request.form.get(
            "notes", ""
        ).strip()[:10000]

        equipment = resolve_service_equipment(
            request.form, job.property_id
        )

        job.equipment_id = equipment.id if equipment else None

        job.service_at = parse_service_datetime(
            request.form.get("service_at")
        )

        job.work_performed = request.form.get(
            "work_performed", ""
        ).strip()[:10000]

        if quick_mode:
            job.status = "Completed"
            job.description = "Service Record"

        job.created_by_user_id = current_user().id
        job.updated_at = datetime.utcnow()

        if job.status == "Completed":
            job.completed_at = datetime.utcnow()

        db.session.add(job)
        db.session.commit()
        flash("Service job added.")
        if next_action == "invoice":
            return redirect(url_for(
                "invoice_from_job",
                job_id=job.id
            ))

        if quick_mode:
            return redirect(url_for(
                "service_job_detail",
                job_id=job.id
            ))

        return redirect(url_for("service_jobs"))

    customers = Customer.query.order_by(Customer.last_name.asc(), Customer.first_name.asc()).all()
    properties = Property.query.order_by(Property.property_name.asc()).all()
    technicians = User.query.order_by(User.name.asc()).all()

    return render_template(
        "service_job_form.html",
        quick_mode=quick_mode,
        user=current_user(),
        customers=customers,
        properties=properties,
        technicians=technicians,
        equipment_options=Equipment.query.order_by(
            Equipment.unit_name.asc()
        ).all(),
        selected_equipment_id=(
            resolve_service_equipment(
                request.args, property.id
            ).id
            if property and request.args.get("equipment_id")
            else None
        ),
        service_at_local=(
            service_local_datetime(datetime.utcnow())
            if quick_mode else ""
        ),
        customer=customer,
        property=property
    )




@app.route("/calendar")
@login_required
def calendar_view():
    import calendar as pycal
    from datetime import datetime, date

    user = current_user()
    today = date.today()

    month = request.args.get("month", default=today.month, type=int)
    year = request.args.get("year", default=today.year, type=int)

    if month < 1:
        month = 12
        year -= 1
    if month > 12:
        month = 1
        year += 1

    prev_month = month - 1
    prev_year = year
    if prev_month < 1:
        prev_month = 12
        prev_year -= 1

    next_month = month + 1
    next_year = year
    if next_month > 12:
        next_month = 1
        next_year += 1

    cal = pycal.Calendar(firstweekday=6)
    weeks = cal.monthdayscalendar(year, month)
    events = {day: [] for week in weeks for day in week if day}

    def parse_date(value):
        if not value:
            return None
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        value = str(value).strip()
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(value[:19], fmt).date()
            except Exception:
                pass
        return None

    try:
        job_query = ServiceJob.query

        if user.role != "admin":
            job_query = job_query.filter_by(
                technician=user.name
            )

        jobs = job_query.all()
        for job in jobs:
            job_date = None
            for field in ["scheduled_date", "date", "service_date", "created_at"]:
                job_date = parse_date(getattr(job, field, None))
                if job_date:
                    break

            if job_date and job_date.year == year and job_date.month == month:
                title = (
                    getattr(job, "title", None)
                    or getattr(job, "job_name", None)
                    or getattr(job, "service_type", None)
                    or getattr(job, "problem", None)
                    or "Service Job"
                )
                events.setdefault(job_date.day, []).append({
                    "type": "job",
                    "label": "🔧 " + str(title),
                    "link": "/service-jobs/" + str(job.id)
                })
    except Exception as e:
        print("Calendar jobs error:", e)

    try:
        for c in Customer.query.all():
            bday = parse_date(getattr(c, "birthday", None))
            if bday and bday.month == month:
                name = (str(getattr(c, "first_name", "") or "") + " " + str(getattr(c, "last_name", "") or "")).strip()
                events.setdefault(bday.day, []).append({
                    "type": "birthday",
                    "label": "🎂 " + name,
                    "link": "/customers/" + str(c.id)
                })
    except Exception as e:
        print("Calendar birthday error:", e)

    # Quick notes / personal reminders / business tasks
    try:
        init_calendar_notes_table()
        conn = sqlite3.connect("instance/hvac.db")
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        notes = cur.execute("""
            SELECT * FROM calendar_notes
            WHERE substr(note_date, 1, 4) = ?
            AND substr(note_date, 6, 2) = ?
            AND COALESCE(completed, 0) = 0
            ORDER BY note_date, id
        """, (str(year), str(month).zfill(2))).fetchall()
        conn.close()

        for n in notes:
            note_day = int(str(n["note_date"])[8:10])
            ntype = n["note_type"] or "quick"
            icon = "📝"
            if ntype == "personal":
                icon = "👤"
            elif ntype == "business":
                icon = "💼"
            elif ntype == "crap":
                icon = "💩"

            events.setdefault(note_day, []).append({
                "type": ntype,
                "label": icon + " " + n["title"],
                "link": "#"
            })
    except Exception as e:
        print("Calendar notes error:", e)

    month_name = pycal.month_name[month]

    return render_template(
        "calendar.html",
        user=user,
        current_user=user,
        weeks=weeks,
        events=events,
        month=month,
        year=year,
        month_name=month_name,
        today=today,
        prev_month=prev_month,
        prev_year=prev_year,
        next_month=next_month,
        next_year=next_year
    )


@app.context_processor
def service_security_context():
    return {
        "service_csrf_token": equipment_csrf_token
    }


def require_service_csrf():
    from flask import abort

    if not valid_equipment_csrf(
        request.form.get("csrf_token")
    ):
        abort(403, description="Invalid service security token.")


def authorized_service_job(job_id):
    from flask import abort

    user = current_user()

    if not user:
        abort(403)

    job = ServiceJob.query.get_or_404(job_id)

    if user.role == "admin":
        return job

    if not user.name or job.technician != user.name:
        abort(403)

    return job


@app.route("/service-jobs/<int:job_id>")
@login_required
def service_job_detail(job_id):
    job = authorized_service_job(job_id)
    customer = Customer.query.get(job.customer_id) if job.customer_id else None
    property = Property.query.get(job.property_id) if job.property_id else None
    photos = ServiceJobPhoto.query.filter_by(job_id=job.id).order_by(ServiceJobPhoto.id.desc()).all()
    equipment = (
        db.session.get(Equipment, job.equipment_id)
        if job.equipment_id else None
    )

    return render_template(
        "service_job_detail.html",
        job=job,
        customer=customer,
        property=property,
        photos=photos,
        equipment=equipment,
        service_at_local=service_local_datetime(job.service_at),
        completed_at_local=service_local_datetime(job.completed_at),
        user=current_user()
    )




@app.route("/service-jobs/<int:job_id>/edit", methods=["GET", "POST"])
@login_required
def edit_service_job(job_id):
    job = authorized_service_job(job_id)

    if request.method == "POST":
        require_service_csrf()
        old_property_id = job.property_id

        posted_customer = request.form.get(
            "customer_id", str(job.customer_id or "")
        )
        posted_property = request.form.get(
            "property_id", str(job.property_id or "")
        )

        if (
            posted_customer != str(job.customer_id or "")
            or posted_property != str(job.property_id or "")
        ):
            customer, property = resolve_customer_property({
                "customer_id": posted_customer,
                "property_id": posted_property
            })

            job.customer_id = customer.id if customer else None
            job.property_id = property.id if property else None

        if "equipment_id" in request.form:
            equipment = resolve_service_equipment(
                request.form, job.property_id
            )
            job.equipment_id = equipment.id if equipment else None

        elif old_property_id != job.property_id:
            job.equipment_id = None

        if "service_at" in request.form:
            job.service_at = parse_service_datetime(
                request.form.get("service_at")
            )
        if current_user().role == "admin":
            if "technician" in request.form:
                job.technician = request.form.get("technician")
        job.description = request.form.get("description")
        job.scheduled_date = request.form.get("scheduled_date")
        previous_status = job.status
        job.status = request.form.get("status")

        if (
            job.status == "Completed"
            and previous_status != "Completed"
            and job.completed_at is None
        ):
            job.completed_at = datetime.utcnow()

        job.updated_at = datetime.utcnow()
        job.priority = request.form.get("priority") or "Normal"
        for field in ("notes", "work_performed"):
            if field in request.form:
                setattr(
                    job,
                    field,
                    request.form[field].strip()[:10000]
                )

        db.session.commit()
        flash("Job updated.")
        return redirect(url_for("service_job_detail", job_id=job.id))

    customers = Customer.query.order_by(Customer.last_name.asc(), Customer.first_name.asc()).all()
    properties = Property.query.order_by(Property.property_name.asc()).all()
    technicians = User.query.order_by(User.name.asc()).all()

    return render_template(
        "edit_service_job.html",
        job=job,
        customers=customers,
        properties=properties,
        technicians=technicians,
        equipment_options=Equipment.query.order_by(
            Equipment.unit_name.asc()
        ).all(),
        selected_equipment_id=job.equipment_id,
        service_at_local=service_local_datetime(job.service_at),
        user=current_user()
    )

@app.route("/service-jobs/<int:job_id>/update", methods=["POST"])
@login_required
def update_service_job(job_id):
    job = authorized_service_job(job_id)
    require_service_csrf()
    previous_status = job.status
    job.status = request.form.get("status") or job.status

    if (
        job.status == "Completed"
        and previous_status != "Completed"
        and job.completed_at is None
    ):
        job.completed_at = datetime.utcnow()

    if "service_at" in request.form:
        job.service_at = parse_service_datetime(
            request.form.get("service_at")
        )

    job.updated_at = datetime.utcnow()
    if current_user().role == "admin":
        if "technician" in request.form:
            job.technician = request.form.get("technician")
    if "work_performed" in request.form:
        job.work_performed = request.form[
            "work_performed"
        ].strip()[:10000]
    db.session.commit()
    flash("Job updated.")
    return redirect(url_for("service_job_detail", job_id=job.id))

@app.route("/tech-mobile")
@login_required
def tech_mobile():
    user = current_user()

    if user.role == "admin":
        jobs = ServiceJob.query.order_by(ServiceJob.scheduled_date.asc()).all()
    else:
        jobs = ServiceJob.query.filter_by(
            technician=user.name
        ).order_by(ServiceJob.scheduled_date.asc()).all()

    customers = {c.id: c for c in Customer.query.all()}
    properties = {p.id: p for p in Property.query.all()}

    return render_template(
        "tech_mobile.html",
        jobs=jobs,
        customers=customers,
        properties=properties,
        user=user,
        current_user=current_user
    )

@app.route("/my-jobs")
@login_required
def my_jobs():
    user = current_user()
    jobs = ServiceJob.query.filter_by(technician=user.name).all()

    customers = {c.id: c for c in Customer.query.all()}
    properties = {p.id: p for p in Property.query.all()}

    equipment_by_property = {}
    for e in Equipment.query.all():
        equipment_by_property.setdefault(e.property_id, []).append(e)

    return render_template(
        "my_jobs.html",
        jobs=jobs,
        customers=customers,
        properties=properties,
        equipment_by_property=equipment_by_property,
        user=user,
        current_user=user
    )






@app.route("/equipment/<int:equipment_id>")
@login_required
def equipment_detail(equipment_id):
    unit = Equipment.query.get_or_404(equipment_id)
    prop = Property.query.get(unit.property_id) if unit.property_id else None
    customer = Customer.query.get(prop.customer_id) if prop and prop.customer_id else None
    lifecycle_ready = lifecycle_available(db)

    lifecycle = (
        get_lifecycle(db, equipment_id)
        if lifecycle_ready else None
    )

    photo_gallery_ready = photo_links_available(db)

    equipment_photos = (
        linked_photos(
            db,
            equipment_id,
            app.config["UPLOAD_FOLDER"]
        )
        if photo_gallery_ready else []
    )

    return render_template(
        "equipment_detail.html",
        service_history=service_history_for(
            current_user(),
            unit.property_id,
            unit.id
        ),
        unit=unit,
        equipment=unit,
        equipment_photos=equipment_photos,
        photo_gallery_ready=photo_gallery_ready,

        lifecycle=lifecycle,
        lifecycle_ready=lifecycle_ready,
        lifecycle_csrf=equipment_csrf_token(),

        property=prop,
        prop=prop,
        customer=customer,
        user=current_user(),
        current_user=current_user()
    )





@app.route(
    "/equipment/<int:equipment_id>/quick-scan",
    methods=["GET", "POST"]
)
@login_required
@admin_required
def quick_nameplate_upload(equipment_id):
    from flask import abort
    from modules.equipment_manager.scan_history import (
        scan_history_available
    )

    unit = Equipment.query.get_or_404(equipment_id)
    prop = Property.query.get_or_404(unit.property_id)

    if prop.archived:
        abort(404)

    if not photo_links_available(db):
        abort(503)

    if not scan_history_available(db):
        abort(503)

    components = (
        "condenser",
        "evaporator",
        "furnace",
        "air_handler",
        "heat_pump"
    )

    if request.method == "POST":

        if not valid_equipment_csrf(
            request.form.get("csrf_token")
        ):
            abort(403)

        component = request.form.get("component", "")

        if component not in components:
            abort(400)

        photos = [
            request.files.get("camera_photo"),
            request.files.get("library_photo")
        ]

        photos = [
            photo for photo in photos
            if photo and photo.filename
        ]

        if len(photos) != 1:
            flash("Please select exactly one photograph.")
            return redirect(url_for(
                "quick_nameplate_upload",
                equipment_id=unit.id
            ))

        photo = photos[0]

        if not allowed_file(photo.filename):
            flash("Unsupported photograph format.")
            return redirect(url_for(
                "quick_nameplate_upload",
                equipment_id=unit.id
            ))

        try:
            filename, latitude, longitude = save_uploaded_photo(
                photo, f"property_{prop.id}"
            )
        except (
            ValueError, OSError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning
        ):
            flash("Unable to process photograph.")
            return redirect(url_for(
                "quick_nameplate_upload",
                equipment_id=unit.id
            ))

        record = PropertyPhoto(
            property_id=prop.id,
            filename=filename,
            caption=(
                "Nameplate - " + unit.unit_name
                + " - " + component.replace("_", " ").title()
            )[:255],
            latitude=latitude,
            longitude=longitude
        )

        from sqlalchemy.exc import SQLAlchemyError

        try:
            db.session.add(record)
            db.session.commit()
            photo_id = record.id
        except SQLAlchemyError:
            db.session.rollback()
            app.logger.exception("Nameplate photo record failed")
            flash(
                "Photo file was retained, but its database "
                "record could not be saved."
            )
            return redirect(url_for(
                "quick_nameplate_upload",
                equipment_id=unit.id
            ))

        try:
            link_photo(
                db,
                unit.id,
                "property_photo",
                photo_id,
                component,
                "nameplate",
                current_user().id
            )
        except (ValueError, LookupError, SQLAlchemyError):
            db.session.rollback()
            flash(
                "Photograph saved to property. "
                "Equipment assignment needs attention."
            )
            return redirect(url_for(
                "manage_equipment_photos",
                equipment_id=unit.id
            ))

        flash("Nameplate photograph saved. Ready for AI analysis.")

        return redirect(url_for(
            "nameplate_scanner.scan_photo",
            equipment_id=unit.id,
            category="property_photo",
            photo_id=photo_id
        ))

    return render_template(
        "quick_nameplate_upload.html",
        unit=unit,
        property=prop,
        components=components,
        csrf=equipment_csrf_token(),
        user=current_user()
    )


# ===== EQUIPMENT PHOTOGRAPH ASSOCIATIONS =====

from modules.equipment_manager.photos import (
    photo_links_available,
    eligible_photos,
    linked_photos,
    link_photo,
    unlink_photo,
    COMPONENTS,
    PHOTO_TYPES
)


@app.route(
    "/equipment/<int:equipment_id>/photos",
    methods=["GET", "POST"]
)
@login_required
@admin_required
def manage_equipment_photos(equipment_id):

    from flask import abort
    from sqlalchemy.exc import SQLAlchemyError

    unit = Equipment.query.get_or_404(equipment_id)

    if not photo_links_available(db):
        abort(503)

    root = app.config["UPLOAD_FOLDER"]

    if request.method == "POST":

        if not valid_equipment_csrf(
            request.form.get("csrf_token")
        ):
            abort(403)

        try:
            action = request.form.get("action", "link")

            if action == "link":

                category = request.form.get("photo_category", "")
                photo_id = int(request.form.get("photo_id", ""))

                link_photo(
                    db,
                    equipment_id,
                    category,
                    photo_id,
                    request.form.get("component", "general"),
                    request.form.get("photo_type", "general"),
                    current_user().id
                )

                flash("Photograph association saved.")

            elif action == "unlink":

                unlink_photo(
                    db,
                    equipment_id,
                    int(request.form.get("link_id", ""))
                )

                flash(
                    "Photograph association removed. "
                    "Original photograph preserved."
                )

            else:
                raise ValueError("Invalid photograph action")

        except (ValueError, LookupError) as error:

            flash(str(error))

        except SQLAlchemyError:

            db.session.rollback()
            app.logger.exception("Equipment photograph assignment failed")

            flash("Unable to save photograph association.")

        return redirect(url_for(
            "manage_equipment_photos",
            equipment_id=equipment_id
        ))

    photos = eligible_photos(db, equipment_id, root)

    links = linked_photos(db, equipment_id, root)

    existing = {
        (record["photo_category"], record["photo_id"]): record
        for record in links
    }

    for photo in photos:
        photo["association"] = existing.get((
            photo["category"], photo["id"]
        ))

    return render_template(
        "equipment_photos.html",
        unit=unit,
        photos=photos,
        links=links,
        components=COMPONENTS,
        photo_types=PHOTO_TYPES,
        csrf=equipment_csrf_token(),
        user=current_user()
    )


@app.route("/field")
@login_required
def field_dashboard():
    user = current_user()

    if getattr(user, "role", "") == "admin":
        jobs = ServiceJob.query.order_by(ServiceJob.id.desc()).all()
    else:
        jobs = ServiceJob.query.filter_by(technician=user.name).order_by(ServiceJob.id.desc()).all()

    def job_priority(job):
        status = (job.status or "Open").lower()
        date_text = str(getattr(job, "scheduled_date", "") or getattr(job, "date", "") or "")

        if status in ["completed", "billed", "closed"]:
            status_rank = 3
        elif "progress" in status:
            status_rank = 1
        else:
            status_rank = 2

        return (status_rank, date_text, -job.id)

    jobs = sorted(jobs, key=job_priority)

    customers = {c.id: c for c in Customer.query.all()}
    properties = {p.id: p for p in Property.query.all()}

    equipment_by_property = {}
    for e in Equipment.query.all():
        equipment_by_property.setdefault(e.property_id, []).append(e)

    return render_template(
        "field.html",
        jobs=jobs,
        customers=customers,
        properties=properties,
        equipment_by_property=equipment_by_property,
        user=user,
        current_user=user
    )


def save_service_job_photo(job, file, caption):
    if not allowed_file(file.filename):
        raise ValueError("Unsupported photograph format.")

    filename, latitude, longitude = save_uploaded_photo(
        file, f"job_{job.id}"
    )

    photo = ServiceJobPhoto(
        job_id=job.id,
        filename=filename,
        caption=(caption or "")[:255],
        latitude=latitude,
        longitude=longitude,
        uploaded_at=datetime.utcnow(),
        uploaded_by_user_id=current_user().id
    )

    db.session.add(photo)
    return photo


@app.route("/jobs/<int:job_id>/quick-update", methods=["POST"])
@login_required
def quick_update_job(job_id):
    job = authorized_service_job(job_id)
    require_service_csrf()

    status = request.form.get("status")
    note = request.form.get("note")

    previous_status = job.status

    if status:
        job.status = status

    if (
        job.status == "Completed"
        and previous_status != "Completed"
        and job.completed_at is None
    ):
        job.completed_at = datetime.utcnow()

    job.updated_at = datetime.utcnow()

    if note and note.strip():
        from zoneinfo import ZoneInfo
        from datetime import timezone

        recorded = datetime.now(timezone.utc).astimezone(
            ZoneInfo("America/Chicago")
        )

        entry = (
            recorded.strftime("%Y-%m-%d %I:%M %p %Z")
            + " - " + current_user().name
            + "\n" + note.strip()[:10000]
        )

        job.notes = (
            (job.notes or "") + "\n\n" + entry
        ).strip()

    file = request.files.get("photo")

    if file and file.filename:
        try:
            save_service_job_photo(
                job, file, note or "Field photo"
            )
        except (
            ValueError, OSError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning
        ):
            flash(
                "Photograph could not be saved. "
                "Your job notes will still be saved."
            )

    db.session.commit()
    flash("Job updated.")
    return redirect(url_for("field_dashboard"))


class ServiceJobPhoto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.Integer, db.ForeignKey("service_job.id"), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    caption = db.Column(db.String(255))

    uploaded_at = db.Column(db.DateTime)
    captured_at = db.Column(db.DateTime)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    uploaded_by_user_id = db.Column(db.Integer)


@app.route("/service-jobs/<int:job_id>/photos", methods=["POST"])
@login_required
def add_service_job_photo(job_id):
    db.create_all()
    job = authorized_service_job(job_id)
    require_service_csrf()

    file = request.files.get("photo")
    caption = request.form.get("caption")

    if file and file.filename:
        try:
            save_service_job_photo(job, file, caption)
            db.session.commit()
            flash("Job photo uploaded.")
        except (
            ValueError, OSError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning
        ):
            db.session.rollback()
            flash("Unable to process photograph.")

    return redirect(url_for("service_job_detail", job_id=job.id))


class ToucanInvoice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"))
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"))
    job_id = db.Column(db.Integer)
    invoice_number = db.Column(db.String(50))
    invoice_date = db.Column(db.String(30))
    status = db.Column(db.String(50), default="Draft")
    notes = db.Column(db.Text)
    subtotal = db.Column(db.Float, default=0)
    tax = db.Column(db.Float, default=0)
    total = db.Column(db.Float, default=0)




class PartsPrice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    part_name = db.Column(db.String(200), nullable=False)
    price = db.Column(db.Float, default=0)
    notes = db.Column(db.String(255))




def generate_invoice_number():
    last_invoice = (
        ToucanInvoice.query
        .order_by(ToucanInvoice.id.desc())
        .first()
    )

    if last_invoice and last_invoice.invoice_number:
        try:
            return str(int(last_invoice.invoice_number) + 1)
        except:
            pass

    return "9269"


class ToucanInvoiceItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("toucan_invoice.id"))
    description = db.Column(db.String(255))
    quantity = db.Column(db.Float, default=1)
    unit_price = db.Column(db.Float, default=0)
    line_total = db.Column(db.Float, default=0)


class InvoiceRevision(db.Model):
    __tablename__ = "invoice_revision"

    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, nullable=False, index=True)
    actor_id = db.Column(db.Integer, nullable=False)
    changed_at = db.Column(db.DateTime(timezone=True), nullable=False)
    reason = db.Column(db.String(500), nullable=False)
    before_json = db.Column(db.Text, nullable=False)
    after_json = db.Column(db.Text, nullable=False)




@app.route("/invoice-center")
@login_required
@admin_required
def invoice_center():
    from modules.invoice_manager.filters import filter_invoices

    invoices = ToucanInvoice.query.order_by(
        ToucanInvoice.id.desc()
    ).all()

    customers = {c.id: c for c in Customer.query.all()}
    properties = {p.id: p for p in Property.query.all()}

    filters = {
        "query": request.args.get("query", "").strip()[:150],
        "start": request.args.get("start", "").strip(),
        "end": request.args.get("end", "").strip(),
        "status": request.args.get("status", "all"),
        "sort": request.args.get("sort", "newest")
    }

    error = None

    try:
        results, totals = filter_invoices(
            invoices, customers, properties, **filters
        )
    except ValueError as exc:
        error = str(exc)
        results, totals = filter_invoices(
            [], customers, properties
        )

    return render_template(
        "invoice_center.html",
        invoices=results,
        customers=customers,
        properties=properties,
        filters=filters,
        totals=totals,
        error=error,
        user=current_user()
    ), 200, {
        "Cache-Control": "private, no-store",
        "Referrer-Policy": "no-referrer"
    }



def resolve_customer_property(values):
    from flask import abort

    def get_id(field):
        raw = values.get(field, "")
        if raw is None or not str(raw).strip():
            return None

        try:
            value = int(raw)
        except (TypeError, ValueError):
            abort(400, description="Invalid customer or property.")

        if value <= 0:
            abort(400, description="Invalid customer or property.")

        return value

    customer_id = get_id("customer_id")
    property_id = get_id("property_id")

    customer = (
        db.session.get(Customer, customer_id)
        if customer_id else None
    )

    if customer_id and customer is None:
        abort(404, description="Customer not found.")

    property = (
        db.session.get(Property, property_id)
        if property_id else None
    )

    if property_id and property is None:
        abort(404, description="Property not found.")

    if property:
        if property.archived:
            abort(400, description="Property is archived.")

        if customer and customer.id != property.customer_id:
            abort(
                400,
                description="Property does not belong to selected customer."
            )

        if customer is None:
            customer = db.session.get(
                Customer, property.customer_id
            )

            if customer is None:
                abort(404, description="Customer not found.")

    return customer, property


@app.route("/invoice-center/new", methods=["GET", "POST"])
@login_required
@admin_required
def new_toucan_invoice():
    db.create_all()

    customer, property = resolve_customer_property(
        request.form if request.method == "POST"
        else request.args
    )

    if request.method == "POST":
        invoice = ToucanInvoice(
            customer_id=customer.id if customer else None,
            property_id=property.id if property else None,
            invoice_number=generate_invoice_number(),
            invoice_date=request.form.get("invoice_date"),
            status=request.form.get("status") or "Unpaid",
            notes=request.form.get("notes")
        )
        db.session.add(invoice)
        db.session.commit()

        subtotal = 0

        descriptions = request.form.getlist("description[]")
        quantities = request.form.getlist("quantity[]")
        prices = request.form.getlist("unit_price[]")

        for desc, qty, price in zip(descriptions, quantities, prices):
            if not desc.strip():
                continue

            q = float(qty or 0)
            p = float(price or 0)
            line_total = q * p
            subtotal += line_total

            item = ToucanInvoiceItem(
                invoice_id=invoice.id,
                description=desc,
                quantity=q,
                unit_price=p,
                line_total=line_total
            )
            db.session.add(item)

        tax_rate = float(request.form.get("tax_rate") or 0)
        tax = subtotal * (tax_rate / 100)
        total = subtotal + tax

        invoice.subtotal = subtotal
        invoice.tax = tax
        invoice.total = total

        db.session.commit()
        flash("Invoice created.")
        return redirect(url_for("toucan_invoice_detail", invoice_id=invoice.id))

    customers = Customer.query.order_by(Customer.last_name.asc(), Customer.first_name.asc()).all()
    properties = Property.query.order_by(Property.property_name.asc()).all()
    return render_template(
        "new_toucan_invoice.html",
        customers=customers,
        properties=properties,
        customer=customer,
        property=property,
        job=None
    )


@app.route("/invoice-center/from-job/<int:job_id>", methods=["GET", "POST"])
@login_required
@admin_required
def invoice_from_job(job_id):
    job = ServiceJob.query.get_or_404(job_id)
    customer = Customer.query.get(job.customer_id) if job.customer_id else None
    property = Property.query.get(job.property_id) if job.property_id else None

    if request.method == "POST":
        invoice = ToucanInvoice(
            customer_id=request.form.get("customer_id") or job.customer_id or None,
            property_id=request.form.get("property_id") or job.property_id or None,
            job_id=job.id,
            invoice_number=generate_invoice_number(),
            invoice_date=request.form.get("invoice_date"),
            status=request.form.get("status") or "Unpaid",
            notes=request.form.get("notes")
        )
        db.session.add(invoice)
        db.session.commit()

        subtotal = 0
        descriptions = request.form.getlist("description[]")
        quantities = request.form.getlist("quantity[]")
        prices = request.form.getlist("unit_price[]")

        for desc, qty, price in zip(descriptions, quantities, prices):
            if not desc.strip():
                continue

            q = float(qty or 0)
            p = float(price or 0)
            line_total = q * p
            subtotal += line_total

            item = ToucanInvoiceItem(
                invoice_id=invoice.id,
                description=desc,
                quantity=q,
                unit_price=p,
                line_total=line_total
            )
            db.session.add(item)

        tax_rate = float(request.form.get("tax_rate") or 0)
        tax = subtotal * (tax_rate / 100)

        invoice.subtotal = subtotal
        invoice.tax = tax
        invoice.total = subtotal + tax

        # Mark job billed after invoice is created
        job.status = "Billed"

        db.session.commit()
        flash("Invoice created from job.")
        return redirect(url_for("toucan_invoice_detail", invoice_id=invoice.id))

    customers = Customer.query.order_by(Customer.last_name.asc(), Customer.first_name.asc()).all()
    properties = Property.query.order_by(Property.property_name.asc()).all()

    return render_template(
        "new_toucan_invoice.html",
        customers=customers,
        properties=properties,
        job=job,
        customer=customer,
        property=property
    )



def invoice_asset_data(filename):
    import base64
    from pathlib import Path

    asset_path = Path(app.root_path) / "static" / filename

    if not asset_path.exists():
        return ""

    suffix = asset_path.suffix.lower()

    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }.get(suffix, "application/octet-stream")

    return (
        f"data:{mime};base64,"
        + base64.b64encode(asset_path.read_bytes()).decode("ascii")
    )


@app.route("/invoice-center/<int:invoice_id>/preview")
@login_required
@admin_required
def invoice_preview(invoice_id):
    import base64

    invoice = ToucanInvoice.query.get_or_404(invoice_id)
    items = ToucanInvoiceItem.query.filter_by(invoice_id=invoice.id).all()

    customer = (
        Customer.query.get(invoice.customer_id)
        if invoice.customer_id else None
    )

    property = (
        Property.query.get(invoice.property_id)
        if invoice.property_id else None
    )

    logo_path = Path(app.root_path) / "static" / "logo.png"
    logo_data = ""

    if logo_path.exists():
        logo_data = (
            "data:image/png;base64,"
            + base64.b64encode(logo_path.read_bytes()).decode("ascii")
        )

    return render_template(
        "invoice_export.html",
        invoice=invoice,
        items=items,
        customer=customer,
        property=property,
        logo_data=logo_data,
        thank_you_data=invoice_asset_data("thank_you_exact.png")
    )


@app.route("/invoice-center/<int:invoice_id>")
@login_required
@admin_required
def toucan_invoice_detail(invoice_id):
    invoice = ToucanInvoice.query.get_or_404(invoice_id)
    items = ToucanInvoiceItem.query.filter_by(invoice_id=invoice.id).all()
    customer = Customer.query.get(invoice.customer_id) if invoice.customer_id else None
    property = Property.query.get(invoice.property_id) if invoice.property_id else None
    return render_template("toucan_invoice_detail.html", invoice=invoice, items=items, customer=customer, property=property)



@app.route("/invoice-center/<int:invoice_id>/status", methods=["POST"])
@login_required
@admin_required
def update_invoice_status(invoice_id):
    import secrets
    from flask import abort

    expected = session.get("invoice_csrf_token", "")
    supplied = request.form.get("csrf_token", "")

    if not expected or not supplied:
        abort(403)

    if not supplied.isascii():
        abort(403)

    if not secrets.compare_digest(expected, supplied):
        abort(403)

    status = request.form.get("status", "").strip()

    if status not in {"Draft", "Unpaid", "Paid", "Void"}:
        abort(400)

    invoice = ToucanInvoice.query.get_or_404(invoice_id)
    previous = invoice.status

    invoice.status = status

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    app.logger.info(
        "Invoice status updated: invoice_id=%s actor_id=%s old=%r new=%r",
        invoice.id, current_user().id, previous, status
    )

    flash("Invoice status updated to " + status + ".")

    return redirect(
        url_for("toucan_invoice_detail", invoice_id=invoice.id)
    )


@app.context_processor
def invoice_security_context():
    import secrets

    def invoice_csrf_token():
        if not session.get("invoice_csrf_token"):
            session["invoice_csrf_token"] = secrets.token_urlsafe(32)
        return session["invoice_csrf_token"]

    return {"invoice_csrf_token": invoice_csrf_token}






# ===== PROPERTY MAP =====
@app.route("/property-map")
@login_required
def property_map():
    properties = Property.query.order_by(Property.property_name.asc()).all()
    customers = {c.id: c for c in Customer.query.all()}
    return render_template(
        "property_map.html",
        properties=properties,
        customers=customers,
        user=current_user()
    )


@app.route("/properties/geocode")
@login_required
@admin_required
def geocode_properties():
    import time
    import requests

    updated = 0
    skipped = 0
    failed = 0

    props = Property.query.order_by(Property.id.asc()).all()

    for prop in props:
        if getattr(prop, 'latitude', None) and getattr(prop, 'longitude', None):
            skipped += 1
            continue

        if not prop.address:
            failed += 1
            continue

        try:
            response = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "q": prop.address,
                    "format": "json",
                    "limit": 1
                },
                headers={
                    "User-Agent": "ToucanHVAC/1.0"
                },
                timeout=10
            )

            data = response.json()

            if data:
                setattr(prop, 'latitude', float(data[0]["lat"]))
                setattr(prop, 'longitude', float(data[0]["lon"]))
                updated += 1
                db.session.commit()
            else:
                failed += 1

            time.sleep(1)

        except Exception:
            failed += 1

    failed_addresses = []

    for prop in Property.query.all():
        if prop.latitude and prop.longitude:
            skipped += 1
            continue

        address = ", ".join(filter(None, [
            prop.address,
            getattr(prop, "city", ""),
            getattr(prop, "state", ""),
            getattr(prop, "zip_code", "")
        ])).strip()

        if not address:
            failed += 1
            failed_addresses.append(f"Property ID {prop.id}: Missing address")
            continue

        try:
            lat, lng = google_geocode_address(address)
            prop.latitude = lat
            prop.longitude = lng
            updated += 1

        except Exception as e:
            failed += 1
            failed_addresses.append(f"{address} ({e})")

    db.session.commit()

    msg = f"Geocoding complete. Updated: {updated}. Already had coordinates: {skipped}. Failed: {failed}."

    if failed_addresses:
        msg += " Failed addresses: " + " | ".join(failed_addresses[:10])

    flash(msg)
    return redirect(url_for("property_map"))

@app.route("/reports")
@login_required
@admin_required
def reports_dashboard():
    return render_template("reports.html", user=current_user())




@app.route("/reports/customers/pdf")
@login_required
@admin_required
def report_customers_pdf():
    customers = Customer.query.order_by(Customer.last_name.asc(), Customer.first_name.asc()).all()
    return render_template("report_customers.html", customers=customers, user=current_user())

@app.route("/reports/customers")
@login_required
@admin_required
def report_customers():
    customers = Customer.query.order_by(Customer.last_name.asc(), Customer.first_name.asc()).all()
    return render_template("report_customers.html", customers=customers, user=current_user())


@app.route("/reports/equipment")
@login_required
@admin_required
def report_equipment():
    from modules.equipment_manager.lifecycle import (
        filter_equipment, get_lifecycle_statuses, equipment_status
    )

    selected_status = request.args.get("status", "active")

    if selected_status not in {
        "active", "all", "history",
        "inactive", "archived", "retired"
    }:
        selected_status = "active"

    equipment = Equipment.query.order_by(Equipment.id.desc()).all()

    equipment = filter_equipment(
        db, equipment, selected_status
    )

    statuses = get_lifecycle_statuses(db)

    equipment_statuses = {
        unit.id: equipment_status(unit, statuses)
        for unit in equipment
    }
    properties = {p.id: p for p in Property.query.all()}
    customers = {c.id: c for c in Customer.query.all()}
    return render_template("report_equipment.html", equipment=equipment,
        selected_status=selected_status,
        equipment_statuses=equipment_statuses, properties=properties, customers=customers, user=current_user())


@app.route("/reports/invoices")
@login_required
@admin_required
def report_invoices():
    invoices = ToucanInvoice.query.order_by(ToucanInvoice.id.desc()).all()
    customers = {c.id: c for c in Customer.query.all()}
    properties = {p.id: p for p in Property.query.all()}
    return render_template("report_invoices.html", invoices=invoices, customers=customers, properties=properties, user=current_user())


@app.route("/reports/filter-reminders")
@login_required
@admin_required
def report_filter_reminders():
    equipment = Equipment.query.order_by(Equipment.id.desc()).all()
    properties = {p.id: p for p in Property.query.all()}
    customers = {c.id: c for c in Customer.query.all()}
    return render_template("report_filter_reminders.html", equipment=equipment, properties=properties, customers=customers, user=current_user())


@app.route("/reports/filters")
@login_required
@admin_required
def report_filters():
    from modules.equipment_manager.lifecycle import filter_equipment

    equipment = Equipment.query.order_by(
        Equipment.filter_size.asc()
    ).all()

    equipment = filter_equipment(db, equipment, "active")
    properties = {p.id: p for p in Property.query.all()}
    customers = {c.id: c for c in Customer.query.all()}
    return render_template("report_filters.html", equipment=equipment, properties=properties, customers=customers, user=current_user())






@app.route("/reports/parts-prices", methods=["GET", "POST"])
@login_required
@admin_required
def report_parts_prices():

    if request.method == "POST":

        part = PartsPrice(
            part_name=request.form.get("part_name"),
            price=float(request.form.get("price") or 0),
            notes=request.form.get("notes")
        )

        db.session.add(part)
        db.session.commit()

        flash("Part added.")

        return redirect(url_for("report_parts_prices"))

    parts = PartsPrice.query.order_by(PartsPrice.part_name.asc()).all()

    return render_template(
        "report_parts_prices.html",
        parts=parts,
        user=current_user()
    )


@app.route("/technicians")
@login_required
@admin_required
def technicians():
    techs = User.query.order_by(User.name.asc()).all()

    return render_template(
        "technicians.html",
        technicians=techs,
        user=current_user()
    )


@app.route("/technicians/new", methods=["GET", "POST"])
@login_required
@admin_required
def new_technician():

    if request.method == "POST":

        user = User(
            name=request.form.get("name"),
            email=request.form.get("email"),
            role=request.form.get("role") or "technician"
        )
        user.set_password(request.form.get("password"))

        db.session.add(user)
        db.session.commit()

        flash("Technician added.")

        return redirect(url_for("technicians"))

    return render_template(
        "new_technician.html",
        user=current_user()
    )


@app.route("/technicians/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
@admin_required
def edit_technician(user_id):

    technician = User.query.get_or_404(user_id)

    if request.method == "POST":

        technician.name = request.form.get("name")
        technician.email = request.form.get("email")

        if request.form.get("password"):
            technician.set_password(request.form.get("password"))

        technician.role = request.form.get("role")

        db.session.commit()

        flash("Technician updated.")

        return redirect(url_for("technicians"))

    return render_template(
        "edit_technician.html",
        technician=technician,
        user=current_user()
    )



# ===== PDF INVOICE ROUTE - USES REAL INVOICE TEMPLATE =====
@app.route("/equipment/<int:equipment_id>/decode")
def decode_equipment(equipment_id):
    unit = Equipment.query.get_or_404(equipment_id)

    brand = (getattr(unit, "brand", "") or "").strip()
    model = (getattr(unit, "model_number", "") or getattr(unit, "model", "") or "").strip()
    serial = (getattr(unit, "serial_number", "") or "").strip()

    info = {
        "brand": brand,
        "model": model,
        "serial": serial,
        "equipment_type": "Unknown",
        "tonnage": "Unknown",
        "btu": "Unknown",
        "voltage": "Unknown",
        "estimated_age": "Unknown",
        "notes": [],
        "warranty_name": "Google Warranty Search",
        "warranty_url": ""
    }

    brand_upper = brand.upper()

    warranty_links = [
        (["LENNOX"], "Lennox Warranty Lookup", "https://www.lennox.com/residential/owners/assistance/warranty/"),
        (["TRANE", "AMERICAN STANDARD"], "Trane / American Standard Warranty Lookup", "https://www.trane.com/residential/en/resources/warranty-and-registration/"),
        (["GOODMAN", "AMANA", "DAIKIN"], "Goodman / Amana / Daikin Warranty Lookup", "https://www.goodmanmfg.com/support/warranty-lookup"),
        (["NORDYNE", "NORTEK", "INTERTHERM", "MILLER", "FRIGIDAIRE"], "Nortek / Nordyne Warranty Lookup", "https://www.nortekhvacwarranty.com/"),
        (["CARRIER", "BRYANT", "PAYNE"], "Carrier / Bryant / Payne Warranty Lookup", "https://www.carrier.com/residential/en/us/warranty-lookup/"),
        (["RHEEM", "RUUD"], "Rheem / Ruud Warranty Lookup", "https://www.rheem.com/warranty/"),
        (["YORK", "COLEMAN", "LUXAIRE"], "York / Coleman / Luxaire Warranty Lookup", "https://www.york.com/residential-equipment/warranty-and-registration"),
        (["ICP", "TEMPSTAR", "COMFORTMAKER", "HEIL", "ARCOAIRE"], "ICP Warranty Lookup", "https://www.icpusa.com/en/us/warranty/"),
    ]

    for names, label, url in warranty_links:
        if any(name in brand_upper for name in names):
            info["warranty_name"] = label
            info["warranty_url"] = url
            break

    if not info["warranty_url"]:
        info["warranty_url"] = "https://www.google.com/search?q=" + quote_plus(f"{brand} warranty lookup {serial}")

    # Lennox model decoder example: 14HPX-042-230-19
    if "LENNOX" in brand.upper() or model.upper().startswith(("14HPX", "13ACX", "ML14", "ML17", "EL16", "XC", "XP")):
        m = model.upper()

        if "HP" in m or "XP" in m:
            info["equipment_type"] = "Heat Pump Condenser"
        elif "AC" in m or "XC" in m:
            info["equipment_type"] = "Air Conditioner Condenser"

        ton_map = {
            "018": ("1.5 ton", "18,000 BTU"),
            "024": ("2 ton", "24,000 BTU"),
            "030": ("2.5 ton", "30,000 BTU"),
            "036": ("3 ton", "36,000 BTU"),
            "042": ("3.5 ton", "42,000 BTU"),
            "048": ("4 ton", "48,000 BTU"),
            "060": ("5 ton", "60,000 BTU"),
        }

        for code, values in ton_map.items():
            if code in m:
                info["tonnage"], info["btu"] = values
                break

        if "230" in m:
            info["voltage"] = "208/230 volt"

        # Lennox serial example: 1915G27047 = 2015, G = July
        months = {
            "A": "January", "B": "February", "C": "March", "D": "April",
            "E": "May", "F": "June", "G": "July", "H": "August",
            "J": "September", "K": "October", "L": "November", "M": "December"
        }

        s = serial.upper()
        if len(s) >= 5 and s[2:4].isdigit():
            year = "20" + s[2:4]
            month = months.get(s[4], "")
            if month:
                info["estimated_age"] = f"Manufactured around {month} {year}"
            else:
                info["estimated_age"] = f"Manufactured around {year}"

        info["notes"].append("Lennox decoding is an estimate. Always verify with the manufacturer or distributor.")

    return render_template("equipment_decode.html", unit=unit, info=info)




@app.route("/equipment/<int:equipment_id>/warranty", methods=["POST"])
def update_equipment_warranty(equipment_id):
    unit = Equipment.query.get_or_404(equipment_id)

    unit.warranty_status = request.form.get("warranty_status", "")
    unit.warranty_expiration = request.form.get("warranty_expiration", "")
    unit.warranty_last_checked = request.form.get("warranty_last_checked", "")
    unit.warranty_notes = request.form.get("warranty_notes", "")

    db.session.commit()
    return redirect(f"/equipment/{equipment_id}")




@app.route("/reports/pricing")
@login_required
@admin_required
def pricing_report():
    items = PriceItem.query.order_by(PriceItem.category.asc(), PriceItem.part_name.asc()).all()
    return render_template("pricing_report.html", items=items)


@app.route("/reports/pricing/add", methods=["POST"])
@login_required
@admin_required
def add_price_item():

    item = PriceItem(
        part_name=request.form.get("part_name"),
        category=request.form.get("category"),
        price=float(request.form.get("price") or 0),
        notes=request.form.get("notes"),
    )

    db.session.add(item)
    db.session.commit()

    return redirect("/reports/pricing")




@app.route("/price-list")
@app.route("/parts-price-list")
@login_required
@admin_required
def price_list_shortcut():
    return redirect("/reports/pricing")




# ---- Invoice URL aliases / export fallbacks ----
@app.route("/invoice/<int:invoice_id>")
@app.route("/invoices/<int:invoice_id>")
@login_required
@admin_required
def invoice_alias(invoice_id):
    return redirect(f"/invoice-center/{invoice_id}")


@app.route("/invoice/<int:invoice_id>/pdf")
@app.route("/invoices/<int:invoice_id>/pdf")
@login_required
@admin_required
def invoice_pdf(invoice_id):
    from io import BytesIO
    from flask import send_file, request
    from weasyprint import HTML

    invoice = ToucanInvoice.query.get_or_404(invoice_id)
    items = ToucanInvoiceItem.query.filter_by(invoice_id=invoice.id).all()
    customer = Customer.query.get(invoice.customer_id) if invoice.customer_id else None
    property = Property.query.get(invoice.property_id) if invoice.property_id else None

    import base64

    logo_path = Path(app.root_path) / "static" / "logo.png"
    logo_data = ""

    if logo_path.exists():
        logo_data = (
            "data:image/png;base64,"
            + base64.b64encode(logo_path.read_bytes()).decode("ascii")
        )

    html = render_template(
        "invoice_export.html",
        invoice=invoice,
        items=items,
        customer=customer,
        property=property,
        logo_data=logo_data,
        thank_you_data=invoice_asset_data("thank_you_exact.png")
    )

    pdf_bytes = HTML(
        string=html,
        base_url=request.url_root
    ).write_pdf()

    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"Toucan_Invoice_{invoice.invoice_number or invoice.id}.pdf"
    )


@app.route("/invoice/<int:invoice_id>/jpg")
@app.route("/invoices/<int:invoice_id>/jpg")
@app.route("/invoice-center/<int:invoice_id>/jpg")
@login_required
@admin_required
def invoice_jpg(invoice_id):
    from io import BytesIO
    from flask import send_file, request
    from weasyprint import HTML
    import fitz

    invoice = ToucanInvoice.query.get_or_404(invoice_id)
    items = ToucanInvoiceItem.query.filter_by(invoice_id=invoice.id).all()
    customer = Customer.query.get(invoice.customer_id) if invoice.customer_id else None
    property = Property.query.get(invoice.property_id) if invoice.property_id else None

    import base64

    logo_path = Path(app.root_path) / "static" / "logo.png"
    logo_data = ""

    if logo_path.exists():
        logo_data = (
            "data:image/png;base64,"
            + base64.b64encode(logo_path.read_bytes()).decode("ascii")
        )

    html = render_template(
        "invoice_export.html",
        invoice=invoice,
        items=items,
        customer=customer,
        property=property,
        logo_data=logo_data,
        thank_you_data=invoice_asset_data("thank_you_exact.png")
    )

    pdf_bytes = HTML(
        string=html,
        base_url=request.url_root
    ).write_pdf()

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    page = doc[0]

    pix = page.get_pixmap(
        matrix=fitz.Matrix(2.2, 2.2),
        alpha=False
    )

    jpg_bytes = pix.tobytes("jpeg")
    doc.close()

    return send_file(
        BytesIO(jpg_bytes),
        mimetype="image/jpeg",
        as_attachment=True,
        download_name=f"Toucan_Invoice_{invoice.invoice_number or invoice.id}.jpg"
    )


class MonitoringAlert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("monitoring_device.id"), nullable=False)
    reading_id = db.Column(db.Integer, db.ForeignKey("sensor_reading.id"), nullable=True)
    timestamp = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    alert_type = db.Column(db.String(100), nullable=False)
    severity = db.Column(db.String(50), nullable=False, default="warning")
    message = db.Column(db.Text, nullable=False)
    resolved = db.Column(db.Boolean, default=False)

    send_sms = db.Column(db.Boolean, default=False)
    sms_phone_number = db.Column(db.String(50), nullable=True)

    send_email = db.Column(db.Boolean, default=False)
    email_address = db.Column(db.String(150), nullable=True)

    notification_sent = db.Column(db.Boolean, default=False)
    notification_sent_at = db.Column(db.DateTime, nullable=True)




def ensure_monitor_amp_columns():
    from sqlalchemy import text as sa_text, inspect
    try:
        inspector = inspect(db.engine)
        cols = [c["name"] for c in inspector.get_columns("sensor_reading")]

        needed = {
            "compressor_amps": "FLOAT",
            "blower_amps": "FLOAT",
            "condenser_fan_amps": "FLOAT",
            "total_amps": "FLOAT",
            "compressor_running": "BOOLEAN DEFAULT 0",
            "blower_running": "BOOLEAN DEFAULT 0",
            "runtime_minutes": "FLOAT",
            "voltage": "FLOAT",
            "suction_pressure": "FLOAT",
            "liquid_pressure": "FLOAT",
            "suction_line_temp": "FLOAT",
            "liquid_line_temp": "FLOAT",
            "superheat": "FLOAT",
            "subcooling": "FLOAT",
            "refrigerant_type": "VARCHAR(30)",
            "vibration_x": "FLOAT",
            "vibration_y": "FLOAT",
            "vibration_z": "FLOAT",
            "vibration_rms": "FLOAT",
            "vibration_peak": "FLOAT"
        }

        with db.engine.begin() as conn:
            for col, sql_type in needed.items():
                if col not in cols:
                    conn.execute(sa_text(f"ALTER TABLE sensor_reading ADD COLUMN {col} {sql_type}"))
    except Exception as e:
        print("Monitor amp column check skipped:", e)


@app.route("/api/monitoring/upload", methods=["POST"])
def upload_monitoring_data():
    ensure_monitor_amp_columns()
    data = request.get_json(silent=True) or {}

    device_uid = data.get("device_uid")
    api_key = data.get("api_key")

    if not device_uid:
        return {"ok": False, "error": "Missing device_uid"}, 400

    if not api_key:
        return {"ok": False, "error": "Missing api_key"}, 401

    device = MonitoringDevice.query.filter_by(device_uid=device_uid).first()

    env_key = os.environ.get("TOUCAN_MONITOR_API_KEY")

    if env_key and api_key == env_key:
        if not device:
            device = MonitoringDevice(
                device_uid=device_uid,
                device_name=data.get("device_name") or device_uid,
                api_key=api_key
            )
            db.session.add(device)
            db.session.commit()
        elif not device.api_key:
            device.api_key = api_key
            db.session.commit()
    else:
        if not device:
            return {"ok": False, "error": "Unknown device"}, 404

        if not device.api_key or device.api_key != api_key:
            return {"ok": False, "error": "Invalid api_key"}, 403

    supply_temp = data.get("supply_temp")
    return_temp = data.get("return_temp")

    temp_split = None
    if supply_temp is not None and return_temp is not None:
        temp_split = float(return_temp) - float(supply_temp)

    reading = SensorReading(
        device_id=device.id,
        supply_temp=supply_temp,
        return_temp=return_temp,
        attic_temp=data.get("attic_temp"),
        humidity=data.get("humidity"),
        temp_split=temp_split,
        overflow_alert=bool(data.get("overflow_alert", False)),
        system_running=bool(data.get("system_running", False)),

        compressor_amps=data.get("compressor_amps"),
        blower_amps=data.get("blower_amps"),
        condenser_fan_amps=data.get("condenser_fan_amps"),
        total_amps=data.get("total_amps"),

        compressor_running=bool(data.get("compressor_running", False)),
        blower_running=bool(data.get("blower_running", False)),

        runtime_minutes=data.get("runtime_minutes"),
        voltage=data.get("voltage"),

        suction_pressure=data.get("suction_pressure"),
        liquid_pressure=data.get("liquid_pressure"),
        suction_line_temp=data.get("suction_line_temp"),
        liquid_line_temp=data.get("liquid_line_temp"),
        superheat=data.get("superheat"),
        subcooling=data.get("subcooling"),
        refrigerant_type=data.get("refrigerant_type"),

        vibration_x=data.get("vibration_x"),
        vibration_y=data.get("vibration_y"),
        vibration_z=data.get("vibration_z"),
        vibration_rms=data.get("vibration_rms"),
        vibration_peak=data.get("vibration_peak"),

        raw_json=str(data)
    )

    device.last_seen = datetime.utcnow()

    db.session.add(reading)
    db.session.flush()

    alerts = []

    if reading.overflow_alert:
        alerts.append(MonitoringAlert(
            device_id=device.id,
            reading_id=reading.id,
            alert_type="condensate_overflow",
            severity="danger",
            message="Condensate overflow switch is triggered."
        ))

    if reading.temp_split is not None and reading.system_running:
        if reading.temp_split < 14:
            alerts.append(MonitoringAlert(
                device_id=device.id,
                reading_id=reading.id,
                alert_type="low_temp_split",
                severity="warning",
                message=f"Low cooling temperature split detected: {reading.temp_split:.1f}°F."
            ))

        if reading.temp_split > 24:
            alerts.append(MonitoringAlert(
                device_id=device.id,
                reading_id=reading.id,
                alert_type="high_temp_split",
                severity="warning",
                message=f"High cooling temperature split detected: {reading.temp_split:.1f}°F."
            ))

    if reading.attic_temp is not None and reading.attic_temp > 120:
        alerts.append(MonitoringAlert(
            device_id=device.id,
            reading_id=reading.id,
            alert_type="high_attic_temp",
            severity="warning",
            message=f"High attic temperature detected: {reading.attic_temp:.1f}°F."
        ))

    notification_setting = MonitoringNotificationSetting.query.first()

    for alert in alerts:
        if notification_setting:
            alert.send_sms = bool(notification_setting.sms_enabled)
            alert.sms_phone_number = notification_setting.sms_phone_number

            alert.send_email = bool(notification_setting.email_enabled)
            alert.email_address = notification_setting.email_address

        db.session.add(alert)

    db.session.commit()

    return {
        "ok": True,
        "message": "Reading saved",
        "device_id": device.id,
        "reading_id": reading.id,
        "temp_split": temp_split,
        "alerts_created": len(alerts)
    }






@app.route("/filter-club", methods=["GET", "POST"])
def public_filter_club():
    if request.method == "POST":
        signup = FilterClubSignup(
            first_name=request.form.get("first_name", "").strip(),
            last_name=request.form.get("last_name", "").strip(),
            phone=request.form.get("phone"),
            email=request.form.get("email"),
            address=request.form.get("address"),
            filter_size=request.form.get("filter_size"),
            frequency_days=int(request.form.get("frequency_days") or 90),
            notes=request.form.get("notes"),
            status="New"
        )
        db.session.add(signup)
        db.session.commit()

        flash("Thank you. Your Filter Club request was received.")
        return redirect("/filter-club/thanks")

    return render_template("public_filter_club.html")


@app.route("/filter-club/thanks")
def public_filter_club_thanks():
    return render_template("public_filter_club_thanks.html")




@app.route("/reports/filter-club/signups/<int:signup_id>/convert", methods=["POST"])
@login_required
@admin_required
def convert_filter_club_signup(signup_id):
    ensure_filter_club_columns()

    signup = FilterClubSignup.query.get_or_404(signup_id)

    customer = Customer(
        first_name=signup.first_name,
        last_name=signup.last_name,
        phone=signup.phone,
        email=signup.email,
        mailing_address=signup.address,
        filter_club_member=True,
        filter_size=signup.filter_size,
        filter_frequency_days=signup.frequency_days or 90,
        filter_monthly_price=float(request.form.get("monthly_price") or 14.99),
        filter_last_service=datetime.utcnow(),
        filter_next_due=datetime.utcnow() + timedelta(days=signup.frequency_days or 90),
        customer_since=datetime.utcnow()
    )

    db.session.add(customer)
    signup.status = "Converted"
    db.session.commit()

    return redirect(url_for("customer_detail", customer_id=customer.id))


@app.route("/reports/filter-club/signups")
@login_required
@admin_required
def filter_club_signups():
    signups = FilterClubSignup.query.order_by(FilterClubSignup.created_at.desc()).all()
    return render_template("filter_club_signups.html", signups=signups)




@app.route("/reports/filter-club/due")
@login_required
@admin_required
def filter_club_due_report():
    ensure_filter_club_columns()

    now = datetime.utcnow()
    week_end = now + timedelta(days=7)
    month_end = now + timedelta(days=30)

    members = Customer.query.filter_by(filter_club_member=True).order_by(Customer.last_name.asc()).all()

    overdue = []
    due_week = []
    due_month = []
    no_due_date = []

    for c in members:
        if not c.filter_next_due:
            no_due_date.append(c)
        elif c.filter_next_due < now:
            overdue.append(c)
        elif c.filter_next_due <= week_end:
            due_week.append(c)
        elif c.filter_next_due <= month_end:
            due_month.append(c)

    return render_template(
        "filter_club_due_report.html",
        overdue=overdue,
        due_week=due_week,
        due_month=due_month,
        no_due_date=no_due_date,
        now=now
    )


@app.route("/reports/filter-club")
@login_required
@admin_required
def filter_club_report():
    ensure_filter_club_columns()

    members = Customer.query.filter_by(filter_club_member=True).order_by(Customer.last_name.asc()).all()
    all_customers = Customer.query.order_by(Customer.last_name.asc()).all()

    monthly_revenue = sum(float(c.filter_monthly_price or 0) for c in members)
    annual_revenue = monthly_revenue * 12

    now = datetime.utcnow()
    due_soon = []
    overdue = []

    for c in members:
        if c.filter_next_due:
            if c.filter_next_due < now:
                overdue.append(c)
            elif c.filter_next_due <= now + timedelta(days=30):
                due_soon.append(c)

    return render_template(
        "filter_club_report.html",
        members=members,
        all_customers=all_customers,
        monthly_revenue=monthly_revenue,
        annual_revenue=annual_revenue,
        due_soon=due_soon,
        overdue=overdue
    )


@app.route("/customer/<int:customer_id>/filter-club", methods=["POST"])
def update_customer_filter_club(customer_id):
    ensure_filter_club_columns()

    customer = Customer.query.get_or_404(customer_id)

    customer.filter_club_member = bool(request.form.get("filter_club_member"))
    customer.filter_size = request.form.get("filter_size")
    customer.filter_frequency_days = int(request.form.get("filter_frequency_days") or 90)
    customer.filter_monthly_price = float(request.form.get("filter_monthly_price") or 0)

    last_service = request.form.get("filter_last_service")
    if last_service:
        try:
            customer.filter_last_service = datetime.strptime(last_service, "%Y-%m-%d")
            customer.filter_next_due = customer.filter_last_service + timedelta(days=customer.filter_frequency_days)
        except Exception:
            pass

    db.session.commit()
    return redirect(url_for("customer_detail", customer_id=customer.id))




@app.route("/executive-dashboard")
@login_required
@admin_required
def executive_dashboard():
    ensure_filter_club_columns()

    open_jobs = ServiceJob.query.filter(ServiceJob.status != "Paid").count()
    total_customers = Customer.query.count()

    filter_members = Customer.query.filter_by(filter_club_member=True).all()
    filter_mrr = sum(float(c.filter_monthly_price or 0) for c in filter_members)
    filter_arr = filter_mrr * 12

    monitors = MonitoringDevice.query.all()
    monitors_online = 0
    for d in monitors:
        if d.last_seen and (datetime.utcnow() - d.last_seen).total_seconds() < 300:
            monitors_online += 1

    monitor_alerts = MonitoringAlert.query.order_by(MonitoringAlert.id.desc()).limit(10).all()

    vip_customers = []
    for c in Customer.query.all():
        try:
            vip = vip_customer_summary(c)
            vip_customers.append((c, vip))
        except Exception:
            pass

    vip_customers = sorted(vip_customers, key=lambda x: x[1]["score"], reverse=True)[:10]

    recent_jobs = ServiceJob.query.order_by(ServiceJob.id.desc()).limit(8).all()

    return render_template(
        "executive_dashboard.html",
        open_jobs=open_jobs,
        total_customers=total_customers,
        filter_members=filter_members,
        filter_mrr=filter_mrr,
        filter_arr=filter_arr,
        monitors=monitors,
        monitors_online=monitors_online,
        monitor_alerts=monitor_alerts,
        vip_customers=vip_customers,
        recent_jobs=recent_jobs
    )


@app.route("/monitoring")
def monitoring():
    return redirect("/monitoring/platform")


@app.route("/monitoring/device/<int:device_id>")
def monitoring_device_detail(device_id):
    device = MonitoringDevice.query.get_or_404(device_id)

    readings = SensorReading.query.filter_by(device_id=device.id).order_by(SensorReading.timestamp.asc()).limit(100).all()

    labels = [r.timestamp.strftime("%m/%d %H:%M") for r in readings]
    supply_data = [r.supply_temp for r in readings]
    return_data = [r.return_temp for r in readings]
    split_data = [r.temp_split for r in readings]
    humidity_data = [r.humidity for r in readings]
    attic_data = [r.attic_temp for r in readings]

    latest = readings[-1] if readings else None

    return render_template(
        "monitoring_device_detail.html",
        device=device,
        readings=readings,
        latest=latest,
        labels=labels,
        supply_data=supply_data,
        return_data=return_data,
        split_data=split_data,
        humidity_data=humidity_data,
        attic_data=attic_data
    )





class MonitoringNotificationSetting(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    sms_enabled = db.Column(db.Boolean, default=False)
    sms_phone_number = db.Column(db.String(50), nullable=True)

    email_enabled = db.Column(db.Boolean, default=False)
    email_address = db.Column(db.String(150), nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=True)


@app.route("/monitoring/alerts")
def monitoring_alerts():
    alerts = MonitoringAlert.query.order_by(MonitoringAlert.timestamp.desc()).limit(100).all()
    return render_template("monitoring_alerts.html", alerts=alerts)




@app.route("/monitoring/notification-settings", methods=["GET", "POST"])
def monitoring_notification_settings():
    setting = MonitoringNotificationSetting.query.first()

    if not setting:
        setting = MonitoringNotificationSetting()
        db.session.add(setting)
        db.session.commit()

    if request.method == "POST":
        setting.sms_enabled = True if request.form.get("sms_enabled") == "on" else False
        setting.sms_phone_number = request.form.get("sms_phone_number", "").strip()

        setting.email_enabled = True if request.form.get("email_enabled") == "on" else False
        setting.email_address = request.form.get("email_address", "").strip()

        setting.updated_at = datetime.utcnow()

        db.session.commit()
        flash("Monitoring notification settings saved.")
        return redirect("/monitoring/notification-settings")

    return render_template("monitoring_notification_settings.html", setting=setting)




@app.route("/monitoring/devices")
def monitoring_devices():
    devices = MonitoringDevice.query.order_by(MonitoringDevice.id.desc()).all()
    return render_template("monitoring_devices.html", devices=devices)




@app.route("/monitoring/pending-notifications")
def monitoring_pending_notifications():
    alerts = MonitoringAlert.query.filter(
        MonitoringAlert.notification_sent == False,
        ((MonitoringAlert.send_sms == True) | (MonitoringAlert.send_email == True))
    ).order_by(MonitoringAlert.timestamp.desc()).limit(100).all()

    return render_template("monitoring_pending_notifications.html", alerts=alerts)







# =========================
# TOUCAN HVAC INVENTORY V2
# =========================

def inventory_db_path():
    candidates = [
        Path("instance/hvac.db"),
        Path("instance/app.db"),
        Path("hvac.db"),
        Path("app.db"),
    ]
    for c in candidates:
        if c.exists():
            return c
    return Path("instance/hvac.db")

def inventory_conn():
    db = inventory_db_path()
    db.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn

def init_inventory_v2():
    conn = inventory_conn()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS inventory_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT,
            part_name TEXT NOT NULL,
            part_number TEXT,
            description TEXT,
            unit_cost REAL DEFAULT 0,
            sell_price REAL DEFAULT 0,
            min_quantity INTEGER DEFAULT 0,
            supplier TEXT,
            notes TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS inventory_locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            location_name TEXT NOT NULL,
            location_type TEXT DEFAULT 'Truck'
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS inventory_stock (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL,
            location_id INTEGER NOT NULL,
            quantity INTEGER DEFAULT 0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS inventory_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER,
            location_id INTEGER,
            transaction_type TEXT,
            quantity INTEGER,
            job_id TEXT,
            invoice_id TEXT,
            note TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Add missing columns if upgrading old table
    existing_cols = [r["name"] for r in cur.execute("PRAGMA table_info(inventory_items)").fetchall()]
    for col, ddl in {
        "part_number": "ALTER TABLE inventory_items ADD COLUMN part_number TEXT",
        "sell_price": "ALTER TABLE inventory_items ADD COLUMN sell_price REAL DEFAULT 0",
    }.items():
        if col not in existing_cols:
            cur.execute(ddl)

    # Default locations
    count = cur.execute("SELECT COUNT(*) AS c FROM inventory_locations").fetchone()["c"]
    if count == 0:
        cur.execute("INSERT INTO inventory_locations (location_name, location_type) VALUES ('Shop', 'Shop')")
        cur.execute("INSERT INTO inventory_locations (location_name, location_type) VALUES ('Stephen Truck', 'Truck')")

    conn.commit()
    conn.close()

@app.route("/inventory")
def inventory():
    init_inventory_v2()
    conn = inventory_conn()
    cur = conn.cursor()

    items = cur.execute("""
        SELECT i.*,
        COALESCE(SUM(s.quantity),0) AS total_qty,
        CASE WHEN COALESCE(SUM(s.quantity),0) <= i.min_quantity THEN 1 ELSE 0 END AS low_stock
        FROM inventory_items i
        LEFT JOIN inventory_stock s ON s.item_id = i.id
        GROUP BY i.id
        ORDER BY i.category, i.part_name
    """).fetchall()

    locations = cur.execute("SELECT * FROM inventory_locations ORDER BY location_name").fetchall()
    conn.close()
    return render_template("inventory.html", items=items, locations=locations)

@app.route("/inventory/add", methods=["POST"])
def inventory_add():
    init_inventory_v2()
    conn = inventory_conn()
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO inventory_items
        (category, part_name, part_number, description, unit_cost, sell_price, min_quantity, supplier, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        request.form.get("category",""),
        request.form.get("part_name",""),
        request.form.get("part_number",""),
        request.form.get("description",""),
        float(request.form.get("unit_cost") or 0),
        float(request.form.get("sell_price") or 0),
        int(request.form.get("min_quantity") or 0),
        request.form.get("supplier",""),
        request.form.get("notes",""),
    ))
    item_id = cur.lastrowid

    for loc in cur.execute("SELECT id FROM inventory_locations").fetchall():
        qty = int(request.form.get(f"qty_{loc['id']}") or 0)
        cur.execute("INSERT INTO inventory_stock (item_id, location_id, quantity) VALUES (?, ?, ?)",
                    (item_id, loc["id"], qty))

    conn.commit()
    conn.close()
    return redirect("/inventory")

@app.route("/inventory/locations", methods=["POST"])
def inventory_add_location():
    init_inventory_v2()
    conn = inventory_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO inventory_locations (location_name, location_type) VALUES (?, ?)",
                (request.form.get("location_name",""), request.form.get("location_type","Truck")))
    conn.commit()
    conn.close()
    return redirect("/inventory")

@app.route("/inventory/<int:item_id>/edit", methods=["GET", "POST"])
def inventory_edit(item_id):
    init_inventory_v2()
    conn = inventory_conn()
    cur = conn.cursor()

    if request.method == "POST":
        cur.execute("""
            UPDATE inventory_items
            SET category=?, part_name=?, part_number=?, description=?, unit_cost=?, sell_price=?, min_quantity=?, supplier=?, notes=?
            WHERE id=?
        """, (
            request.form.get("category",""),
            request.form.get("part_name",""),
            request.form.get("part_number",""),
            request.form.get("description",""),
            float(request.form.get("unit_cost") or 0),
            float(request.form.get("sell_price") or 0),
            int(request.form.get("min_quantity") or 0),
            request.form.get("supplier",""),
            request.form.get("notes",""),
            item_id
        ))

        for loc in cur.execute("SELECT id FROM inventory_locations").fetchall():
            qty = int(request.form.get(f"qty_{loc['id']}") or 0)
            existing = cur.execute("SELECT id FROM inventory_stock WHERE item_id=? AND location_id=?",
                                   (item_id, loc["id"])).fetchone()
            if existing:
                cur.execute("UPDATE inventory_stock SET quantity=? WHERE id=?", (qty, existing["id"]))
            else:
                cur.execute("INSERT INTO inventory_stock (item_id, location_id, quantity) VALUES (?, ?, ?)",
                            (item_id, loc["id"], qty))

        conn.commit()
        conn.close()
        return redirect("/inventory")

    item = cur.execute("SELECT * FROM inventory_items WHERE id=?", (item_id,)).fetchone()
    locations = cur.execute("""
        SELECT l.*, COALESCE(s.quantity,0) AS quantity
        FROM inventory_locations l
        LEFT JOIN inventory_stock s ON s.location_id = l.id AND s.item_id = ?
        ORDER BY l.location_name
    """, (item_id,)).fetchall()

    conn.close()
    return render_template("inventory_edit.html", item=item, locations=locations)

@app.route("/inventory/<int:item_id>/use", methods=["POST"])
def inventory_use(item_id):
    init_inventory_v2()
    conn = inventory_conn()
    cur = conn.cursor()

    location_id = int(request.form.get("location_id"))
    qty = int(request.form.get("quantity") or 1)
    job_id = request.form.get("job_id","")
    invoice_id = request.form.get("invoice_id","")
    note = request.form.get("note","")

    existing = cur.execute("SELECT id, quantity FROM inventory_stock WHERE item_id=? AND location_id=?",
                           (item_id, location_id)).fetchone()

    if existing:
        new_qty = max(0, existing["quantity"] - qty)
        cur.execute("UPDATE inventory_stock SET quantity=? WHERE id=?", (new_qty, existing["id"]))

    cur.execute("""
        INSERT INTO inventory_transactions
        (item_id, location_id, transaction_type, quantity, job_id, invoice_id, note)
        VALUES (?, ?, 'USED', ?, ?, ?, ?)
    """, (item_id, location_id, qty, job_id, invoice_id, note))

    conn.commit()
    conn.close()
    return redirect("/inventory")

@app.route("/inventory/<int:item_id>/delete", methods=["POST"])
def inventory_delete(item_id):
    init_inventory_v2()
    conn = inventory_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM inventory_transactions WHERE item_id=?", (item_id,))
    cur.execute("DELETE FROM inventory_stock WHERE item_id=?", (item_id,))
    cur.execute("DELETE FROM inventory_items WHERE id=?", (item_id,))
    conn.commit()
    conn.close()
    return redirect("/inventory")

@app.route("/inventory/report/order-needed")
def inventory_order_needed():
    init_inventory_v2()
    conn = inventory_conn()
    cur = conn.cursor()
    items = cur.execute("""
        SELECT i.*, COALESCE(SUM(s.quantity),0) AS total_qty
        FROM inventory_items i
        LEFT JOIN inventory_stock s ON s.item_id = i.id
        GROUP BY i.id
        HAVING total_qty <= i.min_quantity
        ORDER BY i.category, i.part_name
    """).fetchall()
    conn.close()
    return render_template("inventory_order_needed.html", items=items)






# =========================
# TOUCAN NOTIFICATIONS
# =========================

def send_toucan_notification(subject, body):
    smtp_server = os.environ.get("TOUCAN_SMTP_SERVER") or os.environ.get("SMTP_SERVER", "")
    smtp_port = int(os.environ.get("TOUCAN_SMTP_PORT") or os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("TOUCAN_SMTP_USER") or os.environ.get("SMTP_USERNAME", "")
    smtp_password = os.environ.get("TOUCAN_SMTP_PASSWORD") or os.environ.get("SMTP_PASSWORD", "")
    notify_email = os.environ.get("TOUCAN_NOTIFY_EMAIL", "")
    notify_sms = os.environ.get("TOUCAN_NOTIFY_SMS", "")

    if not smtp_server or not smtp_user or not smtp_password:
        print("Toucan notification skipped: SMTP settings missing.")
        return

    recipients = []
    if notify_email:
        recipients.append(notify_email)
    if notify_sms:
        recipients.append(notify_sms)

    if not recipients:
        print("Toucan notification skipped: no recipients.")
        return

    msg = EmailMessage()
    msg["From"] = smtp_user
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
        print("Toucan notification sent.")
    except Exception as e:
        print("Toucan notification failed:", e)






def tracking_link_for(number):
    n = (number or "").strip()
    if not n:
        return ""

    upper = n.upper()

    if upper.startswith("1Z"):
        return "https://www.ups.com/track?tracknum=" + n

    if len(n) in [12, 15, 20, 22] and n.isdigit():
        return "https://www.fedex.com/fedextrack/?trknbr=" + n

    if len(n) >= 20 and n.isdigit():
        return "https://tools.usps.com/go/TrackConfirmAction?tLabels=" + n

    return "https://www.google.com/search?q=track+" + n

def send_customer_email(to_email, subject, body):
    if not to_email:
        return

    smtp_server = os.environ.get("TOUCAN_SMTP_SERVER") or os.environ.get("SMTP_SERVER", "")
    smtp_port = int(os.environ.get("TOUCAN_SMTP_PORT") or os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("TOUCAN_SMTP_USER") or os.environ.get("SMTP_USERNAME", "")
    smtp_password = os.environ.get("TOUCAN_SMTP_PASSWORD") or os.environ.get("SMTP_PASSWORD", "")

    if not smtp_server or not smtp_user or not smtp_password:
        print("Customer email skipped: SMTP settings missing.")
        return

    msg = EmailMessage()
    msg["From"] = smtp_user
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
        print("Customer email sent:", to_email)
    except Exception as e:
        print("Customer email failed:", e)

# =========================
# TOUCAN HVAC PUBLIC WEBSITE
# =========================

def public_db_path():
    candidates = [
        Path("instance/hvac.db"),
        Path("instance/app.db"),
        Path("hvac.db"),
        Path("app.db"),
    ]
    for c in candidates:
        if c.exists():
            return c
    return Path("instance/hvac.db")


def upgrade_filter_order_workflow():
    conn = sqlite3.connect(public_db_path())
    cur = conn.cursor()

    cols = [row[1] for row in cur.execute("PRAGMA table_info(public_filter_orders)").fetchall()]

    def add_col(name, sql):
        if name not in cols:
            cur.execute(sql)

    add_col("payment_status", "ALTER TABLE public_filter_orders ADD COLUMN payment_status TEXT DEFAULT 'Unpaid'")
    add_col("fulfillment_status", "ALTER TABLE public_filter_orders ADD COLUMN fulfillment_status TEXT DEFAULT 'New'")
    add_col("supplier", "ALTER TABLE public_filter_orders ADD COLUMN supplier TEXT DEFAULT 'Glasfloss'")
    add_col("tracking_number", "ALTER TABLE public_filter_orders ADD COLUMN tracking_number TEXT")
    add_col("ordered_at", "ALTER TABLE public_filter_orders ADD COLUMN ordered_at TEXT")
    add_col("shipped_at", "ALTER TABLE public_filter_orders ADD COLUMN shipped_at TEXT")
    add_col("delivered_at", "ALTER TABLE public_filter_orders ADD COLUMN delivered_at TEXT")
    add_col("completed_at", "ALTER TABLE public_filter_orders ADD COLUMN completed_at TEXT")
    add_col("updated_at", "ALTER TABLE public_filter_orders ADD COLUMN updated_at TEXT")

    conn.commit()
    conn.close()


def init_public_tables():
    db = public_db_path()
    db.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(db)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS public_service_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            phone TEXT,
            email TEXT,
            address TEXT,
            problem TEXT,
            preferred_time TEXT,
            status TEXT DEFAULT 'New',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS public_filter_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            phone TEXT,
            email TEXT,
            address TEXT,
            filter_size TEXT,
            quantity INTEGER DEFAULT 1,
            frequency TEXT,
            notes TEXT,
            status TEXT DEFAULT 'New',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()

@app.route("/public")
def public_home():
    return render_template("public_home.html")


def validate_public_submission(form):

    if form.get("company_website", "").strip():
        return "Invalid submission."

    import re

    name = form.get("name", "").strip()
    phone = form.get("phone", "").strip()
    email = form.get("email", "").strip()

    if not name or len(name) > 150:
        return "Please enter a valid name."

    if re.search(r"https?://|www\\.", name, re.I):
        return "Links are not allowed in the name field."

    if not re.fullmatch(r"[0-9+(). -]+", phone):
        return "Please enter a valid phone number."

    digits = re.sub(r"[^0-9]", "", phone)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]

    if len(digits) != 10:
        return "Please enter a 10-digit phone number."

    if email:
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            return "Please enter a valid email address."

        if email.rsplit("@", 1)[-1].lower() in {
            "merepost.com", "fextemp.com", "tempmail.plus"
        }:
            return "Please use a permanent email address."

    for key in form:
        value = form.get(key, "")
        if len(value) > 5000:
            return "A form field exceeds the allowed length."
        if "myxa.cc" in value.lower():
            return "Invalid submission."

    return None


@app.route("/request-service", methods=["GET", "POST"])
def public_request_service():
    init_public_tables()

    if request.method == "POST":
        error = validate_public_submission(request.form)
        if error:
            app.logger.warning("Public form rejected: %s", error)
            record_event("service_request", "rejected", details=error)
            return error, 400

        if not request.form.get("problem", "").strip():
            record_event("service_request", "rejected", details="Please describe your HVAC problem.")
            return "Please describe your HVAC problem.", 400

        verified, reason = verify_turnstile(
            request.form.get("cf-turnstile-response", ""),
            "service_request"
        )

        if not verified:
            record_event("service_request", "rejected", details=reason)
            status = 503 if reason in (
                "Verification service unavailable",
                "Turnstile configuration unavailable"
            ) else 400
            return render_template(
                "public_request_service.html",
                turnstile_site_key=turnstile_site_key(),
                verification_error=True,
                submitted=request.form
            ), status

        conn = sqlite3.connect(public_db_path())
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO public_service_requests
            (name, phone, email, address, problem, preferred_time)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            request.form.get("name", ""),
            request.form.get("phone", ""),
            request.form.get("email", ""),
            request.form.get("address", ""),
            request.form.get("problem", ""),
            request.form.get("preferred_time", "")
        ))
        conn.commit()
        conn.close()

        record_event("service_request", "accepted")

        send_toucan_notification(
            "New Toucan HVAC Service Request",
            f"""New service request from Toucan HVAC website.

Name: {request.form.get('name', '')}
Phone: {request.form.get('phone', '')}
Email: {request.form.get('email', '')}
Address: {request.form.get('address', '')}
Preferred Time: {request.form.get('preferred_time', '')}

Problem:
{request.form.get('problem', '')}
"""
        )

        return render_template("public_thank_you.html", message="Your service request has been sent to Toucan HVAC.")

    return render_template("public_request_service.html", turnstile_site_key=turnstile_site_key())

@app.route("/order-filters", methods=["GET", "POST"])
def public_order_filters():
    init_public_tables()
    upgrade_filter_order_workflow()

    if request.method == "POST":
        error = validate_public_submission(request.form)
        if error:
            app.logger.warning("Public form rejected: %s", error)
            record_event("filter_order", "rejected", details=error)
            return error, 400

        if not request.form.get("filter_size", "").strip():
            record_event("filter_order", "rejected", details="Please enter your filter size.")
            return "Please enter your filter size.", 400

        name = request.form.get("name", "")
        phone = request.form.get("phone", "")
        email = request.form.get("email", "")
        address = request.form.get("address", "")
        filter_size = request.form.get("filter_size", "")
        try:
            quantity = int(request.form.get("quantity") or 1)
        except (ValueError, TypeError):
            record_event("filter_order", "rejected", details="Please enter a valid filter quantity.")
            return "Please enter a valid filter quantity.", 400

        if not 1 <= quantity <= 100:
            record_event("filter_order", "rejected", details="Please enter a quantity between 1 and 100.")
            return "Please enter a quantity between 1 and 100.", 400
        frequency = request.form.get("frequency", "")
        notes = request.form.get("notes", "")

        verified, reason = verify_turnstile(
            request.form.get("cf-turnstile-response", ""),
            "filter_order"
        )

        if not verified:
            record_event("filter_order", "rejected", details=reason)
            status = 503 if reason in (
                "Verification service unavailable",
                "Turnstile configuration unavailable"
            ) else 400
            return render_template(
                "public_order_filters.html",
                turnstile_site_key=turnstile_site_key(),
                verification_error=True,
                submitted=request.form
            ), status

        conn = sqlite3.connect(public_db_path())
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO public_filter_orders
            (name, phone, email, address, filter_size, quantity, frequency, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (name, phone, email, address, filter_size, quantity, frequency, notes))
        order_id = cur.lastrowid
        conn.commit()
        conn.close()

        record_event("filter_order", "accepted")

        send_toucan_notification(
            "New Toucan HVAC Filter Order Started",
            f"""New filter order started from Toucan HVAC website.

Order ID: {order_id}
Name: {name}
Phone: {phone}
Email: {email}
Address: {address}

Filter Size: {filter_size}
Quantity: {quantity}
Frequency: {frequency}

Notes:
{notes}
"""
        )

        stripe.api_key = os.environ.get("STRIPE_SECRET_KEY", "")
        if True:  # Stripe checkout temporarily disabled
            return render_template("public_thank_you.html", message="Your filter order has been received. Toucan HVAC will contact you to arrange payment.")

        unit_amount = int(os.environ.get("FILTER_PRICE_CENTS", "1200"))
        domain = os.environ.get("PUBLIC_SITE_URL", "https://toucanhvac.com")

        try:
            checkout_session = stripe.checkout.Session.create(
                mode="payment",
                customer_email=email or None,
                line_items=[{
                    "price_data": {
                        "currency": "usd",
                        "product_data": {
                            "name": f"Toucan HVAC Filter {filter_size}",
                            "description": f"Quantity: {quantity} | Frequency: {frequency}"
                        },
                        "unit_amount": unit_amount,
                    },
                    "quantity": quantity,
                }],
                metadata={
                    "order_id": str(order_id),
                    "filter_size": filter_size,
                    "customer_name": name,
                    "phone": phone,
                    "address": address,
                    "frequency": frequency,
                },
                success_url=domain + "/filter-payment-success?order_id=" + str(order_id),
                cancel_url=domain + "/order-filters?cancelled=1",
            )
            return redirect(checkout_session.url, code=303)
        except Exception as e:
            return "Stripe checkout failed: " + str(e), 500

    return render_template("public_order_filters.html", turnstile_site_key=turnstile_site_key())



@app.route("/filter-payment-success")
def filter_payment_success():
    return "Online payment confirmation is temporarily unavailable.", 503
    order_id = request.args.get("order_id", "")

    try:
        upgrade_filter_order_workflow()
        conn = sqlite3.connect(public_db_path())
        cur = conn.cursor()
        cur.execute("""
            UPDATE public_filter_orders
            SET payment_status='Paid',
                fulfillment_status='Paid',
                updated_at=CURRENT_TIMESTAMP
            WHERE id=?
        """, (order_id,))
        conn.commit()
        conn.close()
    except Exception as e:
        print("Filter paid update failed:", e)

    send_toucan_notification(
        "Toucan HVAC Filter Payment Completed",
        f"Filter payment completed. Order ID: {order_id}"
    )
    return render_template("public_thank_you.html", message="Payment received. Your filter order has been submitted to Toucan HVAC.")



@app.route("/filter-orders/<int:order_id>/status", methods=["POST"])
@login_required
def update_filter_order_status(order_id):
    upgrade_filter_order_workflow()

    status = request.form.get("fulfillment_status", "New")
    tracking = request.form.get("tracking_number", "").strip()
    supplier = request.form.get("supplier", "Glasfloss").strip() or "Glasfloss"

    allowed = ["New", "Paid", "Ordered", "Shipped", "Delivered", "Completed", "Cancelled"]
    if status not in allowed:
        status = "New"

    timestamp_field = ""
    if status == "Ordered":
        timestamp_field = ", ordered_at=CURRENT_TIMESTAMP"
    elif status == "Shipped":
        timestamp_field = ", shipped_at=CURRENT_TIMESTAMP"
    elif status == "Delivered":
        timestamp_field = ", delivered_at=CURRENT_TIMESTAMP"
    elif status == "Completed":
        timestamp_field = ", completed_at=CURRENT_TIMESTAMP"

    conn = sqlite3.connect(public_db_path())
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute(f"""
        UPDATE public_filter_orders
        SET fulfillment_status=?,
            supplier=?,
            tracking_number=?,
            updated_at=CURRENT_TIMESTAMP
            {timestamp_field}
        WHERE id=?
    """, (status, supplier, tracking, order_id))

    order = cur.execute("SELECT * FROM public_filter_orders WHERE id=?", (order_id,)).fetchone()
    conn.commit()
    conn.close()

    if order and order["email"]:
        customer_name = order["name"] or "there"
        filter_size = order["filter_size"] or "your filter"
        qty = order["quantity"] or 1

        if status == "Ordered":
            send_customer_email(
                order["email"],
                "Your Toucan HVAC filter order has been ordered",
                f"""Hello {customer_name},

Your Toucan HVAC filter order has been placed with our supplier.

Filter Size: {filter_size}
Quantity: {qty}
Supplier: {supplier}

We will update you when it ships.

Thank you,
Toucan HVAC"""
            )

        elif status == "Shipped":
            send_customer_email(
                order["email"],
                "Your Toucan HVAC filter order has shipped",
                f"""Hello {customer_name},

Your Toucan HVAC filter order has shipped.

Filter Size: {filter_size}
Quantity: {qty}
Tracking Number: {tracking or "Not provided yet"}
Tracking Link: {tracking_link_for(tracking) if tracking else "Not provided yet"}

Thank you,
Toucan HVAC"""
            )

        elif status == "Delivered":
            send_customer_email(
                order["email"],
                "Your Toucan HVAC filter order has been delivered",
                f"""Hello {customer_name},

Your Toucan HVAC filter order has been marked delivered.

Thank you for choosing Toucan HVAC.

Toucan HVAC"""
            )

        elif status == "Completed":
            send_customer_email(
                order["email"],
                "Your Toucan HVAC filter order is complete",
                f"""Hello {customer_name},

Your Toucan HVAC filter order is complete.

Thank you for your business.

Toucan HVAC"""
            )

    flash("Filter order updated.")
    return redirect("/service-requests")

@app.route("/service-requests")
def service_requests():
    init_public_tables()
    upgrade_filter_order_workflow()
    conn = sqlite3.connect(public_db_path())
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    requests_list = cur.execute("""
        SELECT * FROM public_service_requests
        ORDER BY created_at DESC
    """).fetchall()

    filter_orders = cur.execute("""
        SELECT * FROM public_filter_orders
        ORDER BY created_at DESC
    """).fetchall()

    conn.close()
    return render_template("service_requests.html", requests_list=requests_list, filter_orders=filter_orders)






# =========================
@app.route("/setup-admin-now")
def setup_admin_now():
    return "Not found", 404





# =========================
@app.route("/emergency-login-now")
def emergency_login_now():
    return "Not found", 404




# =========================
# ADMIN USER MANAGEMENT
# =========================
@app.route("/admin/users", methods=["GET", "POST"])
@login_required
def admin_users():
    user = current_user()
    if not user or user.role != "admin":
        return "Unauthorized", 403

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        name = request.form.get("name", "").strip() or email
        password = request.form.get("password", "")
        role = request.form.get("role", "tech")

        if email and password:
            existing = User.query.filter_by(email=email).first()
            if existing:
                existing.name = name
                existing.role = role
                existing.set_password(password)
                flash("User updated and password reset.")
            else:
                new_user = User(name=name, email=email, role=role)
                new_user.set_password(password)
                db.session.add(new_user)
                flash("New user created.")
            db.session.commit()

        return redirect("/admin/users")

    users = User.query.order_by(User.email.asc()).all()
    return render_template("admin_users.html", users=users, user=user)




# =========================
# FORCE ADMIN USER ON STARTUP
# =========================
_admin_bootstrap_done = False

@app.before_request
def force_admin_user_once():
    return None




# =========================
# CALENDAR QUICK NOTES / TASKS
# =========================
def init_calendar_notes_table():
    conn = sqlite3.connect("instance/hvac.db")
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS calendar_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            note_date TEXT NOT NULL,
            title TEXT NOT NULL,
            note_type TEXT DEFAULT 'quick',
            details TEXT,
            private_note INTEGER DEFAULT 0,
            completed INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()

@app.route("/calendar/notes/add", methods=["POST"])
@login_required
def add_calendar_note():
    init_calendar_notes_table()

    note_date = request.form.get("note_date", "").strip()
    title = request.form.get("title", "").strip()
    note_type = request.form.get("note_type", "quick").strip()
    details = request.form.get("details", "").strip()
    private_note = 1 if request.form.get("private_note") else 0

    if not note_date or not title:
        flash("Date and title are required.")
        return redirect("/calendar")

    conn = sqlite3.connect("instance/hvac.db")
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO calendar_notes (note_date, title, note_type, details, private_note)
        VALUES (?, ?, ?, ?, ?)
    """, (note_date, title, note_type, details, private_note))
    conn.commit()
    conn.close()

    flash("Calendar note added.")
    y, m, d = note_date.split("-")
    return redirect(f"/calendar?month={int(m)}&year={int(y)}")




@app.route("/calendar/notes/<int:note_id>/done", methods=["POST"])
@login_required
def complete_calendar_note(note_id):
    init_calendar_notes_table()
    conn = sqlite3.connect("instance/hvac.db")
    cur = conn.cursor()
    cur.execute("UPDATE calendar_notes SET completed = 1 WHERE id = ?", (note_id,))
    conn.commit()
    conn.close()
    flash("Calendar note completed.")
    return redirect(request.referrer or "/calendar")




@app.route("/stripe-test")
@login_required
def stripe_test():
    stripe.api_key = os.environ.get("STRIPE_SECRET_KEY", "")
    if not stripe.api_key:
        return "STRIPE_SECRET_KEY missing.", 500

    try:
        account = stripe.Account.retrieve()
        return "Stripe connection works. Account ID: " + account.id
    except Exception as e:
        return "Stripe connection failed: " + str(e), 500




@app.route("/filter-subscriptions")
@login_required
def filter_subscriptions():
    init_public_tables()
    upgrade_filter_order_workflow()

    conn = sqlite3.connect(public_db_path())
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    rows = cur.execute("""
        SELECT *
        FROM public_filter_orders
        WHERE lower(frequency) NOT LIKE '%one%'
        AND frequency IS NOT NULL
        AND trim(frequency) != ''
        ORDER BY created_at DESC
    """).fetchall()

    conn.close()

    from datetime import datetime, timedelta

    enriched = []
    for r in rows:
        created = r["created_at"] or ""
        try:
            base = datetime.strptime(created[:10], "%Y-%m-%d")
        except Exception:
            base = datetime.today()

        freq = (r["frequency"] or "").lower()
        days = 90
        if "month" in freq and "2" not in freq and "3" not in freq and "6" not in freq:
            days = 30
        elif "2" in freq:
            days = 60
        elif "3" in freq:
            days = 90
        elif "6" in freq:
            days = 180

        next_due = base + timedelta(days=days)

        today = datetime.today()
        days_until = (next_due - today).days

        item = dict(r)
        item["next_due"] = next_due.strftime("%Y-%m-%d")
        item["days_until_due"] = days_until

        if days_until < 0:
            item["due_status"] = "Overdue"
        elif days_until == 0:
            item["due_status"] = "Due Today"
        elif days_until <= 7:
            item["due_status"] = "Due This Week"
        elif days_until <= 30:
            item["due_status"] = "Due This Month"
        else:
            item["due_status"] = "Future"

        enriched.append(item)

    return render_template(
        "filter_subscriptions.html",
        subscriptions=enriched,
        user=current_user()
    )




@app.route("/filter-subscriptions/<int:order_id>/renew", methods=["POST"])
@login_required
def create_filter_renewal_order(order_id):
    init_public_tables()
    upgrade_filter_order_workflow()

    conn = sqlite3.connect(public_db_path())
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    original = cur.execute("SELECT * FROM public_filter_orders WHERE id=?", (order_id,)).fetchone()
    if not original:
        conn.close()
        flash("Original subscription not found.")
        return redirect("/filter-subscriptions")

    cur.execute("""
        INSERT INTO public_filter_orders
        (name, phone, email, address, filter_size, quantity, frequency, notes,
         payment_status, fulfillment_status, supplier, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
    """, (
        original["name"],
        original["phone"],
        original["email"],
        original["address"],
        original["filter_size"],
        original["quantity"],
        original["frequency"],
        "Renewal order created from subscription #" + str(order_id),
        "Unpaid",
        "New",
        original["supplier"] or "Glasfloss"
    ))

    conn.commit()
    conn.close()

    flash("Renewal filter order created.")
    return redirect("/service-requests")




@app.route("/filter-orders/<int:order_id>/pay")
@login_required
def filter_order_pay(order_id):
    upgrade_filter_order_workflow()

    conn = sqlite3.connect(public_db_path())
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    order = cur.execute("SELECT * FROM public_filter_orders WHERE id=?", (order_id,)).fetchone()
    conn.close()

    if not order:
        return "Order not found", 404

    stripe.api_key = os.environ.get("STRIPE_SECRET_KEY", "")
    if not stripe.api_key:
        return "Stripe is not configured.", 500

    unit_amount = int(os.environ.get("FILTER_PRICE_CENTS", "1200"))
    domain = os.environ.get("PUBLIC_SITE_URL", "https://toucanhvac.com")

    checkout_session = stripe.checkout.Session.create(
        mode="payment",
        customer_email=order["email"] or None,
        line_items=[{
            "price_data": {
                "currency": "usd",
                "product_data": {
                    "name": f"Toucan HVAC Filter {order['filter_size']}",
                    "description": f"Quantity: {order['quantity']} | Frequency: {order['frequency']}"
                },
                "unit_amount": unit_amount,
            },
            "quantity": int(order["quantity"] or 1),
        }],
        metadata={
            "order_id": str(order_id),
            "filter_size": order["filter_size"] or "",
            "customer_name": order["name"] or "",
            "phone": order["phone"] or "",
            "address": order["address"] or "",
            "frequency": order["frequency"] or "",
        },
        success_url=domain + "/filter-payment-success?order_id=" + str(order_id),
        cancel_url=domain + "/service-requests",
    )

    return redirect(checkout_session.url, code=303)




@app.route("/filter-orders/<int:order_id>/email-payment", methods=["POST"])
@login_required
def email_filter_payment_link(order_id):
    upgrade_filter_order_workflow()

    conn = sqlite3.connect(public_db_path())
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    order = cur.execute("SELECT * FROM public_filter_orders WHERE id=?", (order_id,)).fetchone()
    conn.close()

    if not order:
        return "Order not found", 404

    stripe.api_key = os.environ.get("STRIPE_SECRET_KEY", "")
    if not stripe.api_key:
        flash("Stripe is not configured.")
        return redirect("/service-requests")

    unit_amount = int(os.environ.get("FILTER_PRICE_CENTS", "1200"))
    domain = os.environ.get("PUBLIC_SITE_URL", "https://toucanhvac.com")

    checkout_session = stripe.checkout.Session.create(
        mode="payment",
        customer_email=order["email"] or None,
        line_items=[{
            "price_data": {
                "currency": "usd",
                "product_data": {
                    "name": f"Toucan HVAC Filter {order['filter_size']}",
                    "description": f"Quantity: {order['quantity']} | Frequency: {order['frequency']}"
                },
                "unit_amount": unit_amount,
            },
            "quantity": int(order["quantity"] or 1),
        }],
        metadata={"order_id": str(order_id)},
        success_url=domain + "/filter-payment-success?order_id=" + str(order_id),
        cancel_url=domain + "/order-filters",
    )

    send_customer_email(
        order["email"],
        "Payment link for your Toucan HVAC filter order",
        f"""Hello {order['name'] or 'there'},

Here is your secure payment link for your Toucan HVAC filter order:

{checkout_session.url}

Filter Size: {order['filter_size']}
Quantity: {order['quantity']}

Thank you,
Toucan HVAC"""
    )

    flash("Payment link emailed to customer.")
    return redirect("/service-requests")




# ============================================================
# TOUCAN MONITOR INFRASTRUCTURE UPGRADE
# ============================================================

import sqlite3
from pathlib import Path
from flask import request, jsonify, render_template

def toucan_monitor_db_path():
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "sqlite:///hvac.db")
    if uri.startswith("sqlite:///"):
        raw = uri.replace("sqlite:///", "", 1)
        return raw if raw.startswith("/") else str(Path(raw))
    return "hvac.db"

def toucan_monitor_conn():
    conn = sqlite3.connect(toucan_monitor_db_path())
    conn.row_factory = sqlite3.Row
    return conn

def toucan_monitor_ensure():
    conn = toucan_monitor_conn()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS toucan_monitor_devices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_uid TEXT UNIQUE NOT NULL,
        device_name TEXT,
        customer_id INTEGER,
        property_id INTEGER,
        equipment_id INTEGER,
        location_name TEXT,
        install_status TEXT DEFAULT 'Testing',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS toucan_monitor_readings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_uid TEXT NOT NULL,
        supply_temp REAL,
        return_temp REAL,
        delta_t REAL,
        box_temp REAL,
        humidity REAL,
        barometric_pressure REAL,
        wifi_rssi REAL,
        system_running INTEGER DEFAULT 0,
        health_status TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS toucan_monitor_alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_uid TEXT NOT NULL,
        alert_level TEXT,
        alert_title TEXT,
        alert_message TEXT,
        is_resolved INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    conn.commit()
    conn.close()

def toucan_monitor_health(delta_t, running=True):
    if delta_t is None:
        return "Unknown"
    if not running:
        return "Standby"
    if 16 <= delta_t <= 24:
        return "Healthy"
    if 12 <= delta_t < 16:
        return "Watch"
    if delta_t < 12:
        return "Service Recommended"
    return "Check System"

def toucan_monitor_alerts_for_reading(device_uid, delta_t, humidity):
    conn = toucan_monitor_conn()

    if delta_t is not None and delta_t < 12:
        conn.execute("""
            INSERT INTO toucan_monitor_alerts
            (device_uid, alert_level, alert_title, alert_message)
            VALUES (?, ?, ?, ?)
        """, (
            device_uid,
            "red",
            "Low Delta-T",
            f"Delta-T is {delta_t:.1f}°. System may need service."
        ))

    if humidity is not None and humidity >= 70:
        conn.execute("""
            INSERT INTO toucan_monitor_alerts
            (device_uid, alert_level, alert_title, alert_message)
            VALUES (?, ?, ?, ?)
        """, (
            device_uid,
            "yellow",
            "High Humidity",
            f"Indoor humidity is {humidity:.0f}%. Comfort or drainage issue possible."
        ))

    conn.commit()
    conn.close()

toucan_monitor_ensure()

@app.route("/api/monitoring/upload", methods=["POST"])
def api_toucan_monitor_upload():
    toucan_monitor_ensure()

    data = request.get_json(silent=True) or {}

    device_uid = data.get("device_uid") or "toucan-test-001"
    device_name = data.get("device_name") or "Toucan Test Monitor"

    supply = data.get("supply_temp")
    ret = data.get("return_temp")
    humidity = data.get("humidity")
    box_temp = data.get("box_temp")
    baro = data.get("barometric_pressure")
    wifi_rssi = data.get("wifi_rssi")
    running = 1 if data.get("system_running") in [True, 1, "1", "true", "True"] else 0

    delta_t = data.get("delta_t")

    try:
        if delta_t is None and supply is not None and ret is not None:
            delta_t = round(float(ret) - float(supply), 1)
    except Exception:
        delta_t = None

    try:
        health = toucan_monitor_health(float(delta_t) if delta_t is not None else None, running)
    except Exception:
        health = "Unknown"

    conn = toucan_monitor_conn()

    conn.execute("""
        INSERT OR IGNORE INTO toucan_monitor_devices
        (device_uid, device_name, install_status)
        VALUES (?, ?, ?)
    """, (device_uid, device_name, "Testing"))

    conn.execute("""
        UPDATE toucan_monitor_devices
        SET device_name = ?
        WHERE device_uid = ?
    """, (device_name, device_uid))

    conn.execute("""
        INSERT INTO toucan_monitor_readings
        (device_uid, supply_temp, return_temp, delta_t, box_temp, humidity,
         barometric_pressure, wifi_rssi, system_running, health_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        device_uid,
        supply,
        ret,
        delta_t,
        box_temp,
        humidity,
        baro,
        wifi_rssi,
        running,
        health
    ))

    conn.commit()
    conn.close()

    try:
        toucan_monitor_alerts_for_reading(
            device_uid,
            float(delta_t) if delta_t is not None else None,
            float(humidity) if humidity is not None else None
        )
    except Exception:
        pass

    return jsonify({
        "ok": True,
        "device_uid": device_uid,
        "delta_t": delta_t,
        "health_status": health
    })



def toucan_health_score(latest, is_online=True, alert_count=0):
    score = 0

    # Delta-T: 40 points
    if latest and latest.temp_split is not None and latest.system_running:
        if 16 <= latest.temp_split <= 24:
            score += 40
        elif 12 <= latest.temp_split < 16:
            score += 25
        elif latest.temp_split < 12:
            score += 10
        else:
            score += 20
    elif latest and not latest.system_running:
        score += 30

    # Humidity: 20 points
    if latest and latest.humidity is not None:
        if 40 <= latest.humidity <= 60:
            score += 20
        elif 60 < latest.humidity <= 70:
            score += 15
        else:
            score += 5

    # Alerts: 20 points
    if alert_count == 0:
        score += 20
    elif alert_count <= 2:
        score += 10

    # Connectivity: 20 points
    if is_online:
        score += 20

    return min(score, 100)





@app.route("/monitoring/platform/install")
@login_required
@admin_required
def toucan_monitor_install():
    return redirect(url_for(
        "monitoring_install_wizard",
        uid=request.args.get("uid", "")
    ))


def ensure_monitor_baseline_table():
    try:
        db.create_all()
    except Exception as e:
        print("Baseline table check skipped:", e)


@app.route("/monitoring/platform")
def toucan_monitor_platform():
    from datetime import datetime, timedelta

    ensure_monitor_amp_columns()
    try:
        ensure_monitor_baseline_table()
    except Exception:
        pass

    devices = MonitoringDevice.query.order_by(MonitoringDevice.id.desc()).all()
    device_cards = []
    scores = []

    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    readings_today = SensorReading.query.filter(SensorReading.timestamp >= today_start).count()

    for device in devices:
        latest = SensorReading.query.filter_by(device_id=device.id).order_by(SensorReading.timestamp.desc()).first()
        is_online = bool(device.last_seen and (datetime.utcnow() - device.last_seen) < timedelta(minutes=5))

        alert_count = MonitoringAlert.query.filter_by(device_id=device.id).count()
        health_score = toucan_health_score(latest, is_online, alert_count)
        scores.append(health_score)

        if health_score >= 90:
            health_status = "Healthy"
        elif health_score >= 75:
            health_status = "Watch"
        else:
            health_status = "Service Recommended"

        prop = Property.query.get(device.property_id) if device.property_id else None
        equip = Equipment.query.get(device.equipment_id) if device.equipment_id else None

        baseline = None
        try:
            baseline = MonitorBaseline.query.filter_by(device_id=device.id).first()
        except Exception:
            baseline = None

        device_cards.append({
            "device": device,
            "latest": latest,
            "is_online": is_online,
            "health_status": health_status,
            "health_score": health_score,
            "alert_count": alert_count,
            "property": prop,
            "equipment": equip,
            "baseline": baseline
        })

    alerts = MonitoringAlert.query.order_by(MonitoringAlert.id.desc()).limit(25).all()
    recent_readings = SensorReading.query.order_by(SensorReading.timestamp.desc()).limit(8).all()

    avg_score = round(sum(scores) / len(scores)) if scores else 0
    online_count = sum(1 for c in device_cards if c["is_online"])
    offline_count = len(device_cards) - online_count

    activity = []
    for r in recent_readings:
        dev = MonitoringDevice.query.get(r.device_id)
        activity.append({
            "time": r.timestamp,
            "title": "Reading uploaded",
            "message": f"{dev.device_name if dev else 'Monitor'} reported Delta-T {r.temp_split:.1f}°" if r.temp_split is not None else "Monitor uploaded data"
        })

    for a in alerts[:5]:
        dev = MonitoringDevice.query.get(a.device_id)
        activity.append({
            "time": getattr(a, "created_at", None),
            "title": "Alert created",
            "message": f"{dev.device_name if dev else 'Monitor'}: {a.message}"
        })

    return render_template(
        "toucan_monitor_platform.html",
        device_cards=device_cards,
        alerts=alerts,
        activity=activity[:10],
        avg_score=avg_score,
        online_count=online_count,
        offline_count=offline_count,
        readings_today=readings_today
    )


@app.route("/monitoring/platform/device/<device_uid>/baseline", methods=["POST"])
def toucan_monitor_create_baseline(device_uid):
    ensure_monitor_amp_columns()
    ensure_monitor_baseline_table()

    device = MonitoringDevice.query.filter_by(device_uid=device_uid).first_or_404()

    readings = SensorReading.query.filter_by(device_id=device.id).order_by(SensorReading.timestamp.desc()).limit(50).all()

    if not readings:
        return redirect(f"/monitoring/platform/device/{device_uid}")

    def avg(values):
        vals = [v for v in values if v is not None]
        return sum(vals) / len(vals) if vals else None

    baseline = MonitorBaseline.query.filter_by(device_id=device.id).first()
    if not baseline:
        baseline = MonitorBaseline(device_id=device.id)
        db.session.add(baseline)

    baseline.avg_delta_t = avg([r.temp_split for r in readings])
    baseline.avg_humidity = avg([r.humidity for r in readings])
    baseline.avg_compressor_amps = avg([getattr(r, "compressor_amps", None) for r in readings])
    baseline.avg_blower_amps = avg([getattr(r, "blower_amps", None) for r in readings])
    baseline.avg_vibration_rms = avg([getattr(r, "vibration_rms", None) for r in readings])
    baseline.avg_superheat = avg([getattr(r, "superheat", None) for r in readings])
    baseline.avg_subcooling = avg([getattr(r, "subcooling", None) for r in readings])
    baseline.sample_count = len(readings)
    baseline.established_at = datetime.utcnow()

    db.session.commit()

    return redirect(f"/monitoring/platform/device/{device_uid}")


@app.route("/monitoring/platform/device/<device_uid>")
def toucan_monitor_platform_device(device_uid):
    device = MonitoringDevice.query.filter_by(device_uid=device_uid).first_or_404()

    readings = SensorReading.query.filter_by(device_id=device.id).order_by(SensorReading.timestamp.desc()).limit(100).all()

    alerts = MonitoringAlert.query.filter_by(device_id=device.id).order_by(MonitoringAlert.id.desc()).limit(50).all()

    return render_template(
        "toucan_monitor_device.html",
        device=device,
        readings=readings,
        alerts=alerts
    )



# --- Phone app compatibility routes ---
@app.route("/phone")
@app.route("/mobile")
def phone_app_redirect():
    return redirect(url_for("tech_mobile"))


# Toucan modular administrative dashboard
from modules.system_health.routes import create_blueprint

app.register_blueprint(
    create_blueprint(
        db,
        login_required,
        admin_required,
        current_user
    )
)


# Toucan Photo Manager
from modules.photo_manager.routes import create_photo_blueprint

app.register_blueprint(
    create_photo_blueprint(
        db,
        login_required,
        admin_required,
        current_user
    )
)


# Shared photograph presentation settings
from modules.photo_manager.editing import get_rotation
from sqlalchemy import inspect as sa_inspect


@app.template_global("photo_rotation")
def photo_rotation(category, photo_id):
    if not sa_inspect(db.engine).has_table("photo_edit_settings"):
        return 0

    return get_rotation(db, category, photo_id)


# Toucan Equipment Nameplate Scanner

from modules.equipment_manager.scan_routes import (
    create_scanner_blueprint
)

app.register_blueprint(
    create_scanner_blueprint(
        db,
        login_required,
        admin_required,
        current_user
    )
)


from modules.security_manager.activity import record_event
from modules.security_manager.turnstile import (
    turnstile_site_key, verify_turnstile
)

from modules.security_manager.routes import create_blueprint as create_security_blueprint

app.register_blueprint(
    create_security_blueprint(
        login_required,
        admin_required,
        current_user
    )
)


from modules.search_manager.routes import create_blueprint as create_search_blueprint

app.register_blueprint(
    create_search_blueprint(
        Customer,
        Property,
        Equipment,
        ServiceJob,
        ToucanInvoice,
        login_required,
        admin_required,
        current_user
    )
)


from modules.invoice_manager.routes import create_blueprint as create_invoice_blueprint

app.register_blueprint(
    create_invoice_blueprint(
        db,
        Customer,
        Property,
        ToucanInvoice,
        ToucanInvoiceItem,
        InvoiceRevision,
        login_required,
        admin_required,
        current_user
    )
)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    app.run(host="0.0.0.0", port=port, debug=True)


@app.route("/monitoring/platform/install/wizard", methods=["GET","POST"])
@login_required
@admin_required
def monitoring_install_wizard():
    from flask import abort
    from modules.equipment_manager.lifecycle import (
        filter_equipment,
        get_lifecycle_statuses,
        equipment_status
    )


    if request.method == "POST":
        if not valid_equipment_csrf(request.form.get("csrf_token")):
            abort(403)



        property_id = request.form.get("property_id")
        equipment_id = request.form.get("equipment_id")

        device_uid = request.form.get("device_uid","").strip()
        device_name = request.form.get("device_name","").strip()

        if not device_uid:
            flash("Device UID required.")
            return redirect("/monitoring/platform/install")

        try:
            property_id = int(property_id) if property_id else None
            equipment_id = int(equipment_id) if equipment_id else None
        except (ValueError, TypeError):
            flash("Invalid property or equipment selection.")
            return redirect("/monitoring/platform/install")

        if property_id:
            prop = db.session.get(Property, property_id)

            if prop is None or prop.archived:
                flash("Select an active property.")
                return redirect("/monitoring/platform/install")

        if equipment_id:
            unit = db.session.get(Equipment, equipment_id)

            if unit is None:
                flash("Equipment not found.")
                return redirect("/monitoring/platform/install")

            statuses = get_lifecycle_statuses(db)

            if equipment_status(unit, statuses) != "active":
                flash("Only active equipment can receive a new monitor.")
                return redirect("/monitoring/platform/install")

            if property_id != unit.property_id:
                flash("Equipment does not belong to the selected property.")
                return redirect("/monitoring/platform/install")

        device = MonitoringDevice.query.filter_by(device_uid=device_uid).first()

        if device and (
            device.equipment_id is not None
            or device.property_id is not None
        ):
            if (
                device.equipment_id != equipment_id
                or device.property_id != property_id
            ):
                flash(
                    "This monitor is already assigned. "
                    "Existing monitoring history must be preserved."
                )
                return redirect("/monitoring/platform/install")

        if not device:
            device = MonitoringDevice(
                device_uid=device_uid,
                device_name=device_name or device_uid
            )
            db.session.add(device)

        device.device_name = device_name or device.device_name or device_uid
        device.property_id = int(property_id) if property_id else None
        device.equipment_id = int(equipment_id) if equipment_id else None

        # Preserve existing notes unless new notes are supplied.
        notes = request.form.get("notes", "").strip()

        if notes:
            device.notes = notes

        db.session.commit()

        flash("Monitor linked successfully.")
        return redirect(f"/monitoring/platform/device/{device.device_uid}")

    customers = Customer.query.order_by(Customer.last_name.asc()).all()
    properties = Property.query.order_by(Property.property_name.asc()).all()
    equipment = Equipment.query.order_by(Equipment.id.desc()).all()

    equipment = filter_equipment(db, equipment, "active")

    properties = [
        prop for prop in properties
        if not prop.archived
    ]

    allowed_property_ids = {prop.id for prop in properties}

    equipment = [
        unit for unit in equipment
        if unit.property_id in allowed_property_ids
    ]

    devices = MonitoringDevice.query.order_by(MonitoringDevice.id.desc()).all()
    unassigned_devices = [d for d in devices if not d.property_id and not d.equipment_id]

    return render_template(
        "monitor_install_wizard.html",
        csrf=equipment_csrf_token(),
        customers=customers,
        properties=properties,
        equipment=equipment,
        devices=devices,
        unassigned_devices=unassigned_devices,
        prefill_uid=request.args.get("uid","")
    )




def vip_customer_summary(customer):
    invoice_total = 0
    invoice_count = 0

    try:
        invoices = ToucanInvoice.query.filter_by(customer_id=customer.id).all()
        invoice_count = len(invoices)
        for inv in invoices:
            invoice_total += float(getattr(inv, "total", 0) or getattr(inv, "amount", 0) or 0)
    except Exception:
        pass

    filter_monthly = float(getattr(customer, "filter_monthly_price", 0) or 0)
    filter_annual = filter_monthly * 12 if getattr(customer, "filter_club_member", False) else 0

    years_active = 0
    try:
        if getattr(customer, "customer_since", None):
            years_active = max(0, (datetime.utcnow() - customer.customer_since).days / 365)
    except Exception:
        pass

    score = 0
    score += min(40, invoice_total / 250)
    score += min(20, invoice_count * 2)
    score += 20 if getattr(customer, "filter_club_member", False) else 0
    score += min(20, years_active * 5)

    if score >= 85:
        tier = "VIP"
    elif score >= 60:
        tier = "Strong"
    elif score >= 35:
        tier = "Growing"
    else:
        tier = "New"

    return {
        "invoice_total": invoice_total,
        "invoice_count": invoice_count,
        "filter_monthly": filter_monthly,
        "filter_annual": filter_annual,
        "years_active": years_active,
        "score": int(min(score, 100)),
        "tier": tier
    }



