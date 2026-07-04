import os
from dotenv import load_dotenv

load_dotenv()

# Windows tanpa admin/Developer Mode tidak bisa bikin symlink HuggingFace
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import threading
import queue
import re
import json
from datetime import datetime
import numpy as np
import soundcard as sc
from flask import Flask, render_template, jsonify, request
from flask_socketio import SocketIO
from faster_whisper import WhisperModel
from google import genai
import db

app = Flask(__name__)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

SAMPLE_RATE = 16000
BLOCK        = SAMPLE_RATE // 2       # 0.5-detik per block
MIN_CHUNK    = SAMPLE_RATE * 2        # minimal 2 dtk sebelum bisa flush
MAX_CHUNK    = SAMPLE_RATE * 3       # paksa flush di 10 dtk (fallback)
SILENCE_RMS  = 0.020                  # block dianggap hening jika RMS < ini
SILENCE_N    = 3                      # 3 block hening berturut (~1.5 dtk) → flush
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

# Coba GPU (large-v3) dulu, fallback ke CPU kalau gagal
def load_whisper():
    attempts = [
        ("large-v3", "cuda", "int8_float16"),
        ("medium",   "cuda", "int8_float16"),
        ("medium",   "cpu",  "int8"),
        ("small",    "cpu",  "int8"),
    ]
    for model_name, device, compute in attempts:
        try:
            print(f"[*] Loading Whisper '{model_name}' di {device} ({compute})...")
            m = WhisperModel(model_name, device=device, compute_type=compute)
            print(f"[+] Whisper siap: {model_name} @ {device}")
            return m
        except Exception as e:
            print(f"[!] Gagal load {model_name}@{device}: {e}")
    raise RuntimeError("Tidak bisa load model Whisper sama sekali!")

whisper_model = load_whisper()

# Warm-up: paksa kompilasi kernel CUDA biar chunk pertama ga lemot
print("[*] Warm-up model...")
try:
    _warm = np.zeros(SAMPLE_RATE, dtype=np.float32)
    list(whisper_model.transcribe(_warm, language="id", beam_size=5)[0])
    print("[+] Warm-up selesai!")
except Exception as e:
    print(f"[!] Warm-up dilewati: {e}")

print("[*] Inisialisasi database...")
db.init_db()
print("[+] Database siap!")

is_recording = False
full_transcript = ""
record_thread = None
current_session_id = None
qa_history = []  # riwayat pertanyaan & jawaban untuk session berjalan
qa_marker = 0  # posisi terakhir full_transcript yang sudah "ditanyakan" ke AI
audio_queue = queue.Queue()  # antrian audio dari perekam → transkriber


def get_devices():
    mics = sc.all_microphones(include_loopback=True)
    return [{"index": i, "name": m.name, "is_loopback": "[loopback]" in m.name.lower()} for i, m in enumerate(mics)]


WHISPER_OPTIONS = {
    # tanpa "language" -> Whisper auto-detect bahasa tiap chunk (jangan dipaksa "id",
    # supaya chunk berbahasa lain / campuran istilah asing tidak ikut "diterjemahkan" jadi Indonesia)
    "beam_size": 5,                      # GPU 7x lebih cepat dari realtime → pilih akurasi
    "best_of": 5,
    "vad_filter": True,                  # buang bagian sunyi/noise sebelum transkrip
    "vad_parameters": {"min_silence_duration_ms": 500, "threshold": 0.5},
    "condition_on_previous_text": False, # cegah halusinasi berantai antar chunk
    "no_speech_threshold": 0.6,          # skip chunk kalau kemungkinan besar bukan ucapan
    "log_prob_threshold": -0.8,          # buang segmen dengan confidence rendah
    "compression_ratio_threshold": 2.4,  # buang segmen yang teksnya berulang-ulang
    "temperature": 0.0,                  # deterministik, tanpa retry fallback
}

# Frasa halusinasi khas Whisper (outro YouTube) — dibuang kalau muncul
HALLUCINATION_PATTERNS = [
    "terima kasih kerana menonton",
    "terima kasih telah menonton",
    "terima kasih sudah menonton",
    "terima kasih atas perhatiannya",
    "sampai jumpa di video selanjutnya",
    "jangan lupa subscribe",
    "like dan subscribe",
    "subtitle by",
    "ditranskripsi oleh",
    "terjemahan oleh",
    "amara.org",
]


def is_hallucination(text):
    low = text.lower().strip(" .,!?-")
    for pat in HALLUCINATION_PATTERNS:
        if pat in low:
            return True
    # segmen super pendek yang cuma "terima kasih" sendirian sering halusinasi
    if low in ("terima kasih", "terima kasih.", "terima kasih ya"):
        return True
    return False


def transcribe_chunk(audio_data):
    # Langsung kasih numpy array float32 mono ke Whisper — tanpa tulis/baca file WAV
    audio = np.asarray(audio_data, dtype=np.float32).flatten()
    segments, info = whisper_model.transcribe(audio, **WHISPER_OPTIONS)
    print(f"[lang] {info.language} ({info.language_probability:.0%})")
    kept = []
    for seg in segments:
        if seg.no_speech_prob >= 0.6:
            continue
        if is_hallucination(seg.text):
            continue
        kept.append(seg.text.strip())
    text = " ".join(kept).strip()
    return re.sub(r"\s+", " ", text)  # rapikan spasi ganda


def record_loop(device_index):
    """Thread perekam: tangkap audio lalu flush ke antrian berdasarkan jeda bicara (VAD)."""
    global is_recording
    mics = sc.all_microphones(include_loopback=True)
    device = mics[device_index]
    socketio.emit("status", {"msg": f"Recording dari: {device.name}"})

    buffer      = []
    buffered    = 0
    silent_n    = 0
    had_speech  = False
    total_sec   = 0

    try:
        with device.recorder(samplerate=SAMPLE_RATE, channels=1) as recorder:
            while is_recording:
                block    = recorder.record(numframes=BLOCK)
                buffer.append(block)
                buffered += len(block)
                total_sec = total_sec + len(block) // SAMPLE_RATE if len(block) % SAMPLE_RATE == 0 else total_sec

                rms = float(np.sqrt(np.mean(block ** 2)))
                if rms < SILENCE_RMS:
                    silent_n += 1
                else:
                    silent_n  = 0
                    had_speech = True

                socketio.emit("recording_tick", {
                    "chunk_sec": buffered // SAMPLE_RATE,
                    "max_sec":   MAX_CHUNK // SAMPLE_RATE,
                })

                flush = (
                    (had_speech and silent_n >= SILENCE_N and buffered >= MIN_CHUNK)
                    or buffered >= MAX_CHUNK
                )
                if flush:
                    audio_queue.put(np.concatenate(buffer, axis=0))
                    buffer, buffered = [], 0
                    had_speech = False
                    silent_n   = 0

            if buffer:
                audio_queue.put(np.concatenate(buffer, axis=0))
    except Exception as e:
        socketio.emit("status", {"msg": f"Error: {e}", "error": True})
    finally:
        socketio.emit("status", {"msg": "Recording berhenti. Menyelesaikan transkrip..."})


def transcribe_worker():
    """Thread transkriber: ambil audio dari antrian, transkrip, tanpa ganggu perekaman."""
    global full_transcript
    while True:
        chunk = audio_queue.get()
        if chunk is None:
            continue
        try:
            # Skip chunk yang sunyi / cuma noise (peak + RMS)
            peak = float(np.max(np.abs(chunk)))
            rms = float(np.sqrt(np.mean(chunk ** 2)))
            if peak < 0.02 or rms < 0.005:
                continue
            text = transcribe_chunk(chunk)
            if text:
                full_transcript += text + " "
                socketio.emit("transcript_chunk", {"text": text, "full": full_transcript})
                # info kalau transkripsi mulai ketinggalan jauh
                backlog = audio_queue.qsize()
                if backlog >= 3:
                    socketio.emit("status", {
                        "msg": f"⚠ Transkripsi tertinggal {backlog * CHUNK_DURATION} dtk. "
                               "Pertimbangkan pakai model lebih cepat (medium)."
                    })
        except Exception as e:
            socketio.emit("status", {"msg": f"Error transkripsi: {e}", "error": True})
        finally:
            audio_queue.task_done()


# Jalankan worker transkripsi sekali, persisten selama server hidup
threading.Thread(target=transcribe_worker, daemon=True).start()


def make_summary():
    global full_transcript, current_session_id
    if not full_transcript.strip():
        socketio.emit("summary_result", {"text": "Transkrip kosong, tidak ada yang bisa diringkas."})
        return
    try:
        client = genai.Client(api_key=GEMINI_API_KEY)
        prompt = f"""Kamu adalah asisten notulen meeting. Buat ringkasan dari transkrip berikut dalam Bahasa Indonesia yang ringkas dan profesional.

Poin yang harus ada:
1. Ringkasan Utama (Membahas tentang apa)
2. Poin Penting / Keputusan
3. Action Items (jika ada)

Transkrip:
{full_transcript}"""
        response = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        db.update_summary(current_session_id, response.text)
        socketio.emit("summary_result", {"text": response.text})
        socketio.emit("session_saved", {"id": current_session_id, "type": "summary"})
    except Exception as e:
        socketio.emit("summary_result", {"text": f"Gagal buat summary: {e}", "error": True})


def _save_qa_and_emit(question, answer):
    global qa_history, current_session_id
    entry = {"question": question, "answer": answer, "ts": datetime.now().strftime("%H:%M:%S")}
    qa_history.append(entry)
    db.update_qa(current_session_id, json.dumps(qa_history, ensure_ascii=False))
    socketio.emit("qa_result", entry)
    socketio.emit("session_saved", {"id": current_session_id, "type": "qa"})


def handle_question(question, context_text=""):
    """Manual: minta Gemini bikin draft jawaban untuk pertanyaan yang diketik user (selalu dijawab)."""
    try:
        client = genai.Client(api_key=GEMINI_API_KEY)
        context_tail = context_text[-1500:]
        prompt = f"""You are helping a candidate who is currently in a live job interview.
The interviewer's question may be in Indonesian, English, or a mix of both — regardless of the question's language, write your answer in English.
Give a short draft answer (max 150 words), clear, structured, and confident. Use the previous conversation context if relevant.
Use simple, everyday English vocabulary (the kind used in normal spoken conversation) — avoid rare, overly formal, or academic words. The answer should sound natural if read out loud in an interview.

Previous conversation context:
{context_tail}

Interviewer's question:
{question}"""
        response = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        answer = response.text
    except Exception as e:
        answer = f"Gagal membuat jawaban: {e}"
    _save_qa_and_emit(question, answer)


# ───── Routes ─────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/devices")
def devices():
    return jsonify(get_devices())


@app.route("/sessions")
def sessions_list():
    return jsonify(db.list_sessions())


@app.route("/sessions/<int:sid>")
def sessions_get(sid):
    row = db.get_session(sid)
    if not row:
        return jsonify({"error": "Not found"}), 404
    return jsonify(row)


@app.route("/sessions/<int:sid>", methods=["DELETE"])
def sessions_delete(sid):
    db.delete_session(sid)
    return jsonify({"ok": True})


# ───── Socket events ─────

@socketio.on("start")
def handle_start(data):
    global is_recording, full_transcript, record_thread, current_session_id, qa_history, qa_marker
    if is_recording:
        return
    full_transcript = ""
    qa_history = []
    qa_marker = 0
    is_recording = True
    device_index = int(data.get("device_index", 0))
    mics = sc.all_microphones(include_loopback=True)
    device_name = mics[device_index].name if device_index < len(mics) else ""
    title = f"Meeting {datetime.now().strftime('%d/%m/%Y %H:%M')}"
    current_session_id = db.create_session(title, device_name)
    record_thread = threading.Thread(target=record_loop, args=(device_index,), daemon=True)
    record_thread.start()


def finalize_recording(session_id):
    """Tunggu perekam selesai flush + antrian transkripsi habis, baru simpan ke DB."""
    if record_thread:
        record_thread.join(timeout=10)
    audio_queue.join()  # tunggu semua chunk di antrian selesai ditranskrip
    db.update_transcript(session_id, full_transcript)
    socketio.emit("status", {"msg": "Transkrip lengkap & tersimpan."})
    socketio.emit("session_saved", {"id": session_id, "type": "transcript"})


@socketio.on("stop")
def handle_stop():
    global is_recording, current_session_id
    is_recording = False
    threading.Thread(target=finalize_recording, args=(current_session_id,), daemon=True).start()


@socketio.on("get_summary")
def handle_summary():
    socketio.emit("status", {"msg": "Menghubungi Gemini untuk membuat summary..."})
    threading.Thread(target=make_summary, daemon=True).start()


@socketio.on("clear")
def handle_clear():
    global full_transcript, qa_history, qa_marker
    full_transcript = ""
    qa_history = []
    qa_marker = 0
    socketio.emit("transcript_chunk", {"text": "", "full": ""})


@socketio.on("ask_question")
def handle_ask_question():
    """Tombol 'Tanya AI': jawab bagian transkrip yang baru (belum ditanyakan) sejak klik terakhir."""
    global qa_marker
    pending = full_transcript[qa_marker:].strip()
    if not pending:
        pending = full_transcript.strip()[-1500:]  # fallback: belum ada ucapan baru, pakai ekor transkrip
    qa_marker = len(full_transcript)
    if not pending:
        return
    threading.Thread(target=handle_question, args=(pending, full_transcript), daemon=True).start()


if __name__ == "__main__":
    print("[*] Server berjalan di http://localhost:5000")
    socketio.run(app, host="0.0.0.0", port=5000, debug=False)
