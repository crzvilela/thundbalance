"""The upload of a landing image (images.py and POST /landing-page/upload-image):

    python -m unittest test_images -v

A heavy phone photo is accepted and stored light, without metadata, turned the right way; what is not a usable image or is too big is refused
without being stored; at most two are processed at a time; the stored image is served with long cache headers and an ETag.
"""
import io
import threading
import time
import unittest
from unittest import mock

import testsafety
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

import images
import landing_images
import main
import web_safety
from database import get_connection

MB = 1024 * 1024
PATH = "/landing-page/upload-image"


def encode(image, kind, **options):
    output = io.BytesIO()
    image.save(output, kind, **options)
    return output.getvalue()


def smooth(width, height):
    """A picture that compresses well (a gradient), to check sizes without the weight getting in the way."""
    return encode(Image.linear_gradient("L").resize((width, height)).convert("RGB"), "JPEG", quality=92)


def photo(width=1400, height=1050, **options):
    """A "photograph": noise, so it does not compress to nothing."""
    return encode(Image.effect_noise((width, height), 80).convert("RGB"), "JPEG", quality=95, **options)


def padded(data, size):
    return data + b"\0" * (size - len(data))            # bytes after the end of a JPEG are ignored by the readers


def sql(query, args=()):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(query, args or None)
    rows = cur.fetchall() if cur.description else []
    conn.commit()
    conn.close()
    return rows


class UploadBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        testsafety.require_local_database()
        web_safety.ensure_upload_table()
        landing_images.ensure_schema()
        cls.http = TestClient(main.app, raise_server_exceptions=False)
        cls.photo = photo()

    def setUp(self):
        main.app.dependency_overrides[main.require_admin] = lambda: {"email": main.ADMIN_EMAIL, "sub": "uid-admin"}
        self.addCleanup(main.app.dependency_overrides.clear)
        self.before = {row[0] for row in sql("SELECT name FROM uploaded_files")}

    def tearDown(self):
        for name in self.new_names():
            sql("DELETE FROM uploaded_files WHERE name = %s", (name,))

    def new_names(self):
        return {row[0] for row in sql("SELECT name FROM uploaded_files")} - self.before

    def send(self, data, name="foto.jpg", slot="background"):
        return self.http.post(PATH, files={"file": (name, io.BytesIO(data), "application/octet-stream")}, data={"slot": slot})

    def stored(self, answer):
        assert answer.status_code == 200, answer.text
        name = answer.json()["url"].rsplit("/", 1)[-1]
        data = bytes(sql("SELECT data FROM uploaded_files WHERE name = %s", (name,))[0][0])
        return name, data, Image.open(io.BytesIO(data))


class Upload(UploadBase):
    def test_photos_of_3_8_and_15_mb_are_accepted_and_stored_light(self):
        self.assertLess(len(self.photo), 3 * MB)
        for size in (3 * MB, 8 * MB, 15 * MB):
            answer = self.send(padded(self.photo, size))
            self.assertEqual(answer.status_code, 200, answer.text)
            name, data, image = self.stored(answer)
            self.assertEqual((image.format, name.endswith(".webp")), ("WEBP", True))
            self.assertLessEqual(len(data), images.CEILING_BYTES)
            self.assertLessEqual(max(image.size), 2560)
            self.assertEqual(answer.json()["original_bytes"], size)
            self.assertEqual(answer.json()["bytes"], len(data))
            self.assertNotIn("foto", name)                                           # the name sent is never used

    def test_each_place_has_its_own_size_and_a_small_image_is_not_made_bigger(self):
        big = smooth(3200, 2000)
        for slot, side in (("background", 2560), ("card", 1200), ("logo", 800), ("unknown", 1200)):
            self.assertEqual(max(self.stored(self.send(big, slot=slot))[2].size), side, slot)
        self.assertEqual(self.stored(self.send(smooth(300, 200)))[2].size, (300, 200))

    def test_over_15_mb_is_refused_with_413_with_or_without_content_length(self):
        answer = self.send(padded(self.photo, 16 * MB))
        self.assertEqual((answer.status_code, answer.json()["detail"]["code"]), (413, "too_large"))
        boundary = "xx"
        head = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode()

        def chunks():
            yield head + self.photo
            for _ in range(17):
                yield b"\0" * MB
            yield f"\r\n--{boundary}--\r\n".encode()

        answer = self.http.post(PATH, content=chunks(), headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        self.assertEqual(answer.status_code, 413, answer.text)
        self.assertEqual(self.new_names(), set())

    def test_the_limit_applies_before_the_login_is_checked_and_nobody_else_can_upload(self):
        main.app.dependency_overrides.clear()
        self.assertEqual(self.send(padded(self.photo, 16 * MB)).status_code, 413)
        self.assertIn(self.send(self.photo).status_code, (401, 403))
        self.assertEqual(self.new_names(), set())

    def test_a_file_that_is_not_an_image_is_refused_whatever_its_name(self):
        for data, name, code in ((b"not an image at all", "foto.jpg", "unsupported_format"),
                                 (b"\x00\x00\x00\x18ftypheic" + b"0" * 100, "foto.heic", "unsupported_format"),
                                 (b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>", "a.png", "unsupported_format"),
                                 (b"\xff\xd8\xff\xe0" + b"junk" * 50, "a.jpg", "broken_image"),
                                 (self.photo[:2000], "a.jpg", "broken_image")):
            answer = self.send(data, name)
            self.assertIn(answer.status_code, (400, 415), name)
            self.assertEqual(answer.json()["detail"]["code"], code, name)
        self.assertEqual(self.new_names(), set())

    def test_the_metadata_with_the_gps_position_never_stays_and_the_orientation_is_applied(self):
        exif = Image.Exif()
        exif[0x0112] = 6                                     # "turn 90 degrees": the camera was held upright
        exif[0x010F] = "SecretPhoneMaker"
        exif[0x8825] = {1: "N", 2: (41.0, 24.0, 17.0)}       # GPS
        data = encode(Image.effect_noise((400, 200), 80).convert("RGB"), "JPEG", exif=exif)
        self.assertIn(b"SecretPhoneMaker", data)
        answer = self.send(data)
        _, stored, image = self.stored(answer)
        self.assertEqual(image.size, (200, 400))
        self.assertEqual((answer.json()["width"], answer.json()["height"]), (200, 400))
        self.assertNotIn(b"SecretPhoneMaker", stored)
        self.assertEqual(dict(image.getexif()), {})
        for key in ("exif", "xmp", "icc_profile"):
            self.assertFalse(image.info.get(key), key)

    def test_transparency_is_kept(self):
        picture = Image.new("RGBA", (600, 600), (0, 0, 0, 0))
        picture.paste((255, 0, 0, 255), (100, 100, 500, 500))
        for kind in ("PNG", "WEBP"):                          # WebP is what the browser sends
            image = self.stored(self.send(encode(picture, kind, **({"lossless": True} if kind == "WEBP" else {})), "logo", "logo"))[2].convert("RGBA")
            self.assertEqual((image.getpixel((5, 5))[3], image.getpixel((300, 300))[3]), (0, 255), kind)

    def test_a_decompression_bomb_is_refused(self):
        bomb = encode(Image.new("L", (9000, 8000), 0), "PNG")            # 72 megapixels in a few KB (a 48 MP phone photo passes)
        self.assertLess(len(bomb), MB)
        answer = self.send(bomb, "a.png")
        self.assertEqual((answer.status_code, answer.json()["detail"]["code"]), (400, "too_many_pixels"))
        self.assertEqual(self.new_names(), set())

    def test_a_small_animated_gif_is_kept_a_big_one_is_refused(self):
        frames = [Image.effect_noise((64, 64), 80).convert("P") for _ in range(3)]
        gif = encode(frames[0], "GIF", save_all=True, append_images=frames[1:])
        name, stored, _ = self.stored(self.send(gif, "a.gif"))
        self.assertEqual((name.endswith(".gif"), stored), (True, gif))
        with mock.patch.object(images, "MAX_GIF_BYTES", 100):
            self.assertEqual(self.send(gif, "a.gif").json()["detail"]["code"], "animated_gif")

    def test_the_stored_image_is_served_with_long_cache_and_an_etag(self):
        url = self.send(self.photo).json()["url"]
        served = self.http.get(url)
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served.headers["cache-control"], "public, max-age=31536000, immutable")
        self.assertTrue(served.headers["etag"])
        self.assertIn("default-src 'none'", served.headers["content-security-policy"])
        again = self.http.get(url, headers={"If-None-Match": served.headers["etag"]})
        self.assertEqual((again.status_code, again.content), (304, b""))


class OneAtATime(unittest.TestCase):
    def test_at_most_two_photos_are_processed_at_the_same_time(self):
        running, peak, lock = [0], [0], threading.Lock()

        def slow(_path, _slot):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.05)
            with lock:
                running[0] -= 1

        with mock.patch.object(images, "process", slow):
            threads = [threading.Thread(target=images.process_in_turn, args=("x", "card")) for _ in range(6)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(peak[0], 2)

    def test_when_there_is_no_turn_the_answer_is_503_with_retry_after(self):
        images._slots_free.acquire()
        images._slots_free.acquire()
        try:
            with mock.patch.object(images, "BUSY_WAIT_SECONDS", 0.01), self.assertRaises(HTTPException) as caught:
                images.process_in_turn("x", "card")
        finally:
            images._slots_free.release()
            images._slots_free.release()
        self.assertEqual((caught.exception.status_code, caught.exception.headers["Retry-After"]), (503, "5"))


class Variants(UploadBase):
    def test_big_places_get_smaller_copies_never_bigger_than_the_image_with_colour_and_preview(self):
        answer = self.send(smooth(4000, 3000), slot="background").json()
        self.assertEqual([v["width"] for v in answer["variants"]], [640, 1024, 1600])          # 2560 is the image itself
        self.assertEqual((answer["width"], answer["height"]), (2560, 1920))
        stem = answer["url"].rsplit("/", 1)[-1].split(".")[0]
        for variant in answer["variants"]:
            served = self.http.get(variant["url"])
            self.assertEqual(served.status_code, 200)
            self.assertEqual(Image.open(io.BytesIO(served.content)).width, variant["width"])
            self.assertTrue(variant["url"].endswith(f"{stem}-{variant['width']}.webp"))
        self.assertRegex(answer["color"], r"^#[0-9a-f]{6}$")
        self.assertTrue(answer["lqip"].startswith("data:image/webp;base64,"))
        self.assertLessEqual(len(answer["lqip"]), 480)
        card = self.send(smooth(900, 600), slot="card").json()
        self.assertEqual([v["width"] for v in card["variants"]], [640])                          # never bigger than the 900 px image
        self.assertEqual(self.send(smooth(2000, 1000), slot="logo").json()["variants"], [])

    def test_an_unused_landing_image_and_its_copies_are_cleaned_the_used_ones_and_other_files_stay(self):
        used = self.send(smooth(3000, 2000)).json()
        unused = self.send(smooth(3000, 2000)).json()
        other = "zz-other-file.png"
        web_safety.save_upload(other, b"x")
        self.addCleanup(sql, "DELETE FROM uploaded_files WHERE name = %s", (other,))
        sql("UPDATE uploaded_files SET created_at = NOW() - INTERVAL '2 days' WHERE name = ANY(%s)", (list(self.new_names()) + [other],))
        sql("INSERT INTO landing_page_content (version, content) VALUES ('zz-test-images', %s::jsonb) ON CONFLICT (version) DO UPDATE SET content = EXCLUDED.content",
            ('{"x": "%s"}' % used["url"],))
        self.addCleanup(sql, "DELETE FROM landing_page_content WHERE version = 'zz-test-images'")
        landing_images.cleanup_unused()
        names = {row[0] for row in sql("SELECT name FROM uploaded_files")}
        stem = lambda answer: answer["url"].rsplit("/", 1)[-1].split(".")[0]       # noqa: E731
        self.assertTrue(any(n.startswith(stem(used)) for n in names))
        self.assertEqual(len([n for n in names if n.startswith(stem(used))]), 1 + len(used["variants"]))
        self.assertFalse(any(n.startswith(stem(unused)) for n in names))
        self.assertIn(other, names)                                                      # not a landing upload: never touched

    def test_a_fresh_upload_not_yet_in_the_draft_is_kept(self):
        fresh = self.send(smooth(800, 600)).json()
        landing_images.cleanup_unused()
        self.assertEqual(self.http.get(fresh["url"]).status_code, 200)


class Optimize(UploadBase):
    def old_heavy(self, name="zz-old-heavy.jpg"):
        data = padded(photo(2000, 1500), 3 * MB)
        sql("INSERT INTO uploaded_files (name, content_type, data, size) VALUES (%s, 'image/jpeg', %s, %s) ON CONFLICT (name) DO UPDATE SET data = EXCLUDED.data, size = EXCLUDED.size",
            (name, data, len(data)))
        self.addCleanup(sql, "DELETE FROM uploaded_files WHERE name = %s", (name,))
        self.addCleanup(sql, "DELETE FROM uploaded_files_backup WHERE name = %s", (name,))
        return name, data

    def test_the_tool_lists_heavy_images_optimises_under_the_same_address_and_can_undo(self):
        name, original = self.old_heavy()
        listed = self.http.get("/admin/images").json()
        self.assertIn(name, [item["name"] for item in listed["items"]])
        answer = self.http.post("/admin/images/optimize", json={"names": [name]}).json()
        self.assertEqual(answer["results"][0]["status"], "optimized")
        self.assertGreater(answer["saved_bytes"], MB)
        served = self.http.get(f"/uploads/{name}")
        self.assertEqual((served.status_code, served.headers["content-type"]), (200, "image/webp"))
        self.assertLess(len(served.content), 1.5 * MB)
        self.assertIn(name, [item["name"] for item in self.http.get("/admin/images").json()["pending"]])
        self.assertEqual(self.http.post("/admin/images/undo", json={"names": [name]}).json()["restored"], 1)
        self.assertEqual(self.http.get(f"/uploads/{name}").content, original)
        self.http.post("/admin/images/optimize", json={"names": [name]})
        self.assertEqual(self.http.post("/admin/images/confirm", json={"names": [name]}).json()["confirmed"], 1)
        self.assertEqual(sql("SELECT COUNT(*) FROM uploaded_files_backup WHERE name = %s", (name,))[0][0], 0)

    def test_only_the_admin_uses_the_tool_and_the_space_used_is_counted(self):
        usage = self.http.get("/admin/images/usage").json()
        self.assertGreaterEqual(usage["total_bytes"], 0)
        self.assertEqual(usage["warn_bytes"], 500 * MB)
        with mock.patch.dict("os.environ", {"IMAGE_STORAGE_WARN_MB": "1"}):
            self.old_heavy("zz-old-heavy-2.jpg")
            self.assertTrue(self.http.get("/admin/images/usage").json()["warning"])
        main.app.dependency_overrides.clear()
        for method, path in (("get", "/admin/images"), ("post", "/admin/images/optimize")):
            self.assertIn(getattr(self.http, method)(path, **({"json": {"names": ["x"]}} if method == "post" else {})).status_code, (401, 403, 404))


class ProfilePhoto(UploadBase):
    def test_a_heavy_profile_photo_is_accepted_small_and_without_metadata(self):
        uid = "uid-images-photo"
        sql("DELETE FROM users WHERE firebase_uid = %s", (uid,))
        user_id = sql("INSERT INTO users (firebase_uid, nome, email) VALUES (%s, 'Foto Test', 'foto@test-images.example') RETURNING id", (uid,))[0][0]
        self.addCleanup(sql, "DELETE FROM uploaded_files WHERE owner_user_id = %s", (user_id,))
        self.addCleanup(sql, "DELETE FROM users WHERE id = %s", (user_id,))
        main.app.dependency_overrides[main.require_account] = lambda: {"sub": uid, "email": "foto@test-images.example", "email_verified": True}
        exif = Image.Exif()
        exif[0x010F] = "SecretPhoneMaker"
        data = padded(encode(Image.effect_noise((3000, 2000), 80).convert("RGB"), "JPEG", quality=95, exif=exif), 8 * MB)
        answer = self.http.post(f"/profile/{user_id}/photo", files={"file": ("me.jpg", io.BytesIO(data), "image/jpeg")})
        self.assertEqual(answer.status_code, 200, answer.text)
        stored = self.http.get(answer.json()["url"]).content
        image = Image.open(io.BytesIO(stored))
        self.assertEqual((image.format, max(image.size)), ("WEBP", 800))
        self.assertLess(len(stored), 300 * 1024)
        self.assertNotIn(b"SecretPhoneMaker", stored)
        self.assertEqual(self.http.post(f"/profile/{user_id}/photo", files={"file": ("me.jpg", io.BytesIO(padded(data, 16 * MB)), "image/jpeg")}).status_code, 413)
        self.assertEqual(self.http.post(f"/profile/{user_id}/photo", files={"file": ("me.jpg", io.BytesIO(b"text"), "image/jpeg")}).status_code, 415)


if __name__ == "__main__":
    unittest.main()
