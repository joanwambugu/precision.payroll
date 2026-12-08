import calendar
import csv
import io
import math
import os
import re
import zipfile
from datetime import datetime
from functools import wraps

from flask import (
    Flask, flash, jsonify, redirect, render_template,
    request, send_file, url_for
)
from flask_login import (
    LoginManager, UserMixin, current_user,
    login_required, login_user, logout_user
)
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from db import get_db

app = Flask(__name__, template_folder="app/templates", static_folder="app/static")
app.config.from_object(Config)
os.makedirs(app.config["PAYSLIP_DIR"], exist_ok=True)

login_manager = LoginManager(app)
login_manager.login_view = "login"


class User(UserMixin):
    def __init__(self, row):
        self.id = row["id"]
        self.staff_no = row["staff_no"]
        self.full_name = row["full_name"]
        self.department = row["department"]
        self.job_title = row["job_title"]
        self.role = row["role"]
        self.must_change_password = bool(row["must_change_password"])
        self.basic_salary = float(row["basic_salary"])
        self.allowances = float(row["allowances"])
        self.leave_balance = int(row["leave_balance"])


@login_manager.user_loader
def load_user(user_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM users WHERE id = %s AND is_active = 1", (user_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return User(row) if row else None


@app.before_request
def enforce_first_login_password_change():
    if not current_user.is_authenticated:
        return
    allowed = {"change_password", "logout", "static"}
    if current_user.must_change_password and request.endpoint not in allowed:
        return redirect(url_for("change_password"))


def hr_or_admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if current_user.role not in ("hr", "admin"):
            flash("Access restricted to HR and Admin accounts.", "error")
            return redirect(url_for("dashboard"))
        return fn(*args, **kwargs)
    return wrapper


def haversine_meters(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def calculate_payroll(gross_pay: float):
    if gross_pay <= 0:
        return {
            "sha": 0.0,
            "nssf": 0.0,
            "paye": 0.0,
            "allowable_deductions": 0.0,
            "total_deductions": 0.0,
            "taxable_pay": 0.0,
            "net_pay": 0.0,
        }

    sha = round(gross_pay * 0.0275, 2)
    nssf = round(gross_pay * 0.06, 2)
    allowable_deductions = round(sha + nssf, 2)
    taxable_pay = round(max(0.0, gross_pay - allowable_deductions), 2)

    paye = 0.0
    if taxable_pay > 24000.0:
        remaining = taxable_pay
        tax = 0.0
        bands = [
            (24000.0, 0.10),
            (8333.0, 0.25),
            (467667.0, 0.30),
            (300000.0, 0.325),
            (float("inf"), 0.35),
        ]
        for limit, rate in bands:
            if remaining <= 0:
                break
            taxed = min(remaining, limit)
            tax += taxed * rate
            remaining -= taxed
        paye = round(max(0.0, tax - 2400.0), 2)

    total_deductions = round(allowable_deductions + paye, 2)
    net_pay = round(gross_pay - total_deductions, 2)

    return {
        "sha": sha,
        "nssf": nssf,
        "paye": paye,
        "allowable_deductions": allowable_deductions,
        "total_deductions": total_deductions,
        "taxable_pay": taxable_pay,
        "net_pay": net_pay,
    }


def build_a4_payslip_pdf(emp, month, year, gross, calc, out_path):
    c = canvas.Canvas(out_path, pagesize=A4)
    width, height = A4
    navy = colors.HexColor("#0B1F3A")
    red = colors.HexColor("#D91E2A")
    light_bg = colors.HexColor("#F4F6F9")
    summary_blue = colors.HexColor("#E6F0FA")

    sha = calc["sha"]
    nssf = calc["nssf"]
    paye = calc["paye"]
    total_deductions = calc["total_deductions"]
    net_pay = calc["net_pay"]
    allowable = calc["allowable_deductions"]
    taxable_pay = calc["taxable_pay"]

    def fmt_or_dash(val):
        return "-" if round(val, 2) == 0 else f"{val:,.2f}"

    # Header bar
    c.setFillColor(navy)
    c.rect(0, height - 90, width, 90, fill=1, stroke=0)
    c.setFillColor(red)
    c.rect(0, height - 94, width, 4, fill=1, stroke=0)

    logo_path = os.path.join(app.root_path, "static", "images", "precision_logo.jpg")
    if os.path.exists(logo_path):
        c.drawImage(logo_path, 40, height - 75, width=105, height=52, preserveAspectRatio=True, mask="auto")

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawRightString(width - 40, height - 42, "EMPLOYEE PAYSLIP")
    c.setFont("Helvetica", 10)
    c.drawRightString(width - 40, height - 62, f"Pay Period: {calendar.month_name[month]} {year}")

    # Name & Gross Pay strip
    y = height - 125
    c.setFillColor(light_bg)
    c.rect(40, y - 28, width - 80, 28, fill=1, stroke=0)
    c.setFillColor(navy)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(52, y - 18, f"NAME: {emp['full_name'].upper()}")
    c.drawRightString(width - 52, y - 18, f"GROSS PAY: {gross:,.2f}")

    # Deductions block
    deduction_rows = [
        ("SHA", fmt_or_dash(sha), False),
        ("NSSF Tier I & II", fmt_or_dash(nssf), False),
        ("PAYE", fmt_or_dash(paye), False),
        ("Total deductions", f"{total_deductions:,.2f}", True),
    ]
    y -= 38
    c.setFont("Helvetica-Bold", 9.5)
    c.setFillColor(navy)
    c.drawRightString(width - 52, y + 10, "DEDUCTIONS")

    for label, val_str, is_bold in deduction_rows:
        y -= 24
        c.setFont("Helvetica-Bold" if is_bold else "Helvetica", 10)
        c.setFillColor(navy if is_bold else colors.black)
        c.drawString(52, y + 6, label)
        c.drawRightString(width - 52, y + 6, val_str)
        c.setStrokeColor(colors.HexColor("#DCE3EC"))
        c.line(40, y, width - 40, y)

    # Net Pay highlight
    y -= 30
    c.setFont("Helvetica-Bold", 11.5)
    c.setFillColor(red)
    c.drawString(52, y + 8, "Net Pay")
    c.drawRightString(width - 52, y + 8, f"{net_pay:,.2f}")

    # Bottom tax & allowable summary block
    y -= 55
    c.setFillColor(summary_blue)
    c.rect(40, y - 88, width - 80, 96, fill=1, stroke=0)
    bottom_rows = [
        ("Gross Pay", f"{gross:,.2f}"),
        ("Allowable deductions", f"{allowable:,.2f}"),
        ("Taxable pay", f"{taxable_pay:,.2f}"),
        ("Personal Relief", "2,400.00"),
    ]
    row_y = y - 12
    c.setFillColor(navy)
    for label, val_str in bottom_rows:
        c.setFont("Helvetica", 10)
        c.drawString(52, row_y, label)
        c.drawRightString(width - 52, row_y, val_str)
        row_y -= 21

    c.setFillColor(colors.grey)
    c.setFont("Helvetica", 8.5)
    c.drawString(40, 40, f"Generated on {datetime.now().strftime('%d %b %Y')} — Precision Tracking Payroll Portal.")
    c.showPage()
    c.save()


@app.route("/")
def index():
    return redirect(url_for("dashboard" if current_user.is_authenticated else "login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        staff_no = request.form.get("staff_no", "").strip().upper()
        password = request.form.get("password", "")
        conn = get_db()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT * FROM users WHERE staff_no = %s AND is_active = 1", (staff_no,))
        row = cur.fetchone()
        cur.close()
        conn.close()

        if row and check_password_hash(row["password_hash"], password):
            user = User(row)
            login_user(user)
            if user.must_change_password:
                return redirect(url_for("change_password"))
            return redirect(url_for("dashboard"))
        flash("Invalid employee number or password.", "error")
    return render_template("login.html")


@app.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        curr_pw = request.form.get("current_password", "")
        new_pw = request.form.get("new_password", "")
        conf_pw = request.form.get("confirm_password", "")

        conn = get_db()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT password_hash FROM users WHERE id = %s", (current_user.id,))
        row = cur.fetchone()

        if not row or not check_password_hash(row["password_hash"], curr_pw):
            flash("Current password is incorrect.", "error")
        elif len(new_pw) < 8 or new_pw != conf_pw:
            flash("New passwords must match and be at least 8 characters.", "error")
        else:
            cur.execute(
                "UPDATE users SET password_hash = %s, must_change_password = 0 WHERE id = %s",
                (generate_password_hash(new_pw), current_user.id),
            )
            conn.commit()
            cur.close()
            conn.close()
            flash("Password updated successfully.")
            return redirect(url_for("dashboard"))
        cur.close()
        conn.close()
    return render_template("change_password.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT * FROM payslips WHERE employee_id = %s ORDER BY pay_year DESC, pay_month DESC LIMIT 5",
        (current_user.id,),
    )
    rows = cur.fetchall()
    for r in rows:
        r["period_label"] = f"{calendar.month_name[r['pay_month']]} {r['pay_year']}"

    cur.execute(
        "SELECT * FROM attendance WHERE employee_id = %s AND DATE(clock_in_at) = CURDATE() ORDER BY id DESC LIMIT 1",
        (current_user.id,),
    )
    att = cur.fetchone()
    cur.close()
    conn.close()

    att_status = None
    if att:
        att_status = f"Clocked In ({att['status'].replace('_', ' ')})"
        if att["clock_out_at"]:
            att_status = "Clocked Out Today"

    latest_net = rows[0]["net_pay"] if rows else 0
    return render_template(
        "dashboard.html",
        user=current_user,
        latest_net_pay=latest_net,
        leave_balance=current_user.leave_balance,
        attendance_status=att_status,
        recent_payslips=rows,
    )


@app.route("/payslips")
@login_required
def payslips():
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT * FROM payslips WHERE employee_id = %s ORDER BY pay_year DESC, pay_month DESC",
        (current_user.id,),
    )
    rows = cur.fetchall()
    for r in rows:
        r["month_name"] = calendar.month_name[r["pay_month"]]
    cur.close()
    conn.close()
    return render_template("payslips.html", user=current_user, payslips=rows)


@app.route("/payslips/<int:payslip_id>/download")
@login_required
def download_payslip(payslip_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM payslips WHERE id = %s", (payslip_id,))
    slip = cur.fetchone()
    cur.close()
    conn.close()

    if not slip or (slip["employee_id"] != current_user.id and current_user.role not in ("hr", "admin")):
        flash("You are not authorized to access that payslip.", "error")
        return redirect(url_for("payslips"))

    return send_file(slip["file_path"], as_attachment=True)


@app.route("/attendance/clock-in", methods=["POST"])
@login_required
def clock_in():
    data = request.get_json(silent=True) or {}
    lat = float(data.get("latitude", 0))
    lng = float(data.get("longitude", 0))

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM work_sites WHERE is_active = 1")
    sites = cur.fetchall()

    matched_site = None
    for s in sites:
        dist = haversine_meters(lat, lng, float(s["latitude"]), float(s["longitude"]))
        if dist <= int(s["radius_meters"]):
            matched_site = s
            break

    status = "on_site" if matched_site else "outside_location"
    cur.execute(
        "INSERT INTO attendance (employee_id, site_id, clock_in_at, in_lat, in_lng, status) VALUES (%s, %s, NOW(), %s, %s, %s)",
        (current_user.id, matched_site["id"] if matched_site else None, lat, lng, status),
    )
    conn.commit()
    cur.close()
    conn.close()

    msg = f"Clocked in on-site at {matched_site['name']}." if matched_site else "Clocked in, but location is outside approved work site."
    return jsonify({"message": msg, "status": status})


@app.route("/attendance/clock-out", methods=["POST"])
@login_required
def clock_out():
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "UPDATE attendance SET clock_out_at = NOW() WHERE employee_id = %s AND DATE(clock_in_at) = CURDATE() AND clock_out_at IS NULL",
        (current_user.id,),
    )
    conn.commit()
    cur.close()
    conn.close()
    return jsonify({"message": "Clock-out recorded."})


@app.route("/manage")
@login_required
@hr_or_admin_required
def manage():
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM users WHERE is_active = 1 ORDER BY staff_no ASC")
    employees = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("manage.html", employees=employees)


@app.route("/manage/create-employee", methods=["POST"])
@login_required
@hr_or_admin_required
def create_employee():
    staff_no = request.form["staff_no"].strip().upper()
    full_name = request.form["full_name"].strip()
    department = request.form["department"].strip()
    job_title = request.form["job_title"].strip()
    role = request.form["role"]
    basic_salary = float(request.form.get("basic_salary", 0))
    allowances = float(request.form.get("allowances", 0))
    temp_password = request.form["temp_password"]

    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO users (staff_no, full_name, department, job_title, role, password_hash, must_change_password, basic_salary, allowances)
           VALUES (%s, %s, %s, %s, %s, %s, 1, %s, %s)""",
        (staff_no, full_name, department, job_title, role, generate_password_hash(temp_password), basic_salary, allowances),
    )
    conn.commit()
    cur.close()
    conn.close()
    flash(f"Account created for {full_name} ({staff_no}).")
    return redirect(url_for("manage"))


@app.route("/manage/edit-employee", methods=["POST"])
@login_required
@hr_or_admin_required
def edit_employee():
    employee_id = int(request.form["employee_id"])
    staff_no = request.form["staff_no"].strip().upper()
    full_name = request.form["full_name"].strip()
    department = request.form["department"].strip()
    job_title = request.form["job_title"].strip()
    role = request.form["role"]
    basic_salary = float(request.form.get("basic_salary", 0))
    allowances = float(request.form.get("allowances", 0))

    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        """UPDATE users
           SET staff_no = %s, full_name = %s, department = %s, job_title = %s,
               role = %s, basic_salary = %s, allowances = %s
           WHERE id = %s""",
        (staff_no, full_name, department, job_title, role, basic_salary, allowances, employee_id),
    )
    conn.commit()
    cur.close()
    conn.close()
    flash(f"Updated details for {full_name} ({staff_no}).")
    return redirect(url_for("manage"))


@app.route("/manage/delete-employee/<int:employee_id>", methods=["POST"])
@login_required
@hr_or_admin_required
def delete_employee(employee_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE users SET is_active = 0 WHERE id = %s", (employee_id,))
    conn.commit()
    cur.close()
    conn.close()
    flash("Employee account deactivated.")
    return redirect(url_for("manage"))


@app.route("/manage/update-salary", methods=["POST"])
@login_required
@hr_or_admin_required
def update_employee_salary():
    employee_id = int(request.form["employee_id"])
    basic_salary = float(request.form.get("basic_salary", 0))
    allowances = float(request.form.get("allowances", 0))

    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "UPDATE users SET basic_salary = %s, allowances = %s WHERE id = %s",
        (basic_salary, allowances, employee_id),
    )
    conn.commit()
    cur.close()
    conn.close()
    flash("Employee salary and allowances updated.")
    return redirect(url_for("manage"))


@app.route("/manage/generate-payslips", methods=["POST"])
@login_required
@hr_or_admin_required
def generate_monthly_payslips():
    month = int(request.form["pay_month"])
    year = int(request.form["pay_year"])

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM users WHERE is_active = 1")
    employees = cur.fetchall()

    for emp in employees:
        gross = float(emp["basic_salary"]) + float(emp["allowances"])
        calc = calculate_payroll(gross)

        safe_name = re.sub(r"[^A-Za-z0-9]+", "_", emp["full_name"]).strip("_")
        filename = f"{emp['staff_no']}_{safe_name}_{year}_{month:02d}.pdf"
        out_path = os.path.join(app.config["PAYSLIP_DIR"], filename)
        build_a4_payslip_pdf(emp, month, year, gross, calc, out_path)

        cur.execute(
            """INSERT INTO payslips (
                 employee_id, pay_month, pay_year, basic_salary, allowances,
                 gross_pay, sha, nssf, paye, deductions, taxable_pay, net_pay, file_path
               )
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON DUPLICATE KEY UPDATE
                 basic_salary=VALUES(basic_salary),
                 allowances=VALUES(allowances),
                 gross_pay=VALUES(gross_pay),
                 sha=VALUES(sha),
                 nssf=VALUES(nssf),
                 paye=VALUES(paye),
                 deductions=VALUES(deductions),
                 taxable_pay=VALUES(taxable_pay),
                 net_pay=VALUES(net_pay),
                 file_path=VALUES(file_path)""",
            (
                emp["id"], month, year, emp["basic_salary"], emp["allowances"],
                gross, calc["sha"], calc["nssf"], calc["paye"],
                calc["total_deductions"], calc["taxable_pay"], calc["net_pay"], out_path,
            ),
        )

    conn.commit()
    cur.close()
    conn.close()
    flash(f"Generated A4 PDF payslips for {calendar.month_name[month]} {year}.")
    return redirect(url_for("manage"))


@app.route("/manage/download-payslips-zip")
@login_required
@hr_or_admin_required
def download_all_payslips_zip():
    month = int(request.args.get("pay_month", 12))
    year = int(request.args.get("pay_year", 2026))

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """SELECT p.file_path, u.staff_no, u.full_name
           FROM payslips p
           JOIN users u ON u.id = p.employee_id
           WHERE p.pay_month = %s AND p.pay_year = %s
           ORDER BY u.staff_no ASC""",
        (month, year),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    mem_zip = io.BytesIO()
    added = 0
    with zipfile.ZipFile(mem_zip, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for r in rows:
            fp = r["file_path"]
            if fp and os.path.exists(fp):
                zf.write(fp, arcname=os.path.basename(fp))
                added += 1

    if added == 0:
        flash(f"No generated PDF payslip files found for {calendar.month_name[month]} {year}.", "error")
        return redirect(url_for("manage"))

    mem_zip.seek(0)
    zip_name = f"Precision_Payslips_{year}_{month:02d}.zip"
    return send_file(mem_zip, mimetype="application/zip", as_attachment=True, download_name=zip_name)


@app.route("/manage/export-attendance")
@login_required
@hr_or_admin_required
def export_attendance_csv():
    report_date = request.args.get("report_date") or datetime.now().strftime("%Y-%m-%d")

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """SELECT u.staff_no, u.full_name, u.department, u.job_title,
                  a.clock_in_at, a.clock_out_at, a.status
           FROM users u
           LEFT JOIN attendance a
             ON a.employee_id = u.id AND DATE(a.clock_in_at) = %s
           WHERE u.is_active = 1
           ORDER BY u.staff_no ASC, a.clock_in_at ASC""",
        (report_date,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Report Date",
        "Staff No",
        "Full Name",
        "Department",
        "Job Title",
        "Attendance Status",
        "Clock In At",
        "Clock Out At",
        "Site Match Status",
    ])

    for r in rows:
        never_clocked = r["clock_in_at"] is None
        writer.writerow([
            report_date,
            r["staff_no"],
            r["full_name"],
            r["department"],
            r["job_title"],
            "Never Clocked In" if never_clocked else "Clocked In",
            r["clock_in_at"] or "",
            r["clock_out_at"] or "",
            "none" if never_clocked else (r["status"] or ""),
        ])

    mem_csv = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    return send_file(
        mem_csv,
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"Attendance_ClockIn_{report_date}.csv",
    )


def seed_initial_staff():
    staff = [
        ("PT001", "Brian Kiprono", "Accounts", "Accountant", "admin"),
        ("PT002", "Joan Mugure", "Control Centre", "Team Leader", "hr"),
        ("PT003", "Jessicah Shamim", "Control Centre", "Controller", "employee"),
        ("PT004", "Beatrice Jepkemboi", "Control Centre", "Controller", "employee"),
        ("PT005", "Phillip Gaithuma", "Control Centre", "Controller", "employee"),
        ("PT006", "Hannington Nyakiti", "Technical", "Technician", "employee"),
        ("PT007", "Bornatlst Runo", "Technical", "Technician", "employee"),
        ("PT008", "Bill Kiplagat", "Operations", "Tag Operator", "employee"),
        ("PT009", "Kelvin Kipsang", "Operations", "Tag Operator", "employee"),
        ("PT010", "Ruth Njeri", "Operations", "Tag Operator", "employee"),
        ("PT011", "Ezekiel Nyagaya", "Operations", "Tag Operator", "employee"),
        ("PT012", "Erick Joshua", "Operations", "Tag Operator", "employee"),
        ("PT013", "Samuel Mwaura", "Operations", "Tag Operator", "employee"),
        ("PT014", "Patrick Jalling", "Operations", "Tag Operator", "employee"),
        ("PT015", "Samson Katwei", "Operations", "Tag Operator", "employee"),
        ("PT016", "Misheck Njoroge", "Sales", "Sales Representative", "employee"),
        ("PT017", "Susan Chebet", "Fleet", "Fleet Manager", "employee"),
    ]
    conn = get_db()
    cur = conn.cursor()
    default_hash = generate_password_hash("Precision@2026")
    for staff_no, name, dept, title, role in staff:
        cur.execute(
            """INSERT IGNORE INTO users (staff_no, full_name, department, job_title, role, password_hash, must_change_password)
               VALUES (%s, %s, %s, %s, %s, %s, 1)""",
            (staff_no, name, dept, title, role, default_hash),
        )
    conn.commit()
    cur.close()
    conn.close()


if __name__ == "__main__":
    try:
        seed_initial_staff()
    except Exception as exc:
        print("seed_initial_staff failed:", repr(exc))
        raise
    app.run(debug=True)