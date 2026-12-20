import io
import tempfile
import unittest
from pathlib import Path

from app import create_app


class MediaLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app({"TESTING": True, "MEDIA_ROOT": self.temp_dir.name})
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def upload(self, filename, contents, album=""):
        return self.client.post(
            "/upload",
            data={"album": album, "files": (io.BytesIO(contents), filename)},
            content_type="multipart/form-data",
            follow_redirects=True,
        )

    def test_photo_upload_is_listed_and_served_inline(self):
        response = self.upload("pemandangan.jpg", b"fake-jpeg-bytes", "Liburan")
        self.assertEqual(response.status_code, 200)
        self.assertIn("pemandangan.jpg".encode(), response.data)

        items = self.client.get("/api/media").get_json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["media_type"], "photo")
        self.assertEqual(items[0]["album"], "Liburan")

        media = self.client.get(f"/media/{items[0]['id']}")
        self.assertEqual(media.status_code, 200)
        self.assertEqual(media.data, b"fake-jpeg-bytes")
        self.assertEqual(media.mimetype, "image/jpeg")
        self.assertTrue(media.headers["Content-Disposition"].startswith("inline;"))
        media.close()

    def test_video_upload_is_classified_and_searchable(self):
        self.upload("demo.mp4", b"fake-video-bytes", "Keluarga")
        items = self.client.get("/api/media?type=video&q=keluarga").get_json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["media_type"], "video")
        self.assertEqual(items[0]["album"], "Keluarga")

    def test_unsupported_file_is_rejected_without_saving(self):
        response = self.upload("malware.exe", b"not-media")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/api/media").get_json()["items"], [])

    def test_rename_changes_name_preserves_extension_and_keeps_media(self):
        self.upload("sunset.jpg", b"image-bytes", "Liburan")
        item = self.client.get("/api/media").get_json()["items"][0]

        response = self.client.post(
            f"/media/{item['id']}/rename", data={"name": "Golden.Hour"}, follow_redirects=True
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Golden.Hour.jpg", response.data)
        renamed = self.client.get("/api/media").get_json()["items"][0]
        self.assertEqual(renamed["name"], "Golden.Hour.jpg")
        media = self.client.get(renamed["url"])
        self.assertEqual(media.data, b"image-bytes")
        media.close()

    def test_rename_rejects_empty_paths_and_extension_changes(self):
        self.upload("sunset.jpg", b"image-bytes")
        item = self.client.get("/api/media").get_json()["items"][0]

        for invalid_name in ("", "../escape", ".." + chr(92) + "escape", "renamed.png"):
            with self.subTest(name=invalid_name):
                response = self.client.post(
                    f"/media/{item['id']}/rename", data={"name": invalid_name}
                )
                self.assertEqual(response.status_code, 400)

        unchanged = self.client.get("/api/media").get_json()["items"][0]
        self.assertEqual(unchanged["name"], "sunset.jpg")

    def test_delete_removes_media_file_and_metadata(self):
        self.upload("delete-me.jpg", b"image-to-delete", "Temporary")
        item = self.client.get("/api/media").get_json()["items"][0]
        stored_file = Path(self.temp_dir.name) / "files" / f"{item['id']}.jpg"
        self.assertTrue(stored_file.is_file())

        response = self.client.post(
            f"/media/{item['id']}/delete", follow_redirects=True
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/media").get_json()["items"], [])
        self.assertFalse(stored_file.exists())
        self.assertEqual(self.client.get(item["url"]).status_code, 404)

    def test_each_media_card_shows_rename_and_delete_controls(self):
        self.upload("controls.jpg", b"image-bytes")
        item = self.client.get("/api/media").get_json()["items"][0]

        page = self.client.get("/")

        self.assertIn(b"Kelola file", page.data)
        self.assertIn(f"/media/{item['id']}/rename".encode(), page.data)
        self.assertIn(f"/media/{item['id']}/delete".encode(), page.data)

    def test_cross_origin_delete_is_rejected(self):
        self.upload("protected.jpg", b"keep-me")
        item = self.client.get("/api/media").get_json()["items"][0]

        response = self.client.post(
            f"/media/{item['id']}/delete", headers={"Origin": "https://evil.example"}
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(len(self.client.get("/api/media").get_json()["items"]), 1)

    def test_health_endpoint(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
