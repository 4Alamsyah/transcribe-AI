# Live Transcribe

Aplikasi web untuk merekam, mentranskrip, dan merangkum meeting secara real-time menggunakan Whisper (lokal) + Gemini AI.

## Fitur

- **Rekam audio** dari virtual audio cable (VB-Audio / CABLE Output) atau mikrofon apapun
- **Transkripsi real-time** menggunakan Whisper (lokal, tanpa internet)
- **Summary otomatis** via Google Gemini 2.5 Flash
- **Riwayat session** tersimpan di MySQL — bisa dibuka lagi kapanpun
- UI web dark-theme berbasis Flask + Socket.IO

## Stack

| Komponen | Teknologi |
|---|---|
| Backend | Python, Flask, Flask-SocketIO |
| Transkripsi | faster-whisper (Whisper lokal) |
| AI Summary | Google Gemini 2.5 Flash |
| Database | MySQL |
| Audio capture | soundcard (WASAPI loopback) |
| Frontend | Vanilla JS + Socket.IO |

## Prasyarat

- Python 3.10+
- MySQL (XAMPP / standalone)
- [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) — untuk capture audio speaker/Zoom
- (Opsional) GPU NVIDIA + CUDA untuk Whisper lebih cepat

## Instalasi

### 1. Clone / download proyek

```bash
cd e:/xampp82/htdocs/transcribe
```

### 2. Install dependensi Python

```bash
pip install flask flask-socketio faster-whisper soundcard soundfile numpy google-genai mysql-connector-python python-dotenv
```

### 3. Konfigurasi API Key

Salin file contoh env lalu isi API key Gemini lo:

```bash
cp .env.example .env
```

Edit `.env`:

```
GEMINI_API_KEY=isi_api_key_gemini_lo_di_sini
```

Dapatkan API key gratis di: [Google AI Studio](https://aistudio.google.com/app/apikey)

### 4. Setup database

Pastikan MySQL sudah jalan (XAMPP → Start MySQL), lalu jalankan server — database `transcribe_app` akan dibuat otomatis.

### 5. Jalankan server web

```bash
python server.py
```

Buka browser: `http://localhost:5000`

## Cara Pakai

1. Buka `http://localhost:5000`
2. Pilih audio device — pilih yang berlabel **[LOOPBACK]** untuk capture suara dari speaker/Zoom
3. Klik **▶ Mulai** → rekaman dan transkripsi berjalan real-time
4. Klik **■ Stop** setelah meeting selesai
5. Klik **✦ Buat Summary** untuk merangkum hasil transkrip via Gemini
6. Hasil tersimpan otomatis di tab **Riwayat Session**

## Mode CLI (tanpa web UI)

Untuk merekam + transkrip + summary sekali jalan via terminal:

```bash
python app.py
```

Output: `transkrip_meeting.txt` dan `summary_meeting.md`

## Struktur File

```
transcribe/
├── server.py          # Flask + Socket.IO server (mode web)
├── app.py             # CLI one-shot recorder
├── db.py              # MySQL helper
├── templates/
│   └── index.html     # UI web
├── .env               # API key (jangan di-commit!)
├── .env.example       # Template .env
└── .gitignore
```

## Catatan

- File `.env` **jangan pernah di-commit** ke Git — sudah dimasukkan ke `.gitignore`
- Model Whisper pertama kali dijalankan akan otomatis diunduh (~500 MB untuk `small`, ~1.5 GB untuk `medium`)
- Untuk PC tanpa GPU, model `small` sudah cukup dengan `compute_type=int8`
