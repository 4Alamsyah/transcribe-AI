import mysql.connector

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",       # ganti kalau MySQL lo punya password
    "database": "transcribe_app"
}


def _conn():
    return mysql.connector.connect(**DB_CONFIG)


def init_db():
    conn = mysql.connector.connect(
        host=DB_CONFIG["host"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"]
    )
    cur = conn.cursor()
    cur.execute(
        "CREATE DATABASE IF NOT EXISTS transcribe_app "
        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
    )
    cur.execute("USE transcribe_app")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS meeting_sessions (
            id          INT AUTO_INCREMENT PRIMARY KEY,
            title       VARCHAR(255),
            transcript  LONGTEXT,
            summary     LONGTEXT,
            qa_log      LONGTEXT,
            device_name VARCHAR(255),
            created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        )
    """)
    try:
        cur.execute("ALTER TABLE meeting_sessions ADD COLUMN qa_log LONGTEXT")
    except mysql.connector.Error:
        pass  # kolom sudah ada (DB dibuat sebelum fitur Q&A ditambahkan)
    conn.commit()
    cur.close()
    conn.close()


def create_session(title, device_name=""):
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO meeting_sessions (title, transcript, summary, device_name) VALUES (%s, %s, %s, %s)",
        (title, "", "", device_name)
    )
    conn.commit()
    sid = cur.lastrowid
    cur.close()
    conn.close()
    return sid


def update_transcript(session_id, transcript):
    if not session_id:
        return
    conn = _conn()
    cur = conn.cursor()
    cur.execute("UPDATE meeting_sessions SET transcript = %s WHERE id = %s", (transcript, session_id))
    conn.commit()
    cur.close()
    conn.close()


def update_summary(session_id, summary):
    if not session_id:
        return
    conn = _conn()
    cur = conn.cursor()
    cur.execute("UPDATE meeting_sessions SET summary = %s WHERE id = %s", (summary, session_id))
    conn.commit()
    cur.close()
    conn.close()


def update_qa(session_id, qa_json):
    if not session_id:
        return
    conn = _conn()
    cur = conn.cursor()
    cur.execute("UPDATE meeting_sessions SET qa_log = %s WHERE id = %s", (qa_json, session_id))
    conn.commit()
    cur.close()
    conn.close()


def list_sessions():
    conn = _conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT id, title, device_name, created_at,
               (transcript IS NOT NULL AND transcript != '') AS has_transcript,
               (summary    IS NOT NULL AND summary    != '') AS has_summary,
               (qa_log     IS NOT NULL AND qa_log     != '') AS has_qa
        FROM meeting_sessions
        ORDER BY created_at DESC
        LIMIT 50
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    for r in rows:
        if r["created_at"]:
            r["created_at"] = r["created_at"].strftime("%d/%m/%Y %H:%M")
    return rows


def get_session(session_id):
    conn = _conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM meeting_sessions WHERE id = %s", (session_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    if row:
        for k in ("created_at", "updated_at"):
            if row.get(k):
                row[k] = row[k].strftime("%d/%m/%Y %H:%M:%S")
    return row


def delete_session(session_id):
    conn = _conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM meeting_sessions WHERE id = %s", (session_id,))
    conn.commit()
    cur.close()
    conn.close()
