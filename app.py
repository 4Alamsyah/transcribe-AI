import soundcard as sc
import soundfile as sf
import numpy as np
from faster_whisper import WhisperModel
from google import genai
from dotenv import load_dotenv
import os
import sys

load_dotenv()

# ==================== KONFIGURASI ====================
SAMPLE_RATE = 16000  # Optimal untuk Whisper
AUDIO_OUTPUT = "zoom_meeting.wav"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
# =====================================================

def list_audio_devices():
    print("\n=== LIST AUDIO DEVICE DI LAPTOP LO ===")
    for i, mic in enumerate(sc.all_microphones()):
        print(f"[{i}] {mic.name}")
    print("======================================\n")

def rekam_audio_zoom(device_index):
    try:
        mic = sc.all_microphones()[device_index]
    except IndexError:
        print("Index device salah, bro!")
        return False

    print(f"[*] Mengunci perekaman pada: {mic.name}")
    print("[*] Perekaman BERJALAN... Kalau meeting udah kelar, tekan [Ctrl + C] buat STOP.")

    recorded_chunks = []
    try:
        with mic.recorder(samplerate=SAMPLE_RATE) as recorder:
            while True:
                chunk = recorder.record(numframes=SAMPLE_RATE * 2)
                recorded_chunks.append(chunk)
    except KeyboardInterrupt:
        print("\n[+] Perekaman dihentikan oleh user.")

    if recorded_chunks:
        audio_data = np.concatenate(recorded_chunks, axis=0)
        sf.write(AUDIO_OUTPUT, audio_data, SAMPLE_RATE)
        print(f"[+] Audio meeting berhasil disimpan: {AUDIO_OUTPUT}")
        return True
    return False

def transkrip_pake_whisper():
    print("[*] Lagi ngubah suara ke teks pake Whisper Lokal (Bakal makan waktu sebentar)...")
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, info = model.transcribe(AUDIO_OUTPUT, beam_size=5, language="id")

    teks_transkrip = ""
    for segment in segments:
        teks_transkrip += segment.text + " "

    teks_transkrip = teks_transkrip.strip()
    if not teks_transkrip:
        print("[!] PERINGATAN: Whisper tidak mendeteksi suara apapun di audio!")
    print("[+] Proses transkrip beres!")
    return teks_transkrip

def buat_summary_gemini(teks):
    print("[*] Menghubungi Gemini API buat bikin summary...")
    
    if not GEMINI_API_KEY:
        return "Error: GEMINI_API_KEY belum diisi di file .env, bro!"

    client = genai.Client(api_key=GEMINI_API_KEY)
    
    prompt = f"""
    Kamu adalah asisten notulen meeting yang cerdas. Tugasmu adalah membuat ringkasan (summary) 
    dari transkrip meeting Zoom berikut dalam Bahasa Indonesia yang santai, ringkas, tapi tetap profesional.
    Poin yang harus ada:
    1. Ringkasan Utama (Membahas tentang apa)
    2. Poin penting / Keputusan meeting
    3. Action Items (Siapa harus ngerjain apa, jika ada)

    Transkrip Meeting:
    {teks}
    """
    
    try:
        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=prompt,
        )
        return response.text
    except Exception as e:
        return f"Gagal konek ke Gemini API. Error: {e}"

if __name__ == "__main__":
    # 1. Cek daftar soundcard
    list_audio_devices()
    
    # 2. Input index CABLE Output
    idx = int(input("Masukkan nomor INDEX untuk 'CABLE Output (VB-Audio Virtual Cable)': "))
    
    # 3. Mulai Rekam Zoom
    if rekam_audio_zoom(idx):
        # 4. Transkrip Lokal
        hasil_transkrip = transkrip_pake_whisper()
        
        # Backup transkrip kasar ke file .txt
        with open("transkrip_meeting.txt", "w", encoding="utf-8") as f:
            f.write(hasil_transkrip)
            
        # 5. Summary via Cloud Gemini
        if not hasil_transkrip:
            print("[!] Transkrip kosong, skip summary Gemini.")
            sys.exit(1)
        hasil_summary = buat_summary_gemini(hasil_transkrip)
        
        # Simpan ke Markdown file
        with open("summary_meeting.md", "w", encoding="utf-8") as f:
            f.write(hasil_summary)
            
        print("\n" + "="*30 + " HASIL SUMMARY AI GEMINI " + "="*30)
        print(hasil_summary)
        print("==============================================================================")
        print("[+] Mantap! File summary udah aman kesimpen di 'summary_meeting.md'")