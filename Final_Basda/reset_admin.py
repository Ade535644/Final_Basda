# =============================================================================
# reset_admin.py
# Standalone utility script to reset the Admin collection in MongoDB.
#
# Usage:
#   python reset_admin.py
#
# Requirements:
#   pip install pymongo werkzeug
# =============================================================================

from pymongo import MongoClient
from werkzeug.security import generate_password_hash

# ---------------------------------------------------------------------------
# Configuration — update these if your setup differs
# ---------------------------------------------------------------------------
MONGO_URI  = "mongodb://localhost:27017/"
DB_NAME    = "restaurant_db"
COLLECTION = "Admin"

NEW_USERNAME = "admin"
NEW_PASSWORD = "admin123"

# ---------------------------------------------------------------------------
# Main Reset Logic
# ---------------------------------------------------------------------------
def reset_admin():
    # 1. Connect to MongoDB
    print(f"[*] Connecting to MongoDB at {MONGO_URI} ...")
    client = MongoClient(MONGO_URI)
    db     = client[DB_NAME]
    admin_col = db[COLLECTION]

    # 2. Delete all existing admin documents
    delete_result = admin_col.delete_many({})
    print(f"[*] Deleted {delete_result.deleted_count} existing document(s) from '{COLLECTION}' collection.")

    # 3. Hash the new password using Werkzeug
    hashed_password = generate_password_hash(NEW_PASSWORD)
    print(f"[*] Password hashed successfully.")

    # 4. Insert the new admin document
    new_admin = {
        "username": NEW_USERNAME,
        "password": hashed_password
    }
    insert_result = admin_col.insert_one(new_admin)

    # 5. Confirm success
    print()
    print("=" * 50)
    print("  ✅ Admin account reset successfully!")
    print("=" * 50)
    print(f"  Database   : {DB_NAME}")
    print(f"  Collection : {COLLECTION}")
    print(f"  Username   : {NEW_USERNAME}")
    print(f"  Password   : {NEW_PASSWORD}")
    print(f"  Document ID: {insert_result.inserted_id}")
    print("=" * 50)
    print()
    print("You can now log in at /login with the credentials above.")

    client.close()

if __name__ == "__main__":
    reset_admin()
