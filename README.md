# RuangMedia

Perpustakaan media pribadi yang berjalan lokal di Docker. Simpan dan telusuri foto serta video dalam album tanpa mengirim file ke cloud.

## Fitur MVP

- Unggah beberapa foto/video sekaligus
- Putar video di browser dan buka foto ukuran penuh
- Kelompokkan unggahan ke album
- Ubah nama file tanpa mengubah format aslinya, atau hapus file secara permanen
- Cari berdasarkan nama file atau album, lalu filter jenis media/album
- SQLite menyimpan metadata; Docker named volume menyimpan file dan database secara persisten
- Batas upload 2 GB per permintaan

Format yang diterima: JPG/JPEG, PNG, GIF, WebP, AVIF, MP4, M4V, WebM, dan OGV. Dukungan pemutaran bergantung pada codec yang didukung browser; aplikasi tidak mentranskode video.

## Menjalankan

Dari direktori proyek:

```bash
docker compose up -d --build
```

Buka http://localhost:8088. Port hanya diikat ke loopback, jadi aplikasi tidak dipublikasikan ke jaringan/internet.

Perintah lain:

```bash
docker compose logs -f
docker compose stop
docker compose start
docker compose down
```

`docker compose down` mempertahankan volume media. Jangan tambahkan `-v` kecuali memang ingin menghapus semua foto, video, dan metadata.

## Penyimpanan

Volume bernama `ruangmedia_data` di-mount ke `/data` dalam container. Isinya meliputi `library.sqlite3` dan folder `files/`. Ini tetap tersimpan setelah container restart atau dibuat ulang.

## Pengujian

```bash
python -m unittest discover -s tests -v
```
