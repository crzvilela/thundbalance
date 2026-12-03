"""The landing images in the database (uploaded_files): storing an upload with its copies for phones, cleaning the ones nothing uses any more,
optimising the heavy ones uploaded before images.py existed (with undo), and counting the space they take.

* An upload of the editor is a row with kind = 'landing' and its smaller copies are rows with variant_of = <the name of the image>.
* Cleaning (daily job, data_retention.py): a landing image that NO version of the landing content mentions (draft, published, backups) for
  more than a day is removed together with its copies. Images of clients (profile photos) and older uploads are never touched by it.
* Optimising an old image keeps its name (same address, same look); the original goes to uploaded_files_backup until the admin confirms
  or undoes it.
Nothing here logs a name of a person or the content of a file: only counts.
"""
import logging
import os
import uuid

from fastapi import Depends, HTTPException
from typing import Annotated

from pydantic import Field

from api_models import In
from starlette.concurrency import run_in_threadpool

import images
from database import get_connection

logger = logging.getLogger("thundbalance.images")

HEAVY_BYTES = 1024 * 1024                       # the tool lists the images above 1 MB
KEEP_UNUSED_HOURS = 24                          # a fresh upload not yet saved in the draft is never removed


def warn_bytes():
    try:
        return max(1, int(os.getenv("IMAGE_STORAGE_WARN_MB", "500"))) * 1024 * 1024
    except ValueError:
        return 500 * 1024 * 1024


def _db():
    conn = get_connection()
    return conn, conn.cursor()


def ensure_schema():
    conn, cursor = _db()
    try:
        cursor.execute("ALTER TABLE IF EXISTS uploaded_files ADD COLUMN IF NOT EXISTS kind TEXT")
        cursor.execute("ALTER TABLE IF EXISTS uploaded_files ADD COLUMN IF NOT EXISTS variant_of TEXT")
        cursor.execute("CREATE INDEX IF NOT EXISTS uploaded_files_variant_of ON uploaded_files (variant_of)")
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS uploaded_files_backup (
                name TEXT PRIMARY KEY,
                content_type TEXT NOT NULL,
                data BYTEA NOT NULL,
                size INTEGER NOT NULL,
                saved_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.commit()
    finally:
        cursor.close()
        conn.close()


_ready = False


def _ensure_once():
    global _ready
    if not _ready:
        import web_safety
        web_safety.ensure_upload_table()
        ensure_schema()
        _ready = True


def _type_of(extension):
    return {".webp": "image/webp", ".jpg": "image/jpeg", ".gif": "image/gif", ".png": "image/png"}.get(extension, "application/octet-stream")


def store(result):
    """Saves a processed landing image and its copies in ONE transaction. Returns what the editor keeps about it."""
    _ensure_once()
    stem = uuid.uuid4().hex
    name = f"{stem}{result['extension']}"
    rows = [(name, result["data"], None)] + [(f"{stem}-{width}{result['extension']}", data, name) for width, data in result["variants"]]
    conn, cursor = _db()
    try:
        for row_name, data, parent in rows:
            cursor.execute(
                "INSERT INTO uploaded_files (name, content_type, data, size, kind, variant_of) VALUES (%s, %s, %s, %s, 'landing', %s)",
                (row_name, _type_of(result["extension"]), data, len(data), parent),
            )
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    width, height = result["size"]
    return {
        "url": f"/uploads/{name}", "width": width, "height": height, "bytes": len(result["data"]),
        "variants": [{"width": w, "url": f"/uploads/{stem}-{w}{result['extension']}"} for w, _ in result["variants"]],
        "color": result["color"], "lqip": result["lqip"],
    }


def _referenced_text(cursor):
    """Everything that may point at a landing image: every stored version of the landing content (and the logo of the e-mails)."""
    cursor.execute("SELECT content::text FROM landing_page_content")
    return "\n".join(row[0] for row in cursor.fetchall()) + "\n" + os.getenv("EMAIL_LOGO_URL", "")


def cleanup_unused(hours=KEEP_UNUSED_HOURS):
    """Removes the landing images (and their copies) that no version of the content mentions any more. Returns how many rows went."""
    _ensure_once()
    conn, cursor = _db()
    try:
        text = _referenced_text(cursor)
        cursor.execute(
            "SELECT name FROM uploaded_files WHERE kind = 'landing' AND variant_of IS NULL AND created_at < NOW() - make_interval(hours => %s)",
            (hours,),
        )
        unused = [name for (name,) in cursor.fetchall() if name not in text]
        removed = 0
        if unused:
            cursor.execute("DELETE FROM uploaded_files WHERE kind = 'landing' AND (name = ANY(%s) OR variant_of = ANY(%s))", (unused, unused))
            removed = cursor.rowcount
        # copies whose image went some other way (a manual delete): nothing can show them
        cursor.execute("DELETE FROM uploaded_files c WHERE c.variant_of IS NOT NULL AND NOT EXISTS (SELECT 1 FROM uploaded_files p WHERE p.name = c.variant_of)")
        removed += cursor.rowcount
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    if removed:
        logger.info("unused landing images removed: %d rows", removed)
    return removed


def usage():
    _ensure_once()
    conn, cursor = _db()
    try:
        cursor.execute("SELECT COALESCE(SUM(size), 0), COUNT(*) FROM uploaded_files")
        total, count = cursor.fetchone()
        cursor.execute("SELECT COALESCE(SUM(size), 0) FROM uploaded_files_backup")
        backups = cursor.fetchone()[0]
    finally:
        cursor.close()
        conn.close()
    limit = warn_bytes()
    return {"total_bytes": int(total) + int(backups), "files": count, "warn_bytes": limit, "warning": int(total) + int(backups) >= limit}


def heavy_images():
    _ensure_once()
    conn, cursor = _db()
    try:
        cursor.execute(
            "SELECT name, size, content_type, created_at, owner_user_id IS NOT NULL FROM uploaded_files "
            "WHERE size > %s AND content_type LIKE 'image/%%' AND variant_of IS NULL ORDER BY size DESC LIMIT 200",
            (HEAVY_BYTES,),
        )
        items = [{"name": n, "size": s, "content_type": c, "created_at": d.isoformat() if d else None, "profile_photo": p} for n, s, c, d, p in cursor.fetchall()]
        cursor.execute("SELECT b.name, b.size, COALESCE(f.size, 0) FROM uploaded_files_backup b LEFT JOIN uploaded_files f ON f.name = b.name ORDER BY b.saved_at")
        pending = [{"name": n, "before": s, "after": a} for n, s, a in cursor.fetchall()]
    finally:
        cursor.close()
        conn.close()
    return {"items": items, "pending": pending, **usage()}


def _optimize_one(name):
    """Processes one stored image again (same name: the address and the look stay). The original is kept in the backup table."""
    conn, cursor = _db()
    try:
        cursor.execute("SELECT content_type, data FROM uploaded_files WHERE name = %s", (name,))
        row = cursor.fetchone()
    finally:
        cursor.close()
        conn.close()
    if not row:
        return {"name": name, "status": "missing"}
    content_type, original = row[0], bytes(row[1])
    path = None
    try:
        import tempfile
        handle, path = tempfile.mkstemp(prefix="upload-", suffix=".img")
        with os.fdopen(handle, "wb") as output:
            output.write(original)
        result = images.process_in_turn(path, "background")
    except HTTPException as error:
        return {"name": name, "status": "skipped", "code": (error.detail or {}).get("code") if isinstance(error.detail, dict) else None}
    finally:
        if path:
            images.remove(path)
    if result["extension"] == ".gif" or len(result["data"]) >= len(original):
        return {"name": name, "status": "skipped", "code": "not_smaller"}
    conn, cursor = _db()
    try:
        cursor.execute(
            "INSERT INTO uploaded_files_backup (name, content_type, data, size) VALUES (%s, %s, %s, %s) ON CONFLICT (name) DO NOTHING",
            (name, content_type, original, len(original)),
        )
        cursor.execute("UPDATE uploaded_files SET content_type = %s, data = %s, size = %s WHERE name = %s",
                       (_type_of(result["extension"]), result["data"], len(result["data"]), name))
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    return {"name": name, "status": "optimized", "before": len(original), "after": len(result["data"])}


def undo(names):
    conn, cursor = _db()
    try:
        cursor.execute(
            "UPDATE uploaded_files f SET content_type = b.content_type, data = b.data, size = b.size FROM uploaded_files_backup b "
            "WHERE f.name = b.name AND b.name = ANY(%s)", (names,))
        restored = cursor.rowcount
        cursor.execute("DELETE FROM uploaded_files_backup WHERE name = ANY(%s)", (names,))
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    return restored


def confirm(names):
    conn, cursor = _db()
    try:
        cursor.execute("DELETE FROM uploaded_files_backup WHERE name = ANY(%s)", (names,))
        kept = cursor.rowcount
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    return kept


class NamesPayload(In):
    names: list[Annotated[str, Field(max_length=120)]] = Field(min_length=1, max_length=200)


def _clean_names(names):
    clean = [name for name in names if name and "/" not in name and "\\" not in name and not name.startswith(".") and len(name) <= 120]
    if not clean:
        raise HTTPException(status_code=422, detail={"code": "invalid_names", "message": "Nombres no válidos. / Invalid names."})
    return clean


def register_image_routes(app, require_admin):
    admin = [Depends(require_admin)]

    @app.on_event("startup")
    def _ensure_image_tables():
        try:
            ensure_schema()
        except Exception as error:  # noqa: BLE001
            logger.error("image tables could not be prepared: %s", type(error).__name__)

    @app.get("/admin/images", dependencies=admin)
    def list_heavy_images():
        return heavy_images()

    @app.get("/admin/images/usage", dependencies=admin)
    def image_usage():
        return usage()

    @app.post("/admin/images/optimize", dependencies=admin)
    async def optimize_images(payload: NamesPayload):
        results = []
        for name in _clean_names(payload.names):                          # one after the other: two at most even with other uploads
            results.append(await run_in_threadpool(_optimize_one, name))
        saved = sum(item["before"] - item["after"] for item in results if item["status"] == "optimized")
        return {"results": results, "saved_bytes": saved}

    @app.post("/admin/images/undo", dependencies=admin)
    def undo_images(payload: NamesPayload):
        return {"restored": undo(_clean_names(payload.names))}

    @app.post("/admin/images/confirm", dependencies=admin)
    def confirm_images(payload: NamesPayload):
        return {"confirmed": confirm(_clean_names(payload.names))}
