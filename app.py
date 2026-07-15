# =============================================================================
# app.py
# Internal POS & Restaurant Management System — Cashier-facing, no public routes.
# =============================================================================

from flask import (
    Flask, render_template, request,
    redirect, url_for, session, flash
)
from bson.objectid import ObjectId
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import date, datetime, timedelta
import functools

# Import collections from our database module
from database import Admin, Menu, Meja, Reservasi, Riwayat

# =============================================================================
# App Configuration
# =============================================================================
app = Flask(__name__)

# IMPORTANT: Change this to a long, random string before deploying to prod!
app.secret_key = "pos_restaurant_secret_key_change_in_production"

# Sessions are non-permanent (cleared on browser close).
# Additionally, idle sessions expire after 60 minutes.
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=60)


# =============================================================================
# Helper: Login Required Decorator
# All routes (except /login) are protected by this decorator.
# =============================================================================
def login_required(view):
    @functools.wraps(view)
    def wrapped_view(**kwargs):
        if "admin_id" not in session:
            flash("Sesi Anda telah berakhir. Silakan login kembali.", "warning")
            return redirect(url_for("login"))
        return view(**kwargs)
    return wrapped_view


# =============================================================================
# Helper: Process Cart from Form
# Shared logic for extracting food order quantities from POST data.
# Returns (pesanan: list, total_harga: float).
# =============================================================================
def _process_cart(menu_items, form):
    """
    Iterates over all menu items and reads qty_<id> fields from the submitted
    form. Returns a list of ordered items and the calculated grand total.
    """
    pesanan     = []
    total_harga = 0.0

    for item in menu_items:
        field_name = f"qty_{item['_id']}"
        try:
            qty = int(form.get(field_name, "0").strip())
        except (ValueError, AttributeError):
            qty = 0

        if qty > 0:
            subtotal     = item["harga"] * qty
            total_harga += subtotal
            pesanan.append({
                "menu_id":  str(item["_id"]),
                "nama":     item["nama"],
                "harga":    item["harga"],
                "kategori": item["kategori"],
                "qty":      qty,
                "subtotal": subtotal,
            })

    return pesanan, total_harga


# =============================================================================
# Seed: Ensure at least one Admin/Cashier account exists at startup.
# =============================================================================
def seed_admin():
    if Admin.count_documents({}) == 0:
        Admin.insert_one({
            "username": "admin",
            "password": generate_password_hash("admin123")
        })
        print("[SEED] Default cashier account created — username: admin / password: admin123")


# =============================================================================
# ROOT — Smart redirect based on session state
# =============================================================================
@app.route("/")
def index():
    """
    Entry point: redirect logged-in cashiers to the POS screen,
    everyone else to the login page. No public content.
    """
    if "admin_id" in session:
        return redirect(url_for("pos"))
    return redirect(url_for("login"))


# =============================================================================
# AUTH — Login / Logout
# =============================================================================

@app.route("/login", methods=["GET", "POST"])
def login():
    """
    Cashier login. No public registration allowed.
    Session is explicitly non-permanent so it dies on browser close.
    """
    if "admin_id" in session:
        return redirect(url_for("pos"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        cashier = Admin.find_one({"username": username})

        if cashier and check_password_hash(cashier["password"], password):
            # Non-permanent: clears when browser closes
            session.permanent = False
            session["admin_id"]       = str(cashier["_id"])
            session["admin_username"] = cashier["username"]
            flash(f"Selamat datang, {cashier['username']}! Sistem POS siap digunakan.", "success")
            return redirect(url_for("pos"))
        else:
            flash("Username atau password salah.", "danger")

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    """Invalidate session and return to login screen."""
    session.clear()
    flash("Anda telah logout dari sistem POS.", "info")
    return redirect(url_for("login"))


# =============================================================================
# POS — Main Cashier Screen  (/pos)
# Replaces the old dashboard + public menu.
# =============================================================================

@app.route("/pos", methods=["GET", "POST"])
@login_required
def pos():
    """
    GET  — POS screen: all menu items, available tables,
           and today's active reservations (Menunggu / Disetujui).
    POST — Checkout: process cart, link to a reservation or create a
           walk-in transaction, then redirect to the receipt page.
    """
    today_str  = date.today().isoformat()           # "YYYY-MM-DD"
    menu_items = list(Menu.find())
    # Get active reservations to filter out occupied tables
    active_reservations = Reservasi.find({"status": {"$in": ["Menunggu", "Disetujui", "Terisi"]}})
    active_meja_ids = [res["meja_id"] for res in active_reservations if res.get("meja_id")]
    
    avail_meja = list(Meja.find({"status": "Tersedia", "_id": {"$nin": active_meja_ids}}))

    # Today's reservations with actionable statuses for the cashier dropdown
    todays_reservations = list(Reservasi.find({
        "tanggal": today_str,
        "status":  {"$in": ["Menunggu", "Disetujui"]}
    }).sort("waktu", 1))

    # Enrich reservations with table numbers for the dropdown label
    for res in todays_reservations:
        meja = Meja.find_one({"_id": res.get("meja_id")})
        res["nomor_meja"] = meja["nomor"] if meja else "N/A"

    # ── POST: Checkout ────────────────────────────────────────────────────────
    if request.method == "POST":
        nama_pelanggan = request.form.get("nama_pelanggan", "").strip()
        nomor_hp       = request.form.get("nomor_hp", "").strip()
        jumlah_tamu    = request.form.get("jumlah_tamu", "1").strip()
        catatan        = request.form.get("catatan", "").strip()
        waktu_str      = datetime.now().strftime("%H:%M")
        metode_pembayaran = request.form.get("metode_pembayaran", "Tunai").strip()

        tipe_pesanan = request.form.get("tipe_pesanan", "Dine-in").strip()

        # Cashier chooses EITHER an existing reservation OR a walk-in table
        reservasi_id_str = request.form.get("reservasi_id", "").strip()
        meja_id_str      = request.form.get("meja_id", "").strip()

        # ── Validate: must have a customer name
        if not nama_pelanggan:
            flash("Nama pelanggan wajib diisi.", "danger")
            return redirect(url_for("pos"))

        # ── Process the food cart
        pesanan, total_harga = _process_cart(menu_items, request.form)

        if tipe_pesanan == "Takeaway":
            result = Riwayat.insert_one({
                "nama_pelanggan": nama_pelanggan,
                "nomor_hp":       nomor_hp,
                "tanggal":        today_str,
                "waktu":          waktu_str,
                "jumlah_tamu":    0,
                "meja_id":        None,
                "catatan":        catatan,
                "pesanan":        pesanan,
                "total_harga":    total_harga,
                "status":         "Selesai",
                "kasir":          session.get("admin_username", "—"),
                "checkout_at":    datetime.now().isoformat(),
                "tipe":           "Takeaway",
                "metode_pembayaran": metode_pembayaran,
            })
            flash("Pesanan Takeaway berhasil disimpan.", "success")
            return redirect(url_for("struk", reservasi_id=str(result.inserted_id)))
        else:
            # ── Validate: must select either a reservation or a table
            if not reservasi_id_str and not meja_id_str:
                flash("Pilih meja walk-in atau tautkan ke reservasi yang ada.", "danger")
                return redirect(url_for("pos"))

            # ─────────────────────────────────────────────────────────────────────
            # PATH A: Linked to an existing reservation
            # ─────────────────────────────────────────────────────────────────────
            if reservasi_id_str:
                try:
                    res_oid = ObjectId(reservasi_id_str)
                except Exception:
                    flash("ID reservasi tidak valid.", "danger")
                    return redirect(url_for("pos"))

                Reservasi.update_one(
                    {"_id": res_oid},
                    {"$set": {
                        "pesanan":     pesanan,
                        "total_harga": total_harga,
                        "status":      "Terisi",
                        "kasir":       session.get("admin_username", "—"),
                        "checkout_at": datetime.now().isoformat(),
                        "metode_pembayaran": metode_pembayaran,
                        "tipe":        "Dine-in",
                    }}
                )
                flash("Pesanan berhasil di-checkout dan meja berstatus Terisi.", "success")
                return redirect(url_for("struk", reservasi_id=reservasi_id_str))

            # ─────────────────────────────────────────────────────────────────────
            # PATH B: Direct walk-in — create a new Reservasi document
            # ─────────────────────────────────────────────────────────────────────
            try:
                meja_oid = ObjectId(meja_id_str)
            except Exception:
                flash("Meja tidak valid.", "danger")
                return redirect(url_for("pos"))

            selected_meja = Meja.find_one({"_id": meja_oid})
            if not selected_meja:
                flash("Meja yang dipilih tidak ditemukan.", "danger")
                return redirect(url_for("pos"))

            # Capacity check for walk-in
            try:
                tamu_int = int(jumlah_tamu)
            except ValueError:
                tamu_int = 1

            if tamu_int > selected_meja["kapasitas"]:
                flash(
                    f"Jumlah tamu ({tamu_int} orang) melebihi kapasitas "
                    f"Meja {selected_meja['nomor']} "
                    f"(maks. {selected_meja['kapasitas']} orang).",
                    "danger"
                )
                return redirect(url_for("pos"))

            result = Reservasi.insert_one({
                "nama_pelanggan": nama_pelanggan,
                "nomor_hp":       nomor_hp,
                "tanggal":        today_str,
                "waktu":          waktu_str,
                "jumlah_tamu":    tamu_int,
                "meja_id":        meja_oid,
                "catatan":        catatan,
                "pesanan":        pesanan,
                "total_harga":    total_harga,
                "status":         "Terisi",
                "kasir":          session.get("admin_username", "—"),
                "checkout_at":    datetime.now().isoformat(),
                "tipe":           "Dine-in",
                "metode_pembayaran": metode_pembayaran,
            })

            flash("Transaksi walk-in berhasil dan meja berstatus Terisi.", "success")
            return redirect(url_for("struk", reservasi_id=str(result.inserted_id)))

    # ── GET: render the POS screen
    return render_template("pos.html",
                           menu_items=menu_items,
                           avail_meja=avail_meja,
                           todays_reservations=todays_reservations)


# =============================================================================
# INPUT RESERVASI — Dedicated cashier reservation entry form  (/input_reservasi)
# =============================================================================

@app.route("/input_reservasi", methods=["GET", "POST"])
@login_required
def input_reservasi():
    """
    GET  — Show the reservation input form with all available tables.
    POST — Validate and save the new reservation with status 'Disetujui'
           (cashier-confirmed on the spot), then redirect back with a
           success flash message.
    """
    # Exclude tables that are already booked or occupied
    active_reservations = Reservasi.find({"status": {"$in": ["Menunggu", "Disetujui", "Terisi"]}})
    active_meja_ids = [res["meja_id"] for res in active_reservations if res.get("meja_id")]
    
    available_tables = list(Meja.find({"status": "Tersedia", "_id": {"$nin": active_meja_ids}}))

    if request.method == "POST":
        nama_pelanggan = request.form.get("nama_pelanggan", "").strip()
        nomor_hp       = request.form.get("nomor_hp", "").strip()
        tanggal        = request.form.get("tanggal", "").strip()
        waktu          = request.form.get("waktu", "").strip()
        meja_id_str    = request.form.get("meja_id", "").strip()
        jumlah_tamu    = request.form.get("jumlah_tamu", "1").strip()
        catatan        = request.form.get("catatan", "").strip()

        # ── 1. Presence check ────────────────────────────────────────────────
        if not all([nama_pelanggan, tanggal, waktu, meja_id_str, jumlah_tamu]):
            flash("Nama, tanggal, jam, meja, dan jumlah tamu wajib diisi.", "danger")
            return render_template("input_reservasi.html",
                                   tables=available_tables)

        # ── 2. Date must not be in the past ──────────────────────────────────
        try:
            reservation_date = date.fromisoformat(tanggal)
        except ValueError:
            flash("Format tanggal tidak valid.", "danger")
            return render_template("input_reservasi.html",
                                   tables=available_tables)

        if reservation_date < date.today():
            flash("Tanggal reservasi tidak boleh di masa lalu.", "danger")
            return render_template("input_reservasi.html",
                                   tables=available_tables)

        # ── 3. Capacity check ─────────────────────────────────────────────────
        try:
            meja_oid = ObjectId(meja_id_str)
        except Exception:
            flash("Meja tidak valid.", "danger")
            return render_template("input_reservasi.html",
                                   tables=available_tables)

        selected_meja = Meja.find_one({"_id": meja_oid})
        if not selected_meja:
            flash("Meja yang dipilih tidak ditemukan.", "danger")
            return render_template("input_reservasi.html",
                                   tables=available_tables)

        try:
            tamu_int = int(jumlah_tamu)
        except ValueError:
            tamu_int = 1

        if tamu_int > selected_meja["kapasitas"]:
            flash(
                f"Jumlah tamu ({tamu_int} orang) melebihi kapasitas "
                f"Meja {selected_meja['nomor']} "
                f"(maks. {selected_meja['kapasitas']} orang).",
                "danger"
            )
            return render_template("input_reservasi.html",
                                   tables=available_tables)

        # ── 4. Double booking check ───────────────────────────────────────────
        clash = Reservasi.find_one({
            "meja_id": meja_oid,
            "tanggal": tanggal,
            "waktu":   waktu,
            "status":  {"$in": ["Menunggu", "Disetujui"]},
        })
        if clash:
            flash(
                f"Meja {selected_meja['nomor']} sudah dipesan pada "
                f"{tanggal} pukul {waktu}. Pilih waktu atau meja berbeda.",
                "danger"
            )
            return render_template("input_reservasi.html",
                                   tables=available_tables)

        # ── Save — status "Disetujui" because cashier confirms on the spot ───
        Reservasi.insert_one({
            "nama_pelanggan": nama_pelanggan,
            "nomor_hp":       nomor_hp,
            "tanggal":        tanggal,
            "waktu":          waktu,
            "jumlah_tamu":    tamu_int,
            "meja_id":        meja_oid,
            "catatan":        catatan,
            "pesanan":        [],
            "total_harga":    0.0,
            "status":         "Disetujui",
            "dibuat_oleh":    session.get("admin_username", "—"),
            "tipe":           "reservasi",
        })

        flash(
            f"Reservasi untuk '{nama_pelanggan}' pada {tanggal} pukul {waktu} "
            f"berhasil disimpan.",
            "success"
        )
        return redirect(url_for("input_reservasi"))

    return render_template("input_reservasi.html", tables=available_tables)


# =============================================================================
# STRUK — Printable Receipt  (/struk/<id>)
# Protected: cashier must be logged in to print receipts.
# =============================================================================

@app.route("/struk/<reservasi_id>")
@login_required
def struk(reservasi_id):
    """
    Fetch a single reservation by ObjectId and render a minimalist
    POS-style printable receipt (struk).
    """
    try:
        res_oid = ObjectId(reservasi_id)
        # Try fetching from Riwayat first for completed transactions
        res = Riwayat.find_one({"_id": res_oid})
        if not res:
            res = Reservasi.find_one({"_id": res_oid})
    except Exception:
        res = None

    if not res:
        flash("Data transaksi tidak ditemukan.", "danger")
        return redirect(url_for("pos"))

    # Enrich with table number
    meja = Meja.find_one({"_id": res.get("meja_id")})
    res["nomor_meja"] = meja["nomor"] if meja else "N/A"

    # Backward-compatible defaults for older documents
    res.setdefault("pesanan",     [])
    res.setdefault("total_harga", 0.0)
    res.setdefault("nomor_hp",    "-")
    res.setdefault("kasir",       "-")
    res.setdefault("tipe",        "reservasi")

    return render_template("struk.html", res=res)


# =============================================================================
# KELOLA RESERVASI — Reservation Management & Manual Booking  (/kelola_reservasi)
# Cashier can view all reservations AND add new bookings (walk-in/phone calls).
# =============================================================================

@app.route("/kelola_reservasi")
@login_required
def kelola_reservasi():
    """
    List all reservations with enriched table info.
    Supports optional ?status= filter query parameter.
    Also passes available tables so the cashier can add new bookings.
    """
    status_filter = request.args.get("status", "")

    query = {}
    valid_statuses = ["Menunggu", "Disetujui", "Terisi"]
    if status_filter in valid_statuses:
        query["status"] = status_filter
    else:
        query["status"] = {"$in": valid_statuses}

    reservations_raw = list(Reservasi.find(query).sort("tanggal", -1))

    # Enrich with table number
    reservations = []
    for res in reservations_raw:
        meja = Meja.find_one({"_id": res.get("meja_id")})
        res["nomor_meja"] = meja["nomor"] if meja else "N/A"
        res.setdefault("total_harga", 0.0)
        reservations.append(res)

    # Pass available tables for the manual booking form (excluding occupied ones)
    active_reservations_all = Reservasi.find({"status": {"$in": ["Menunggu", "Disetujui", "Terisi"]}})
    active_meja_ids = [res["meja_id"] for res in active_reservations_all if res.get("meja_id")]
    
    available_tables = list(Meja.find({"status": "Tersedia", "_id": {"$nin": active_meja_ids}}))

    return render_template("kelola_reservasi.html",
                           reservations=reservations,
                           status_filter=status_filter,
                           available_tables=available_tables)


@app.route("/tambah_reservasi_kasir", methods=["POST"])
@login_required
def tambah_reservasi_kasir():
    """
    Cashier manually creates a new reservation (walk-in desk or phone call).
    Saved with status 'Menunggu' by default; cashier can choose 'Disetujui'.
    Includes all standard business-logic validations.
    """
    nama_pelanggan = request.form.get("nama_pelanggan", "").strip()
    nomor_hp       = request.form.get("nomor_hp", "").strip()
    tanggal        = request.form.get("tanggal", "").strip()
    waktu          = request.form.get("waktu", "").strip()
    jumlah_tamu    = request.form.get("jumlah_tamu", "1").strip()
    meja_id_str    = request.form.get("meja_id", "").strip()
    catatan        = request.form.get("catatan", "").strip()
    status         = request.form.get("status", "Menunggu").strip()

    # Sanitise status value
    if status not in ["Menunggu", "Disetujui"]:
        status = "Menunggu"

    # ── 1. Presence check
    if not all([nama_pelanggan, tanggal, waktu, jumlah_tamu, meja_id_str]):
        flash("Semua field wajib diisi untuk membuat reservasi.", "danger")
        return redirect(url_for("kelola_reservasi"))

    # ── 2. Date must not be in the past
    try:
        reservation_date = date.fromisoformat(tanggal)
    except ValueError:
        flash("Format tanggal tidak valid.", "danger")
        return redirect(url_for("kelola_reservasi"))

    if reservation_date < date.today():
        flash("Tanggal reservasi tidak boleh di masa lalu.", "danger")
        return redirect(url_for("kelola_reservasi"))

    # ── 3. Table capacity check
    try:
        meja_oid = ObjectId(meja_id_str)
    except Exception:
        flash("Meja tidak valid.", "danger")
        return redirect(url_for("kelola_reservasi"))

    selected_meja = Meja.find_one({"_id": meja_oid})
    if not selected_meja:
        flash("Meja yang dipilih tidak ditemukan.", "danger")
        return redirect(url_for("kelola_reservasi"))

    try:
        tamu_int = int(jumlah_tamu)
    except ValueError:
        tamu_int = 1

    if tamu_int > selected_meja["kapasitas"]:
        flash(
            f"Jumlah tamu ({tamu_int} orang) melebihi kapasitas "
            f"Meja {selected_meja['nomor']} "
            f"(maks. {selected_meja['kapasitas']} orang).",
            "danger"
        )
        return redirect(url_for("kelola_reservasi"))

    # ── 4. Double booking / schedule clash
    clash = Reservasi.find_one({
        "meja_id": meja_oid,
        "tanggal": tanggal,
        "waktu":   waktu,
        "status":  {"$in": ["Menunggu", "Disetujui"]},
    })
    if clash:
        flash(
            f"Meja {selected_meja['nomor']} sudah dipesan pada "
            f"{tanggal} pukul {waktu}. Pilih waktu atau meja yang berbeda.",
            "danger"
        )
        return redirect(url_for("kelola_reservasi"))

    # ── Save reservation (no food order yet; cashier adds it at checkout via POS)
    Reservasi.insert_one({
        "nama_pelanggan": nama_pelanggan,
        "nomor_hp":       nomor_hp,
        "tanggal":        tanggal,
        "waktu":          waktu,
        "jumlah_tamu":    tamu_int,
        "meja_id":        meja_oid,
        "catatan":        catatan,
        "pesanan":        [],
        "total_harga":    0.0,
        "status":         status,
        "dibuat_oleh":    session.get("admin_username", "—"),
        "tipe":           "reservasi",
    })

    flash(
        f"Reservasi untuk '{nama_pelanggan}' pada {tanggal} pukul {waktu} "
        f"berhasil dibuat dengan status '{status}'.",
        "success"
    )
    return redirect(url_for("kelola_reservasi"))


# ── Sub-actions: Approve / Reject / Delete reservations

@app.route("/kelola_reservasi/setujui/<reservasi_id>", methods=["POST"])
@login_required
def setujui_reservasi(reservasi_id):
    """Mark reservation as Disetujui."""
    Reservasi.update_one(
        {"_id": ObjectId(reservasi_id)},
        {"$set": {"status": "Disetujui"}}
    )
    flash("Reservasi berhasil disetujui.", "success")
    return redirect(url_for("kelola_reservasi"))


@app.route("/kelola_reservasi/tolak/<reservasi_id>", methods=["POST"])
@login_required
def tolak_reservasi(reservasi_id):
    """Mark reservation as Ditolak."""
    Reservasi.update_one(
        {"_id": ObjectId(reservasi_id)},
        {"$set": {"status": "Ditolak"}}
    )
    flash("Reservasi berhasil ditolak.", "warning")
    return redirect(url_for("kelola_reservasi"))


@app.route("/kelola_reservasi/hapus/<reservasi_id>", methods=["POST"])
@login_required
def hapus_reservasi(reservasi_id):
    """Permanently delete a reservation or transaction record."""
    result = Reservasi.find_one_and_delete({"_id": ObjectId(reservasi_id)})
    if result:
        flash(f"Data atas nama '{result['nama_pelanggan']}' berhasil dihapus.", "success")
    else:
        flash("Data tidak ditemukan.", "danger")
    return redirect(url_for("kelola_reservasi"))


# =============================================================================
# MANAJEMEN RESTORAN — Menu CRUD  (/kelola_menu)
# =============================================================================

@app.route("/kelola_menu")
@login_required
def kelola_menu():
    """List all menu items. Part of Manajemen Restoran."""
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
        "kategori": kategori,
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
    """Delete a menu item."""
    result = Menu.find_one_and_delete({"_id": ObjectId(menu_id)})
    if result:
        flash(f"Menu '{result['nama']}' berhasil dihapus.", "success")
    else:
        flash("Menu tidak ditemukan.", "danger")
    return redirect(url_for("kelola_menu"))


# =============================================================================
# MANAJEMEN RESTORAN — Table CRUD  (/kelola_meja)
# =============================================================================

@app.route("/kelola_meja")
@login_required
def kelola_meja():
    """List all tables. Part of Manajemen Restoran."""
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

    if Meja.find_one({"nomor": nomor}):
        flash(f"Meja nomor {nomor} sudah ada.", "warning")
        return redirect(url_for("kelola_meja"))

    Meja.insert_one({
        "nomor":     nomor,
        "kapasitas": int(kapasitas),
        "status":    status if status in ["Tersedia", "Tidak tersedia"] else "Tersedia",
    })
    flash(f"Meja {nomor} berhasil ditambahkan.", "success")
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
                "status":    status if status in ["Tersedia", "Tidak tersedia"] else "Tersedia",
            }}
        )
        flash(f"Meja {nomor} berhasil diperbarui.", "success")
        return redirect(url_for("kelola_meja"))

    return render_template("kelola_meja.html",
                           tables=list(Meja.find()),
                           edit_table=table)


@app.route("/kelola_meja/hapus/<meja_id>", methods=["POST"])
@login_required
def hapus_meja(meja_id):
    """Delete a table."""
    result = Meja.find_one_and_delete({"_id": ObjectId(meja_id)})
    if result:
        flash(f"Meja {result['nomor']} berhasil dihapus.", "success")
    else:
        flash("Meja tidak ditemukan.", "danger")
    return redirect(url_for("kelola_meja"))


# =============================================================================
# RIWAYAT TRANSAKSI — Cashier Transaction History (/riwayat_transaksi)
# =============================================================================
@app.route("/riwayat_transaksi")
@login_required
def riwayat_transaksi():
    """
    GET — Fetch all completed transactions (status: 'Selesai'), sorted by date descending.
    """
    riwayat = list(Riwayat.find({"status": "Selesai"}).sort([("tanggal", -1), ("waktu", -1)]))
    
    # Enrich with table numbers
    for res in riwayat:
        if "meja_id" in res and res["meja_id"]:
            try:
                meja = Meja.find_one({"_id": ObjectId(res["meja_id"])})
                res["nomor_meja"] = meja["nomor"] if meja else "N/A"
            except Exception:
                res["nomor_meja"] = "N/A"
        else:
            res["nomor_meja"] = "Takeaway"
            
    return render_template("riwayat_transaksi.html", riwayat=riwayat)

# =============================================================================
# SELESAIKAN MEJA — Clear table and finish transaction
# =============================================================================

@app.route("/selesaikan_meja/<reservasi_id>", methods=["POST"])
@login_required
def selesaikan_meja(reservasi_id):
    try:
        res_oid = ObjectId(reservasi_id)
        doc = Reservasi.find_one({"_id": res_oid, "status": "Terisi"})
        if doc:
            # Update fields for archiving
            doc["status"] = "Selesai"
            doc["checkout_at"] = datetime.now().isoformat()
            
            # Move to Riwayat collection
            Riwayat.insert_one(doc)
            Reservasi.delete_one({"_id": res_oid})
            
            flash("Meja telah diselesaikan. Transaksi masuk ke Riwayat Pembelian.", "success")
        else:
            flash("Reservasi tidak ditemukan atau status bukan 'Terisi'.", "danger")
    except Exception:
        flash("ID reservasi tidak valid.", "danger")
    
    return redirect(url_for("kelola_reservasi"))

# =============================================================================
# HAPUS SEMUA RIWAYAT — Clear all completed transactions
# =============================================================================

@app.route("/hapus_semua_riwayat", methods=["POST"])
@login_required
def hapus_semua_riwayat():
    """Hapus permanen semua data reservasi yang statusnya 'Selesai' dari koleksi Riwayat."""
    result = Riwayat.delete_many({"status": "Selesai"})
    flash(f"Berhasil menghapus {result.deleted_count} riwayat transaksi.", "success")
    return redirect(url_for("riwayat_transaksi"))

# =============================================================================
# Entry Point
# =============================================================================
if __name__ == "__main__":
    seed_admin()          # Create default cashier account if none exists
    app.run(debug=True, port=5000)   # Set debug=False in production
