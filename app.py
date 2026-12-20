from __future__ import annotations

import mimetypes
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)


ALLOWED_EXTENSIONS = {
    ".jpg": "photo",
    ".jpeg": "photo",
    ".png": "photo",
    ".gif": "photo",
    ".webp": "photo",
    ".avif": "photo",
    ".mp4": "video",
    ".m4v": "video",
    ".webm": "video",
    ".ogv": "video",
}
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "local-media-library-change-me"),
        MEDIA_ROOT=os.environ.get(
            "MEDIA_ROOT", str(Path.home() / ".local" / "share" / "ruangmedia")
        ),
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES,
    )
    if test_config:
        app.config.update(test_config)

    media_root = Path(app.config["MEDIA_ROOT"])
    media_dir = media_root / "files"
    media_dir.mkdir(parents=True, exist_ok=True)
    app.config["MEDIA_DIR"] = str(media_dir)
    app.config["DATABASE"] = str(media_root / "library.sqlite3")

    def connect_db() -> sqlite3.Connection:
        connection = sqlite3.connect(app.config["DATABASE"])
        connection.row_factory = sqlite3.Row
        return connection

    def initialize_db() -> None:
        with closing(connect_db()) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS media (
                        id TEXT PRIMARY KEY,
                        stored_name TEXT NOT NULL UNIQUE,
                        original_name TEXT NOT NULL,
                        media_type TEXT NOT NULL CHECK(media_type IN ('photo', 'video')),
                        mime_type TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL,
                        album TEXT NOT NULL,
                        uploaded_at TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_media_uploaded_at ON media(uploaded_at DESC)"
                )

    initialize_db()

    @app.before_request
    def reject_cross_origin_writes():
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("Origin")
            expected_origin = request.host_url.rstrip("/")
            if origin and origin.rstrip("/") != expected_origin:
                abort(403)
            if request.headers.get("Sec-Fetch-Site") == "cross-site":
                abort(403)

    def get_db() -> sqlite3.Connection:
        if "db" not in g:
            g.db = connect_db()
        return g.db

    @app.teardown_appcontext
    def close_db(_error: Exception | None = None) -> None:
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    def fetch_items(media_type: str = "", query: str = "", album: str = "") -> list[sqlite3.Row]:
        clauses: list[str] = []
        values: list[str] = []
        if media_type in {"photo", "video"}:
            clauses.append("media_type = ?")
            values.append(media_type)
        if query:
            clauses.append("(lower(original_name) LIKE ? OR lower(album) LIKE ?)")
            wildcard = f"%{query.lower()}%"
            values.extend((wildcard, wildcard))
        if album:
            clauses.append("album = ?")
            values.append(album)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return get_db().execute(
            f"SELECT * FROM media {where} ORDER BY uploaded_at DESC, rowid DESC", values
        ).fetchall()

    @app.get("/")
    def index():
        media_type = request.args.get("type", "")
        query = request.args.get("q", "").strip()[:120]
        album = request.args.get("album", "").strip()[:80]
        items = fetch_items(media_type, query, album)
        albums = [
            row[0]
            for row in get_db()
            .execute("SELECT DISTINCT album FROM media ORDER BY lower(album)")
            .fetchall()
        ]
        counts = get_db().execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN media_type='video' THEN 1 ELSE 0 END) AS videos, "
            "SUM(CASE WHEN media_type='photo' THEN 1 ELSE 0 END) AS photos FROM media"
        ).fetchone()
        return render_template(
            "index.html",
            items=items,
            albums=albums,
            selected_type=media_type,
            selected_album=album,
            query=query,
            counts={key: (counts[key] or 0) for key in ("total", "videos", "photos")},
        )

    @app.get("/api/media")
    def list_media():
        items = fetch_items(
            request.args.get("type", ""),
            request.args.get("q", "").strip()[:120],
            request.args.get("album", "").strip()[:80],
        )
        return jsonify(
            items=[
                {
                    "id": item["id"],
                    "name": item["original_name"],
                    "media_type": item["media_type"],
                    "mime_type": item["mime_type"],
                    "size_bytes": item["size_bytes"],
                    "album": item["album"],
                    "uploaded_at": item["uploaded_at"],
                    "url": url_for("media_file", media_id=item["id"]),
                }
                for item in items
            ]
        )

    @app.post("/upload")
    def upload():
        uploads = [file for file in request.files.getlist("files") if file and file.filename]
        if not uploads:
            abort(400, description="Pilih minimal satu foto atau video untuk diunggah.")

        prepared: list[tuple[object, str, str, str, str]] = []
        for file in uploads:
            original_name = file.filename.replace("\\", "/").rsplit("/", 1)[-1][:255]
            extension = Path(original_name).suffix.lower()
            media_type = ALLOWED_EXTENSIONS.get(extension)
            if not media_type:
                abort(400, description=f"Format file tidak didukung: {original_name}")
            mime_type = mimetypes.guess_type(original_name)[0] or "application/octet-stream"
            prepared.append((file, original_name, extension, media_type, mime_type))

        album = request.form.get("album", "").strip()[:80] or "Tanpa album"
        saved_paths: list[Path] = []
        connection = get_db()
        try:
            with connection:
                for file, original_name, extension, media_type, mime_type in prepared:
                    media_id = uuid.uuid4().hex
                    stored_name = f"{media_id}{extension}"
                    destination = Path(app.config["MEDIA_DIR"]) / stored_name
                    file.save(destination)
                    saved_paths.append(destination)
                    connection.execute(
                        "INSERT INTO media "
                        "(id, stored_name, original_name, media_type, mime_type, size_bytes, album, uploaded_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            media_id,
                            stored_name,
                            original_name,
                            media_type,
                            mime_type,
                            destination.stat().st_size,
                            album,
                            datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        ),
                    )
        except Exception:
            for saved_path in saved_paths:
                saved_path.unlink(missing_ok=True)
            raise

        flash(f"{len(prepared)} file berhasil disimpan ke album “{album}”.", "success")
        return redirect(url_for("index", album=album))

    @app.post("/media/<media_id>/rename")
    def rename_media(media_id: str):
        connection = get_db()
        item = connection.execute(
            "SELECT original_name FROM media WHERE id = ?", (media_id,)
        ).fetchone()
        if item is None:
            abort(404)

        new_stem = request.form.get("name", "").strip()
        if not new_stem or len(new_stem) > 240:
            abort(400, description="Nama baru wajib diisi dan maksimal 240 karakter.")
        if "/" in new_stem or chr(92) in new_stem or any(ord(char) < 32 for char in new_stem):
            abort(400, description="Nama file tidak boleh memuat path atau karakter kontrol.")

        extension = Path(item["original_name"]).suffix
        candidate_extension = Path(new_stem).suffix.lower()
        if candidate_extension in ALLOWED_EXTENSIONS:
            if candidate_extension != extension.lower():
                abort(400, description="Ekstensi file tidak dapat diubah.")
            new_stem = new_stem[: -len(extension)]
        if not new_stem:
            abort(400, description="Nama file tidak boleh kosong.")
        new_name = f"{new_stem}{extension}"
        with connection:
            connection.execute(
                "UPDATE media SET original_name = ? WHERE id = ?", (new_name, media_id)
            )
        flash(f"Nama file diubah menjadi “{new_name}”.", "success")
        return redirect(url_for("index"))

    @app.post("/media/<media_id>/delete")
    def delete_media(media_id: str):
        connection = get_db()
        item = connection.execute(
            "SELECT stored_name, original_name FROM media WHERE id = ?", (media_id,)
        ).fetchone()
        if item is None:
            abort(404)

        media_path = Path(app.config["MEDIA_DIR"]) / item["stored_name"]
        tombstone = media_path.with_name(f".{uuid.uuid4().hex}.deleting")
        moved_to_tombstone = media_path.exists()
        if moved_to_tombstone:
            media_path.replace(tombstone)
        try:
            with connection:
                connection.execute("DELETE FROM media WHERE id = ?", (media_id,))
        except Exception:
            if moved_to_tombstone and tombstone.exists():
                tombstone.replace(media_path)
            raise
        if moved_to_tombstone:
            tombstone.unlink(missing_ok=True)

        flash(f"“{item['original_name']}” dihapus.", "success")
        return redirect(url_for("index"))

    @app.get("/media/<media_id>")
    def media_file(media_id: str):
        item = get_db().execute(
            "SELECT stored_name, original_name, mime_type FROM media WHERE id = ?", (media_id,)
        ).fetchone()
        if item is None:
            abort(404)
        response = send_from_directory(
            app.config["MEDIA_DIR"],
            item["stored_name"],
            mimetype=item["mime_type"],
            as_attachment=False,
            download_name=item["original_name"],
            conditional=True,
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.errorhandler(413)
    def too_large(_error):
        return "File terlalu besar. Batas upload adalah 2 GB per permintaan.", 413

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
