from flask import Flask, render_template, request, redirect, url_for, flash, session, send_from_directory
from werkzeug.utils import secure_filename
import pywhatkit
import pyautogui
import threading
import sqlite3
import os
import random
import time
import urllib.parse
import json
from datetime import datetime

app = Flask(__name__)
app.secret_key = "medsafe_ultimate_key"

# --- CONFIGURATION ---
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
if not os.path.exists(UPLOAD_FOLDER): os.makedirs(UPLOAD_FOLDER)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# --- DATABASE SETUP ---
def init_db():
    conn = sqlite3.connect('medical.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users 
                 (id INTEGER PRIMARY KEY, name TEXT, phone TEXT, role TEXT, 
                  license TEXT, password TEXT, blood TEXT, uid TEXT, created_at TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS vitals 
                 (id INTEGER PRIMARY KEY, uid TEXT, date TEXT, 
                  systolic INTEGER, diastolic INTEGER, sugar INTEGER)''')
    c.execute('''CREATE TABLE IF NOT EXISTS tracker 
                 (id INTEGER PRIMARY KEY, uid TEXT, date TEXT, 
                  morning INTEGER DEFAULT 0, night INTEGER DEFAULT 0)''')
    conn.commit()
    conn.close()

init_db()

# --- ROBUST WHATSAPP ENGINE ---
def trigger_auto_whatsapp(phone, message):
    def task():
        try:
            # 1. Clean Phone Number
            clean_phone = str(phone).replace(" ", "").replace("-", "")
            if len(clean_phone) == 10: clean_phone = "+91" + clean_phone
            
            print(f"\n[WHATSAPP] ⏳ Attempting to open WhatsApp for: {clean_phone}")
            
            # 2. Increase Wait Time to 30s (Fixes "Browser not opening" issue)
            pywhatkit.sendwhatmsg_instantly(clean_phone, message, wait_time=30, tab_close=True, close_time=5)
            
            # 3. Press Enter to Send
            time.sleep(3)
            pyautogui.press('enter')
            time.sleep(1)
            pyautogui.press('enter')
            print("[WHATSAPP] ✅ Message Sent Successfully")
            
        except Exception as e:
            print(f"[WHATSAPP] ⚠️ Auto-send failed (Check Browser): {e}")

    # Run in background so the website doesn't freeze
    thread = threading.Thread(target=task)
    thread.start()

def create_wa_link(phone, msg):
    clean_phone = str(phone).strip().replace('+', '')
    if len(clean_phone) == 10: clean_phone = "91" + clean_phone
    return f"https://web.whatsapp.com/send?phone={clean_phone}&text={urllib.parse.quote(msg)}"

# --- ROUTES ---

@app.route('/')
def home(): return redirect(url_for('login'))

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        role = request.form['role']
        # FORCE UPPERCASE UID
        uid = f"P-{random.randint(10000,99999)}" if role == 'patient' else ""
        
        conn = sqlite3.connect('medical.db')
        c = conn.cursor()
        c.execute("INSERT INTO users (name, phone, role, license, password, blood, uid, created_at) VALUES (?,?,?,?,?,?,?,?)",
                  (request.form['name'], request.form['phone'], role, request.form.get('license',''), 
                   request.form.get('password',''), request.form.get('blood',''), uid, datetime.now().strftime("%Y-%m-%d")))
        conn.commit()
        conn.close()
        
        if role == 'patient':
            msg = f"Welcome to MedSafe {request.form['name']}! Your ID is: {uid}"
            trigger_auto_whatsapp(request.form['phone'], msg)
            return render_template('signup_success.html', uid=uid, name=request.form['name'], whatsapp_link=create_wa_link(request.form['phone'], msg))
        return redirect(url_for('login'))
    return render_template('signup.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        role = request.form['role']
        conn = sqlite3.connect('medical.db')
        c = conn.cursor()
        
        if role == 'patient':
            # FIX: Force Uppercase & No Spaces
            input_uid = request.form['uid'].strip().upper().replace(" ", "")
            c.execute("SELECT * FROM users WHERE uid=? AND role='patient'", (input_uid,))
        elif role == 'doctor':
            c.execute("SELECT * FROM users WHERE license=? AND role='doctor'", (request.form['license'],))
        elif role == 'hospital':
            c.execute("SELECT * FROM users WHERE license=? AND password=? AND role='hospital'", 
                      (request.form['license'], request.form['password']))
            if c.fetchone():
                session['role'] = 'hospital'
                return redirect(url_for('hospital_home'))
            return redirect(url_for('login'))

        user = c.fetchone()
        conn.close()

        if user:
            otp = str(random.randint(1000, 9999))
            session['otp'] = otp
            session['role'] = role
            if role == 'patient': 
                session['uid'] = user[7]
                session['name'] = user[1]
                session['phone'] = user[2]
            if role == 'doctor': 
                session['doctor_name'] = user[1]
            
            # --- BACKUP: PRINT OTP TO TERMINAL ---
            print("------------------------------------------------")
            print(f"🔑 LOGIN OTP for {user[1]}: {otp}")
            print("------------------------------------------------")
            
            msg = f"MedSafe Login OTP: {otp}"
            trigger_auto_whatsapp(user[2], msg)
            
            return render_template('login.html', otp_sent=True, msg="OTP Sent! (Check WhatsApp or Terminal)", whatsapp_link=create_wa_link(user[2], msg))
            
    return render_template('login.html', otp_sent=False)

@app.route('/verify_otp', methods=['POST'])
def verify_otp():
    if request.form['otp'].strip() == session.get('otp'):
        if session['role'] == 'patient': return redirect(url_for('patient_home'))
        if session['role'] == 'doctor': return redirect(url_for('doctor_home'))
    flash("Invalid OTP", "error")
    return redirect(url_for('login'))

# --- PATIENT DASHBOARD ---
@app.route('/patient_home')
def patient_home():
    if session.get('role') != 'patient': return redirect(url_for('login'))
    uid = session.get('uid')
    
    # MATCH FILES (Case Insensitive)
    all_files = os.listdir(app.config['UPLOAD_FOLDER'])
    records = [f for f in all_files if f.upper().startswith(uid.upper())]
    
    # Graphs & Tracker
    conn = sqlite3.connect('medical.db')
    c = conn.cursor()
    c.execute("SELECT date, systolic, diastolic, sugar FROM vitals WHERE uid=? ORDER BY id DESC LIMIT 7", (uid,))
    vitals = c.fetchall()
    c.execute("SELECT morning, night FROM tracker WHERE uid=? AND date=?", (uid, datetime.now().strftime("%Y-%m-%d")))
    tracker = c.fetchone() or (0,0)
    conn.close()

    dates = [x[0] for x in vitals][::-1]
    bp = [x[1] for x in vitals][::-1]
    sugar = [x[3] for x in vitals][::-1]

    return render_template('patient_home.html', records=records, uid=uid, name=session['name'],
                           dates=json.dumps(dates), bp_sys=json.dumps(bp), sugar=json.dumps(sugar),
                           track_m=tracker[0], track_n=tracker[1])

@app.route('/add_vitals', methods=['POST'])
def add_vitals():
    conn = sqlite3.connect('medical.db')
    c = conn.cursor()
    c.execute("INSERT INTO vitals (uid, date, systolic, diastolic, sugar) VALUES (?,?,?,?,?)",
              (session['uid'], datetime.now().strftime("%d-%b"), request.form['sys'], request.form['dia'], request.form['sugar']))
    conn.commit()
    conn.close()
    return redirect(url_for('patient_home'))

@app.route('/update_tracker/<time>')
def update_tracker(time):
    uid = session['uid']
    today = datetime.now().strftime("%Y-%m-%d")
    conn = sqlite3.connect('medical.db')
    c = conn.cursor()
    c.execute("SELECT id FROM tracker WHERE uid=? AND date=?", (uid, today))
    if not c.fetchone(): c.execute("INSERT INTO tracker (uid, date, morning, night) VALUES (?, ?, 0, 0)", (uid, today))
    col = "morning" if time == "m" else "night"
    c.execute(f"UPDATE tracker SET {col} = 1 WHERE uid=? AND date=?", (uid, today))
    conn.commit()
    conn.close()
    return redirect(url_for('patient_home'))

@app.route('/emergency_sos')
def emergency_sos():
    msg = f"🚨 SOS! Patient {session['name']} needs help!"
    trigger_auto_whatsapp(session['phone'], msg)
    flash("🚨 SOS SENT!", "error")
    return redirect(url_for('patient_home'))

# --- DOCTOR DASHBOARD ---
@app.route('/doctor_home', methods=['GET', 'POST'])
def doctor_home():
    if session.get('role') != 'doctor': return redirect(url_for('login'))
    
    if request.method == 'POST' and 'search_id' in request.form:
        # CLEAN ID
        pid = request.form['search_id'].strip().upper().replace(" ", "")
        conn = sqlite3.connect('medical.db')
        c = conn.cursor()
        c.execute("SELECT * FROM users WHERE uid=? AND role='patient'", (pid,))
        pt = c.fetchone()
        conn.close()
        
        if pt:
            otp = str(random.randint(1000, 9999))
            session['access_otp'] = otp
            session['access_pid'] = pid
            session['access_phone'] = pt[2]
            
            print(f"🔐 DOCTOR ACCESS OTP: {otp}") # Backup to Terminal
            msg = f"Dr. {session.get('doctor_name')} requesting access. OTP: {otp}"
            trigger_auto_whatsapp(pt[2], msg)
            return render_template('doctor_home.html', step="verify", pid=pid, whatsapp_link=create_wa_link(pt[2], msg))
        else:
            flash("Patient Not Found", "error")

    elif request.method == 'POST' and 'otp_check' in request.form:
        if request.form['otp_check'] == session.get('access_otp'):
            pid = session.get('access_pid')
            files = [f for f in os.listdir(app.config['UPLOAD_FOLDER']) if f.upper().startswith(pid.upper())]
            return render_template('doctor_home.html', step="view", records=files, pid=pid)
        else:
            flash("Wrong OTP", "error")
            return render_template('doctor_home.html', step="verify", pid=session.get('access_pid'))

    return render_template('doctor_home.html', step="search")

@app.route('/break_glass')
def break_glass():
    pid = session.get('access_pid')
    msg = f"🚨 SECURITY: Dr. {session.get('doctor_name')} FORCEFULLY accessed your records."
    trigger_auto_whatsapp(session['access_phone'], msg)
    files = [f for f in os.listdir(app.config['UPLOAD_FOLDER']) if f.upper().startswith(pid.upper())]
    return render_template('doctor_home.html', step="view", records=files, pid=pid, emergency=True)

@app.route('/save_prescription', methods=['POST'])
def save_prescription():
    pid = request.form['patient_id']
    diag = request.form['diagnosis']
    meds = request.form['medicines']
    
    filename = f"{pid}_{datetime.now().strftime('%Y-%m-%d')}_Prescription.html"
    path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    
    html = f"""
    <html><body style='font-family:sans-serif; padding:40px; border:2px solid #007bff; border-radius:20px;'>
        <h1 style='color:#007bff;'>🏥 MedSafe Prescription</h1>
        <hr>
        <p><b>Dr:</b> {session.get('doctor_name')} | <b>Date:</b> {datetime.now()}</p>
        <h3>Diagnosis: {diag}</h3>
        <h3>Rx:</h3><pre style='font-size:16px; background:#f8f9fa; padding:20px;'>{meds}</pre>
    </body></html>
    """
    # UTF-8 SAVE (Prevents Emoji Crash)
    with open(path, 'w', encoding='utf-8') as f: f.write(html)
    flash("Prescription Saved!", "success")
    return redirect(url_for('doctor_home'))

# --- HOSPITAL ---
@app.route('/hospital_home')
def hospital_home(): return render_template('hospital_home.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files: return redirect(url_for('hospital_home'))
    f = request.files['file']
    if f.filename == '': return redirect(url_for('hospital_home'))

    # CLEAN ID (Remove Spaces, Uppercase)
    pid = request.form['patient_id'].strip().upper().replace(" ", "")
    final_name = f"{pid}_{datetime.now().strftime('%Y-%m-%d')}_{secure_filename(f.filename)}"
    
    f.save(os.path.join(app.config['UPLOAD_FOLDER'], final_name))
    flash(f"Uploaded for {pid}", "success")
    return redirect(url_for('hospital_home'))

@app.route('/uploads/<filename>')
def download_file(filename): return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('login'))

if __name__ == '__main__':
    app.run(debug=True, port=5000)