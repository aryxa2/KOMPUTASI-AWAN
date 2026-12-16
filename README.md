# TransitIn Admin - Tugas 12

**KOMPUTASI AWAN DAN TERDISTRIBUSI - ARSITEKTUR KOMPUTASI AWAN**

Lanjutan proyek TransitIn dari Tugas 11 dengan penambahan halaman publik **Profil Anggota** (`/tim`), penerapan **hak akses berbasis role** pada frontend dan backend (HTTP 403), mode **Pratinjau role** untuk demonstrasi frontend tanpa backend lokal, serta konfigurasi deployment **Vercel**. Website ini digunakan pengelola, bukan penumpang.

## Jalankan di Windows

Prasyarat: **Python 3.10 atau lebih baru**. Tidak perlu `npm install`, `pip install`, atau database server terpisah.

1. Buat folder `C:\FILE D\Test\AWAN FE BE`.
2. Ekstrak **isi ZIP** ke dalam folder tersebut. Pastikan `run.py` berada langsung di folder ini.
3. Klik dua kali **START-WINDOWS.bat**, atau buka PowerShell:

```powershell
Set-Location 'C:\FILE D\Test\AWAN FE BE'
py -3 run.py --open
```

Jika `py` tidak dikenali tetapi Python sudah terpasang, gunakan `python run.py --open`.

Frontend: **http://127.0.0.1:5173**  
Backend: **http://127.0.0.1:8000/api/health**

Biarkan terminal terbuka selama aplikasi digunakan. Tekan **Ctrl+C** untuk menghentikan kedua server. Buka melalui alamat frontend, bukan dengan klik langsung `index.html`.

Jika port digunakan program lain:

```powershell
py -3 run.py --frontend-port 5174 --backend-port 8001 --open
```

Linux/macOS: `python3 run.py --open`.

## Akun untuk demonstrasi & hak akses (Tugas 12)

Semua akun demo memakai kata sandi **`sandi123`**. Kode undangan pendaftaran umum: **`TRANSITIN-ADM-2025`** (pendaftaran baru tidak otomatis mendapatkan akses Administrator; role bawaan adalah `Operator Jadwal Kereta`).

| Anggota | NIM | Email | Role | Hak akses fitur |
|---|---|---|---|---|
| Mochammad Kresna Satriawansyah | `103012430030` | `admin@transitin.id` | Administrator | Seluruh fitur (`overview`, `activity`, `cameras`, `map`, `schedules`) |
| Rizky Febriyanto | `103012400173` | `rizky@transitin.id` | Analis Pengguna | Statistik pengguna, grafik pengguna aktif, filter periode |
| Muhammad Husni Naufal Kurniawan | `103012400034` | `husni@transitin.id` | Operator Pemantauan Stasiun | Kepadatan CCTV, status/detail kamera, peta stasiun |
| Dafa Izul Haq | `103012400316` | `dafa@transitin.id` | Operator Jadwal Kereta | Jadwal KRL/MRT/LRT, pencarian, filter, urut keberangkatan |

### Cara menguji halaman `/tim` dan hak akses role

1. **Halaman publik `/tim`**: Buka `http://127.0.0.1:5173/tim` (atau `https://<domain-vercel>/tim`) langsung tanpa login. Refresh halaman untuk memastikan tetap terbuka di `/tim`. Mengklik kartu anggota tidak melakukan login otomatis.
2. **Uji role backend (HTTP 200 & 403)**:
   - Masuk sebagai `dafa@transitin.id` (`sandi123`): dashboard hanya menampilkan jadwal kereta dan hanya memanggil `GET /api/schedules`. Jika mencoba meminta `GET /api/cameras` atau `GET /api/cameras/CAM-01`, backend mengembalikan **HTTP 403**.
   - Masuk sebagai `rizky@transitin.id`: hanya melihat statistik & grafik pengguna; permintaan ke `/api/cameras`, `/api/stations`, `/api/schedules` ditolak dengan **403**.
   - Masuk sebagai `husni@transitin.id`: hanya melihat pemantauan CCTV & peta stasiun; permintaan ke `/api/dashboard`, `/api/activity`, `/api/schedules` ditolak dengan **403**.
   - Masuk sebagai `admin@transitin.id`: dapat mengakses seluruh fitur operasional.
3. **Pratinjau role (tanpa backend)**: Pada halaman login, bagian **Pratinjau role** memungkinkan dosen memilih salah satu dari 4 role menggunakan data simulasi lokal, terpisah dari sesi login akun sebenarnya.

Tombol **Pakai akun demo** mengisi kolom login Administrator; klik **Masuk** untuk mengirim login ke backend. Akun baru memerlukan kata sandi minimal 8 karakter. Kode undangan demo mempunyai 100 penggunaan dan berlaku 365 hari sejak database dibuat. Kode dapat diganti sebelum startup melalui variabel lingkungan `TRANSITIN_INVITATION`.

## Teknologi dan alur HTTP

| Komponen | Implementasi |
|---|---|
| Frontend | HTML, CSS, JavaScript ES Modules; grafik dan peta SVG |
| Server frontend | Python, port 5173; melayani aset dan reverse proxy `/api/*` |
| Backend | Python HTTP JSON API, port 8000 |
| Penyimpanan | SQLite, otomatis dibuat saat pertama dijalankan |
| Komunikasi | `fetch('/api/...')`, GET/POST, respons JSON |
| Autentikasi | Sesi cookie HttpOnly, SameSite=Lax; hash token di database |
| Kata sandi | PBKDF2-HMAC-SHA256 dengan salt acak, 600.000 iterasi |

Contoh saat tombol Masuk ditekan: frontend mengirim `POST /api/login` menggunakan HTTP. Server frontend meneruskannya melalui HTTP ke `127.0.0.1:8000`. Backend memvalidasi akun di SQLite, lalu mengirim JSON dan cookie sesi. Dashboard meminta data melalui `GET /api/dashboard`, `/api/activity`, `/api/cameras`, `/api/stations`, dan `/api/schedules`.

Proxy mempertahankan satu origin pada browser sehingga tidak membutuhkan konfigurasi CORS. Keduanya tetap merupakan server HTTP terpisah. Backend tidak dipanggil sebagai fungsi langsung dari kode frontend.

## Fitur yang sudah berjalan

- Masuk, tampil/sembunyikan kata sandi, ingat sesi, keluar, dan proteksi endpoint.
- Registrasi dengan validasi nama, email, undangan, konfirmasi kata sandi, dan persetujuan formulir.
- Ringkasan penggunaan aplikasi dengan filter hari ini, 7 hari, dan 30 hari.
- Grafik aktivitas berdasarkan data backend; pilihan hari ini/kemarin.
- Empat kartu kamera, status offline, detail kamera, dan riwayat contoh.
- Peta skematik: cari, perbesar/perkecil, klik stasiun, lihat kamera/jadwal terkait.
- Jadwal kereta: filter moda dan stasiun, cari tujuan, urut waktu.
- Pengaturan nama pengelola dan interval pemuatan ulang, disimpan di backend.
- Keadaan loading, error, data kosong, navigasi papan ketik, dan CSS responsif.

## Batas prototipe

**Registrasi, sesi, penyimpanan, dan komunikasi HTTP benar-benar berjalan. Data transportasi adalah simulasi.** Jumlah akun penumpang pada dashboard berbeda dari jumlah akun administrator yang terdaftar.

Dataset berisi 4 kamera (3 online, 1 offline), bukan 20 kamera. Gambar stasiun merupakan satu ilustrasi generatif yang dipakai ulang pada kartu, bukan dokumentasi lokasi atau live CCTV. Estimasi jumlah orang berasal dari fixture database, bukan analisis gambar. Waktu snapshot ditetapkan ketika backend dimulai; muat ulang mengambil fixture yang sama. Status kedaluwarsa dihitung dari umur sampel pada snapshot. Kamera offline menampilkan nilai tidak tersedia, bukan nol orang.

Peta berupa skema, bukan koordinat geografis atau petunjuk perjalanan. Jadwal contoh belum terhubung Comuline/GTFS. Reset kata sandi hanya menyimulasikan permintaan dan tidak mengirim email. Tidak ada koneksi YOLO, CCTV, cloud hosting, atau pelacakan penumpang langsung.

Server ini untuk demonstrasi lokal; hanya mendengarkan `127.0.0.1`. Untuk penerapan produksi diperlukan server aplikasi produksi, HTTPS, pengelolaan rahasia, dan sumber data berizin. Akun demo/kode uji tidak cocok untuk produksi.

## Struktur berkas

| Lokasi | Isi |
|---|---|
| `run.py` | Menjalankan kedua server |
| `START-WINDOWS.bat` | Peluncur Windows |
| `frontend/index.html` | Dokumen HTML |
| `frontend/app.js` | Halaman, event UI, render data |
| `frontend/api.js` | Klien HTTP menggunakan Fetch |
| `frontend/styles.css` | Tampilan sesuai referensi, aksen biru |
| `frontend/server.py` | Static server dan HTTP proxy |
| `frontend/assets/` | Logo, font lokal, ilustrasi stasiun |
| `backend/server.py` | Endpoint, validasi, sesi, rate limit |
| `backend/database.py` | Skema SQLite, hashing, seed data |
| `backend/data/transitin.sqlite3` | Dibuat otomatis; tidak masuk Git/ZIP |
| `tests/test_api.py` | Pengujian integrasi HTTP |
| `docs/API.md` | Dokumentasi endpoint dan contoh permintaan |
| `docs/DEMO.md` | Langkah pembuktian tugas |
| `make_zip.py` | Mengemas source tanpa data akun dan sesi |

## Pengujian

```powershell
py -3 -m unittest discover -s tests -v
```

Tes memakai database sementara dan server HTTP di port acak; tidak mengubah database aplikasi. Sebelas tes mencakup login/logout, sesi kedaluwarsa, registrasi/persistensi, validasi, proteksi endpoint, HTTP proxy, filter, rate limit, dan pengaturan.

## Unggah source ke GitHub

Simpan **frontend dan backend dalam satu repository**. GitHub pada tugas ini menyimpan kode; tidak berarti backend Python dijalankan oleh GitHub Pages.

1. Buat repository kosong bernama misalnya `transitin-awan-fe-be` pada akun GitHub Anda. Jangan menambahkan README dari GitHub karena sudah tersedia di proyek.
2. Buka PowerShell di folder proyek. Pastikan Git sudah terpasang dan identitas Git Anda sudah diatur.
3. Jalankan perintah berikut setelah mengganti URL dengan repository Anda:

```powershell
git init
git add .
git commit -m "Implement TransitIn frontend and HTTP backend"
git branch -M main
git remote add origin https://github.com/USERNAME/transitin-awan-fe-be.git
git push -u origin main
```

Selesaikan login GitHub bila diminta. Jangan memasukkan password atau token ke source code. `.gitignore` mengecualikan database, sesi, `.env`, cache, dan ZIP.

Alternatif apabila GitHub CLI sudah terpasang dan login: setelah commit lokal, gunakan `gh repo create transitin-awan-fe-be --private --source . --remote origin --push`. Berikan akses dosen atau sesuaikan visibilitas repository dengan aturan kelas.

## Deploy frontend ke Vercel

Proyek sudah menyertakan [vercel.json](vercel.json) dengan `outputDirectory: "frontend"` dan aturan rewrite untuk `/tim`, `/login`, `/register`, dan `/dashboard` agar URL langsung maupun refresh halaman berjalan normal.

1. Push repository ke GitHub.
2. Buka [Vercel](https://vercel.com), klik **Add New… → Project**, lalu pilih repository GitHub proyek ini.
3. Biarkan pengaturan build default (Framework Preset: **Other**, karena `vercel.json` sudah mengarahkan output ke folder `frontend`).
4. Klik **Deploy**. Setelah selesai, halaman `/tim` dapat dibuka langsung tanpa login, dan fitur **Pratinjau role** dapat digunakan untuk memeriksa tampilan tiap role menggunakan data simulasi tanpa backend lokal.

## ZIP untuk LMS

ZIP yang diberikan sudah berisi source frontend/backend, aset, tes, `vercel.json`, dan dokumentasi. Setelah mengedit, buat ulang:

```powershell
py -3 make_zip.py
```

Hasil `TransitIn_Tugas12_FE_BE.zip` berada di folder induk proyek. Unggah ZIP ini ke LMS dan lampirkan tautan repository serta URL Vercel sesuai kolom pengumpulan. Jangan mengumpulkan hanya screenshot atau tautan website.

## Kredit

Desain mengacu pada tiga screenshot pengguna. Logo SVG dan implementasi dibuat untuk proyek ini. Ilustrasi stasiun dibuat secara generatif sebagai placeholder simulasi. Font Inter menggunakan SIL Open Font License; lihat `frontend/assets/Inter-LICENSE.txt`. Seluruh aset lokal, sehingga demonstrasi tidak bergantung CDN.

Referensi teknologi: [Python http.server](https://docs.python.org/3/library/http.server.html), [Python sqlite3](https://docs.python.org/3/library/sqlite3.html), [Fetch API](https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API/Using_Fetch).
