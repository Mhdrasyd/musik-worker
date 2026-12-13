# Worker /musik (yt-dlp + ffmpeg + deno)

Layanan kecil untuk bot Telegram: bot mengirim link YouTube, worker mengunduh
audionya, lalu worker sendiri yang mengirim berkas ke Telegram sebagai audio.
Bot tidak menunggu, jadi tidak kena timeout dan aman kalau instance baru bangun.

## Berkas
- `app.py` — server Flask: `POST /musik`, `POST /test`, `GET /job/<id>`, `GET /health`, `GET /tools`
- `Dockerfile` — python 3.11 + ffmpeg + deno + yt-dlp + httpie + glances + thefuck + ansible-core
- `requirements.txt` — paket inti

Tidak ada token, sandi, atau chat id di dalam repo ini. Semua lewat env var.

## Env var yang wajib diisi di Render
| Nama | Isi |
| --- | --- |
| `BOT_TOKEN` | token bot Telegram (rahasia) |
| `WORKER_TOKEN` | kunci acak buatan sendiri; bot mengirimnya di header `X-Worker-Token` |
| `OWNER_CHAT_ID` | chat id Telegram pemilik; worker menolak chat lain |

## Deploy di Render (Free, tanpa kartu)
1. Repo publik ini sudah berisi keempat berkas.
2. Render → New → Web Service → tab **Public Git Repository** → tempel URL repo.
3. Name bebas, Language **Docker**, Branch `main`, Instance Type **Free**.
4. Isi tiga env var di atas, lalu Create Web Service.
5. Tunggu build. Setelah hidup, URL jadi `https://<nama>.onrender.com`.

Free instance tidur setelah 15 menit tanpa request dan bangun sekitar 1 menit
pada request berikutnya. Karena bot tidak menunggu jawaban, itu tidak masalah.

## Uji tanpa Telegram
`POST /test` hanya mengunduh dan melaporkan hasil, tidak mengirim apa pun.
```bash
curl -sS -X POST https://<nama>.onrender.com/test \
  -H "X-Worker-Token: <WORKER_TOKEN>" -H "Content-Type: application/json" \
  -d '{"url":"https://www.youtube.com/watch?v=ID"}'
```
Jawaban sukses: `{"ok":true,"title":...,"duration":detik,"bytes":...,"elapsed":...}`.
Gerbang: uji 3 link (pendek, 10-15 menit, satu populer). Kalau ada yang menjawab
bot check / 403, jangan sambungkan ke bot.

## Cek tool yang benar-benar terpasang
```bash
curl -sS https://<nama>.onrender.com/tools -H "X-Worker-Token: <WORKER_TOKEN>"
```
Menampilkan versi yt-dlp, ffmpeg, deno, httpie, glances, thefuck, ansible.
Kalau `thefuck` atau `ansible` kosong, artinya gagal dipasang; worker tetap jalan.
`ansible-core` (bukan paket `ansible` penuh 253 MB) memberi perintah `ansible`
yang sama dengan ukuran jauh lebih kecil. Kalau ingin image lebih kecil lagi,
hapus `ansible-core` dari baris `for pkg in ...` di Dockerfile.

## Cara bot memanggil
```bash
curl -sS -X POST https://<nama>.onrender.com/musik \
  -H "X-Worker-Token: <WORKER_TOKEN>" -H "Content-Type: application/json" \
  -d '{"url":"https://www.youtube.com/watch?v=ID","chat_id":"<OWNER_CHAT_ID>"}'
# -> 202 {"ok":true,"job":"ab12cd34","status":"queued"}
```
Bot lalu membalas "lagi diunduh". Status: `GET /job/<id>` → `sent` atau `error`.

## Batas yang sudah dipasang di kode
- hanya link YouTube (youtube.com, youtu.be, music.youtube.com)
- hanya untuk `OWNER_CHAT_ID`
- maksimal 15 menit, maksimal 45 MB
- maksimal 5 unduhan per jam
- berkas sementara dihapus setelah terkirim atau gagal
- satu job pada satu waktu, supaya RAM 512 MB tidak jebol

## Catatan
- yt-dlp butuh runtime JavaScript (deno) untuk dukungan YouTube penuh sejak
  November 2025: https://github.com/yt-dlp/yt-dlp/issues/15012
- Jangan commit file `.env` atau token ke repo publik ini.
