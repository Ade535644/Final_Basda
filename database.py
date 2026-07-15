# =============================================================================
# database.py
# Handles all MongoDB connection setup and exposes the app's collections.
# =============================================================================

from pymongo import MongoClient

# ---------------------------------------------------------------------------
# Connection Configuration
# ---------------------------------------------------------------------------
# Update MONGO_URI if your MongoDB instance runs on a different host/port,
# or if you need authentication credentials
# (e.g. "mongodb://user:password@host:port/").
MONGO_URI = "mongodb://localhost:27017/"
DB_NAME   = "restaurant_db"

# ---------------------------------------------------------------------------
# Client & Database Initialisation
# ---------------------------------------------------------------------------
client = MongoClient(MONGO_URI)
db     = client[DB_NAME]

# ---------------------------------------------------------------------------
# Collection Definitions
# ---------------------------------------------------------------------------
# Each variable below is a pymongo.collection.Collection object and can be
# used directly for CRUD operations (find, insert_one, update_one, …).

# Admin collection — stores admin login credentials.
# Expected document shape:
#   { "username": str, "password": str (hashed) }
Admin = db["Admin"]

# Menu collection — stores restaurant menu items.
# Expected document shape:
#   { "nama": str, "harga": float/int, "kategori": str }
Menu = db["Menu"]

# Meja (Table) collection — stores restaurant table information.
# Expected document shape:
#   { "nomor": int/str, "kapasitas": int,
#     "status": "Tersedia" | "Tidak tersedia" }
Meja = db["Meja"]

# Reservasi collection — stores customer table reservations.
# Expected document shape:
#   { "nama_pelanggan": str, "tanggal": str, "waktu": str,
#     "jumlah_tamu": int, "meja_id": ObjectId (ref Meja),
#     "catatan": str, "status": "Menunggu" | "Disetujui" | "Ditolak" }
Reservasi = db["Reservasi"]

# Riwayat collection — stores completed POS transactions and past reservations.
# Expected document shape: matches Reservasi, but archived.
Riwayat = db["RiwayatTransaksi"]
