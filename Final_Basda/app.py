# =============================================================================
# app.py
# Main Flask application — routes, session-based auth, and CRUD logic.
# =============================================================================

from flask import (
    Flask, render_template, request,
    redirect, url_for, session, flash
)
from bson.objectid import ObjectId
from werkzeug.security import generate_password_hash, check_password_hash
import functools

# Import collections from our database module
from database import Admin, Menu, Meja, Reservasi

# =============================================================================
# App Configuration
# =============================================================================
app = Flask(__name__)

# IMPORTANT: Change this to a long, random string before deploying to prod!
app.secret_key = "restaurant_secret_key_change_in_production"


# =============================================================================
# Helper: Login Required Decorator
# Redirects unauthenticated requests to the login page.
# =============================================================================
def login_required(view):
    @functools.wraps(view)
    def wrapped_view(**kwargs):
        if "admin_id" not in session:
            flash("Silakan login terlebih dahulu.", "warning")
            return redirect(url_for("login"))
        return view(**kwargs)
    return wrapped_view


# =============================================================================
# Seed: Ensure at least one Admin exists in the database
# Called once on startup so the system is usable out of the box.
# =============================================================================
def seed_admin():
    if Admin.count_documents({}) == 0:
        Admin.insert_one({
            "username": "admin",
            "password": generate_password_hash("admin123")
        })
        print("[SEED] Default admin created — username: admin / password: admin123")


# =============================================================================
# PUBLIC ROUTES
# =============================================================================

# -----------------------------------------------------------------------------
# Home Page
# -----------------------------------------------------------------------------
@app.route("/")
def index():
    """Public landing page."""
    return render_template("index.html")


# -----------------------------------------------------------------------------
# Menu — Read-only public view
# -----------------------------------------------------------------------------
@app.route("/menu")
def menu():
    """Display all menu items to the public."""
    menu_items = list(Menu.find())
    return render_template("menu.html", menu_items=menu_items)


# -----------------------------------------------------------------------------
# Reservasi — Public reservation submission form
# -----------------------------------------------------------------------------
@app.route("/reservasi", methods=["GET", "POST"])
def reservasi():
    """
    GET  — Show the reservation form with available tables AND menu items.
    POST — Process reservation details + food orders, calculate totals,
           and save the full document with status 'Menunggu'.
    """
    # Fetch available tables and all menu items for the form
    available_tables = list(Meja.find({"status": "Tersedia"}))
    menu_items       = list(Menu.find())

    if request.method == "POST":
        nama_pelanggan = request.form.get("nama_pelanggan", "").strip()
        nomor_hp       = request.form.get("nomor_hp", "").strip()
        tanggal        = request.form.get("tanggal", "").strip()
        waktu          = request.form.get("waktu", "").strip()
        jumlah_tamu    = request.form.get("jumlah_tamu", "1").strip()
        meja_id        = request.form.get("meja_id", "").strip()
        catatan        = request.form.get("catatan", "").strip()

        # Basic validation for required reservation fields
        if not all([nama_pelanggan, tanggal, waktu, jumlah_tamu, meja_id]):
            flash("Semua field wajib diisi.", "danger")
            return render_template("reservasi.html",
                                   tables=available_tables,
                                   menu_items=menu_items)

        # ── Process food orders ──────────────────────────────────────────────
        # For each menu item the form sends a field named "qty_<menu_id>".
        # We only include items where qty > 0.
        pesanan     = []   # list of ordered items to embed in the document
        total_harga = 0.0

        for item in menu_items:
            field_name = f"qty_{item['_id']}"
            qty_str    = request.form.get(field_name, "0").strip()

            try:
                qty = int(qty_str)
            except ValueError:
                qty = 0

            if qty > 0:
                subtotal = item["harga"] * qty
                total_harga += subtotal
                pesanan.append({
                    "menu_id":   str(item["_id"]),   # stored as string for readability
                    "nama":      item["nama"],
                    "harga":     item["harga"],
                    "kategori":  item["kategori"],
                    "qty":       qty,
                    "subtotal":  subtotal
                })
        # ────────────────────────────────────────────────────────────────────

        Reservasi.insert_one({
            "nama_pelanggan": nama_pelanggan,
            "nomor_hp":       nomor_hp,
            "tanggal":        tanggal,
            "waktu":          waktu,
            "jumlah_tamu":    int(jumlah_tamu),
            "meja_id":        ObjectId(meja_id),
            "catatan":        catatan,
            "pesanan":        pesanan,        # embedded array of ordered items
            "total_harga":    total_harga,    # grand total of food orders
            "status":         "Menunggu"      # default status
        })

        flash("Reservasi berhasil dikirim! Silakan tunggu konfirmasi.", "success")
        return redirect(url_for("reservasi"))

    return render_template("reservasi.html",
                           tables=available_tables,
                           menu_items=menu_items)


# =============================================================================
# ADMIN AUTH ROUTES
# =============================================================================

# -----------------------------------------------------------------------------
# Login
# -----------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    """Admin login. No public registration allowed."""
    # Redirect already-logged-in admins to dashboard
    if "admin_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        admin = Admin.find_one({"username": username})

        if admin and check_password_hash(admin["password"], password):
            # Save admin identity in session
            session["admin_id"]       = str(admin["_id"])
            session["admin_username"] = admin["username"]
            flash(f"Selamat datang, {admin['username']}!", "success")
            return redirect(url_for("dashboard"))
        else:
            flash("Username atau password salah.", "danger")

    return render_template("login.html")


# -----------------------------------------------------------------------------
# Logout
# -----------------------------------------------------------------------------
@app.route("/logout")
@login_required
def logout():
    """Clear session and redirect to login page."""
    session.clear()
    flash("Anda telah berhasil logout.", "info")
    return redirect(url_for("login"))


# =============================================================================
# ADMIN PROTECTED ROUTES
# =============================================================================

# -----------------------------------------------------------------------------
# Dashboard — Summary Counts
# -----------------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    """
    Admin dashboard displaying:
      - Total Menu items
      - Total Tables (Meja)
      - Total Reservations (all statuses)
      - Pending reservations count
    """
    stats = {
        "total_menu":      Menu.count_documents({}),
        "total_meja":      Meja.count_documents({}),
        "total_reservasi": Reservasi.count_documents({}),
        "menunggu":        Reservasi.count_documents({"status": "Menunggu"}),
    }
    return render_template("dashboard.html", stats=stats)


# =============================================================================
# KELOLA MENU (Menu CRUD)
# =============================================================================

@app.route("/kelola_menu")
@login_required
def kelola_menu():
    """List all menu items for the admin."""
    menu_items = list(Menu.find())
    return render_template("kelola_menu.html", menu_items=menu_items)


@app.route("/kelola_menu/tambah", methods=["POST"])
@login_required
def tambah_menu():
    """Add a new menu item."""
    nama     = request.form.get("nama", "").strip()
    harga    = request.form.get("harga", "0").strip()
    kategori = request.form.get("kategori", "").strip()

    if not all([nama, harga, kategori]):
        flash("Semua field menu wajib diisi.", "danger")
        return redirect(url_for("kelola_menu"))

    Menu.insert_one({
        "nama":     nama,
        "harga":    float(harga),
        "kategori": kategori
    })
    flash(f"Menu '{nama}' berhasil ditambahkan.", "success")
    return redirect(url_for("kelola_menu"))


@app.route("/kelola_menu/edit/<menu_id>", methods=["GET", "POST"])
@login_required
def edit_menu(menu_id):
    """Edit an existing menu item."""
    menu_item = Menu.find_one({"_id": ObjectId(menu_id)})
    if not menu_item:
        flash("Menu tidak ditemukan.", "danger")
        return redirect(url_for("kelola_menu"))

    if request.method == "POST":
        nama     = request.form.get("nama", "").strip()
        harga    = request.form.get("harga", "0").strip()
        kategori = request.form.get("kategori", "").strip()

        Menu.update_one(
            {"_id": ObjectId(menu_id)},
            {"$set": {"nama": nama, "harga": float(harga), "kategori": kategori}}
        )
        flash(f"Menu '{nama}' berhasil diperbarui.", "success")
        return redirect(url_for("kelola_menu"))

    return render_template("kelola_menu.html",
                           menu_items=list(Menu.find()),
                           edit_item=menu_item)


@app.route("/kelola_menu/hapus/<menu_id>", methods=["POST"])
@login_required
def hapus_menu(menu_id):
    """Delete a menu item by its ObjectId."""
    result = Menu.find_one_and_delete({"_id": ObjectId(menu_id)})
    if result:
        flash(f"Menu '{result['nama']}' berhasil dihapus.", "success")
    else:
        flash("Menu tidak ditemukan.", "danger")
    return redirect(url_for("kelola_menu"))


# =============================================================================
# KELOLA MEJA (Table CRUD)
# =============================================================================

@app.route("/kelola_meja")
@login_required
def kelola_meja():
    """List all tables for the admin."""
    tables = list(Meja.find())
    return render_template("kelola_meja.html", tables=tables)


@app.route("/kelola_meja/tambah", methods=["POST"])
@login_required
def tambah_meja():
    """Add a new table."""
    nomor     = request.form.get("nomor", "").strip()
    kapasitas = request.form.get("kapasitas", "1").strip()
    status    = request.form.get("status", "Tersedia").strip()

    if not all([nomor, kapasitas]):
        flash("Nomor dan kapasitas meja wajib diisi.", "danger")
        return redirect(url_for("kelola_meja"))

    # Prevent duplicate table numbers
    if Meja.find_one({"nomor": nomor}):
        flash(f"Meja nomor {nomor} sudah ada.", "warning")
        return redirect(url_for("kelola_meja"))

    Meja.insert_one({
        "nomor":     nomor,
        "kapasitas": int(kapasitas),
        "status":    status if status in ["Tersedia", "Tidak tersedia"] else "Tersedia"
    })
    flash(f"Meja nomor {nomor} berhasil ditambahkan.", "success")
    return redirect(url_for("kelola_meja"))


@app.route("/kelola_meja/edit/<meja_id>", methods=["GET", "POST"])
@login_required
def edit_meja(meja_id):
    """Edit an existing table."""
    table = Meja.find_one({"_id": ObjectId(meja_id)})
    if not table:
        flash("Meja tidak ditemukan.", "danger")
        return redirect(url_for("kelola_meja"))

    if request.method == "POST":
        nomor     = request.form.get("nomor", "").strip()
        kapasitas = request.form.get("kapasitas", "1").strip()
        status    = request.form.get("status", "Tersedia").strip()

        Meja.update_one(
            {"_id": ObjectId(meja_id)},
            {"$set": {
                "nomor":     nomor,
                "kapasitas": int(kapasitas),
                "status":    status if status in ["Tersedia", "Tidak tersedia"] else "Tersedia"
            }}
        )
        flash(f"Meja nomor {nomor} berhasil diperbarui.", "success")
        return redirect(url_for("kelola_meja"))

    return render_template("kelola_meja.html",
                           tables=list(Meja.find()),
                           edit_table=table)


@app.route("/kelola_meja/hapus/<meja_id>", methods=["POST"])
@login_required
def hapus_meja(meja_id):
    """Delete a table by its ObjectId."""
    result = Meja.find_one_and_delete({"_id": ObjectId(meja_id)})
    if result:
        flash(f"Meja nomor {result['nomor']} berhasil dihapus.", "success")
    else:
        flash("Meja tidak ditemukan.", "danger")
    return redirect(url_for("kelola_meja"))


# =============================================================================
# STRUK — Printable Receipt (Public Route)
# =============================================================================

@app.route("/struk/<reservasi_id>")
def struk(reservasi_id):
    """
    Public route — fetches a single reservation by ObjectId and renders
    a minimalist, printable POS-style receipt (struk).
    """
    try:
        res = Reservasi.find_one({"_id": ObjectId(reservasi_id)})
    except Exception:
        res = None

    if not res:
        flash("Reservasi tidak ditemukan.", "danger")
        return redirect(url_for("index"))

    # Enrich with table number
    table = Meja.find_one({"_id": res.get("meja_id")})
    res["nomor_meja"] = table["nomor"] if table else "N/A"

    # Ensure backward-compatible defaults for older reservations
    res.setdefault("pesanan",     [])
    res.setdefault("total_harga", 0.0)
    res.setdefault("nomor_hp",    "-")

    return render_template("struk.html", res=res)


# =============================================================================
# KELOLA RESERVASI (Reservation Management — Read, Update Status, Delete)
# =============================================================================

@app.route("/kelola_reservasi")
@login_required
def kelola_reservasi():
    """
    List all reservations with enriched table information.
    Supports optional ?status= filter query parameter.
    """
    status_filter = request.args.get("status", "")

    query = {}
    if status_filter in ["Menunggu", "Disetujui", "Ditolak"]:
        query["status"] = status_filter

    reservations_raw = list(Reservasi.find(query).sort("tanggal", 1))

    # Enrich each reservation with its associated table number
    reservations = []
    for res in reservations_raw:
        table = Meja.find_one({"_id": res.get("meja_id")})
        res["nomor_meja"] = table["nomor"] if table else "N/A"
        reservations.append(res)

    return render_template("kelola_reservasi.html",
                           reservations=reservations,
                           status_filter=status_filter)


@app.route("/kelola_reservasi/setujui/<reservasi_id>", methods=["POST"])
@login_required
def setujui_reservasi(reservasi_id):
    """Approve a reservation — set status to 'Disetujui'."""
    Reservasi.update_one(
        {"_id": ObjectId(reservasi_id)},
        {"$set": {"status": "Disetujui"}}
    )
    flash("Reservasi berhasil disetujui.", "success")
    return redirect(url_for("kelola_reservasi"))


@app.route("/kelola_reservasi/tolak/<reservasi_id>", methods=["POST"])
@login_required
def tolak_reservasi(reservasi_id):
    """Reject a reservation — set status to 'Ditolak'."""
    Reservasi.update_one(
        {"_id": ObjectId(reservasi_id)},
        {"$set": {"status": "Ditolak"}}
    )
    flash("Reservasi berhasil ditolak.", "warning")
    return redirect(url_for("kelola_reservasi"))


@app.route("/kelola_reservasi/hapus/<reservasi_id>", methods=["POST"])
@login_required
def hapus_reservasi(reservasi_id):
    """Permanently delete a reservation."""
    result = Reservasi.find_one_and_delete({"_id": ObjectId(reservasi_id)})
    if result:
        flash(f"Reservasi atas nama '{result['nama_pelanggan']}' berhasil dihapus.", "success")
    else:
        flash("Reservasi tidak ditemukan.", "danger")
    return redirect(url_for("kelola_reservasi"))


# =============================================================================
# Entry Point
# =============================================================================
if __name__ == "__main__":
    seed_admin()          # Create default admin if none exists
    app.run(debug=True)   # Set debug=False in production
