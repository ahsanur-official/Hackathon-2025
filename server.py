from flask import Flask, render_template, request, jsonify, redirect, url_for, send_from_directory, flash
from flask_socketio import SocketIO, emit, join_room, leave_room
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
import datetime
import json
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = 'super_secret_key_for_security_v3'
app.config['UPLOAD_FOLDER'] = 'video clips' 

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

socketio = SocketIO(app)

if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

# --- ফাইল নাম ---
ALERTS_FILE = 'db_alerts.json'
USERS_FILE = 'db_users.json'
CENTERS_FILE = 'db_centers.json'
ROOMS_FILE = 'db_rooms.json'

# --- ডিফল্ট ডেটা ---
DEFAULT_CENTERS = [{"id": 1, "name": "Main Campus"}]
DEFAULT_ROOMS = [{"id": 1, "name": "Room 101", "center_id": 1}]

# --- মনিটরিং স্ট্যাটাস ---
MONITORING_STATE = {}

# --- ডেটা লোড/সেভ ফাংশন ---
def load_data(filename, default_data=None):
    if not os.path.exists(filename):
        if default_data is None: default_data = []
        save_data(filename, default_data)
        return default_data
    try:
        with open(filename, 'r', encoding='utf-8') as f:
            content = f.read()
            return json.loads(content) if content else (default_data or [])
    except:
        return default_data or []

def save_data(filename, data):
    with open(filename, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

# --- ইউজার ক্লাস ---
class User(UserMixin):
    def __init__(self, id, username, password_hash):
        self.id = id
        self.username = username
        self.password_hash = password_hash

@login_manager.user_loader
def load_user(user_id):
    users = load_data(USERS_FILE, [])
    user_data = next((u for u in users if u['id'] == user_id), None)
    if user_data:
        return User(user_data['id'], user_data['username'], user_data['password_hash'])
    return None

users = load_data(USERS_FILE, [])
if not any(u['username'] == 'admin' for u in users):
    default_admin = {"id": "1", "username": "admin", "password_hash": generate_password_hash("password123")}
    users.append(default_admin)
    save_data(USERS_FILE, users)

# --- রুটস ---
@app.route('/')
def invigilator_dashboard():
    return render_template('dashboard.html')

@app.route('/get_centers')
def get_centers():
    centers = load_data(CENTERS_FILE, DEFAULT_CENTERS)
    return jsonify(centers)

@app.route('/get_rooms/<int:center_id>')
def get_rooms(center_id):
    rooms = load_data(ROOMS_FILE, DEFAULT_ROOMS)
    center_rooms = [r for r in rooms if r['center_id'] == center_id]
    return jsonify(center_rooms)

# --- SocketIO ইভেন্টস ---
@socketio.on('join_room')
def on_join(data):
    room_id_str = f"room_{data['room']}"
    join_room(room_id_str)
    MONITORING_STATE[room_id_str] = True
    print(f'Joined {room_id_str}. Monitoring ON.')
    emit('monitoring_status', {'status': 'ON'}, to=room_id_str)

@socketio.on('leave_room')
def on_leave(data):
    room_id_str = f"room_{data['room']}"
    leave_room(room_id_str)

@socketio.on('toggle_monitoring')
def on_toggle_monitoring(data):
    room_id_str = f"room_{data['room_id']}"
    state = data['state'] 
    MONITORING_STATE[room_id_str] = state
    status = "ON" if state else "OFF"
    print(f"Monitoring for {room_id_str} is now {status}")
    emit('monitoring_status', {'status': status}, to=room_id_str)

# --- অথেন্টিকেশন ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        users = load_data(USERS_FILE, [])
        user_data = next((u for u in users if u['username'] == username), None)
        if user_data and check_password_hash(user_data['password_hash'], password):
            user = User(user_data['id'], user_data['username'], user_data['password_hash'])
            login_user(user)
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid credentials', 'danger')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        users = load_data(USERS_FILE, [])
        if any(u['username'] == username for u in users):
            flash('Username exists', 'warning')
        else:
            new_user = {"id": str(len(users) + 1), "username": username, "password_hash": generate_password_hash(password)}
            users.append(new_user)
            save_data(USERS_FILE, users)
            return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/admin')
@login_required
def admin_redirect():
    return redirect(url_for('admin_dashboard'))

# --- ড্যাশবোর্ড স্ট্যাটস ---
def get_dashboard_stats():
    alerts = load_data(ALERTS_FILE, [])
    rooms = load_data(ROOMS_FILE, DEFAULT_ROOMS)
    today_str = datetime.date.today().strftime("%Y-%m-%d")
    today_alerts = sum(1 for a in alerts if a['time'].startswith(today_str))
    
    incident_types = {}
    for a in alerts:
        simple_type = a['type'].split(':')[0]
        incident_types[simple_type] = incident_types.get(simple_type, 0) + 1
        
    alerts_over_time = {"Morning": 0, "Afternoon": 0, "Evening": 0}
    for a in alerts:
        h = int(a['time'][11:13])
        if 6 <= h < 12: alerts_over_time["Morning"] += 1
        elif 12 <= h < 18: alerts_over_time["Afternoon"] += 1
        else: alerts_over_time["Evening"] += 1

    stats = {"total_alerts": len(alerts), "today_alerts": today_alerts, "total_rooms": len(rooms)}
    charts = {
        "incident_types": {"labels": list(incident_types.keys()), "data": list(incident_types.values())},
        "alerts_over_time": {"labels": list(alerts_over_time.keys()), "data": list(alerts_over_time.values())}
    }
    return stats, charts

@app.route('/admin/dashboard')
@login_required
def admin_dashboard():
    stats, charts = get_dashboard_stats()
    return render_template('admin_dashboard.html', stats=stats, charts=charts)

# --- আপডেটেড: admin_review (রুমের নাম যোগ করা হয়েছে) ---
@app.route('/admin/review')
@login_required
def admin_review():
    alerts = load_data(ALERTS_FILE, [])
    rooms = load_data(ROOMS_FILE, DEFAULT_ROOMS)
    
    # রুমের ID এবং নামের একটি ম্যাপ তৈরি করা
    room_name_map = {room['id']: room['name'] for room in rooms}

    incident_type = request.args.get('incident_type')
    sort_by = request.args.get('sort_by', 'newest')

    processed_alerts = []
    for alert in alerts:
        # রুমের নামটি অ্যালার্ট অবজেক্টে যোগ করা
        room_id = alert.get('room_id')
        alert['room_name'] = room_name_map.get(room_id, f"ID {room_id}") # ফলব্যাক
        
        if incident_type and incident_type not in alert['type']:
            continue
            
        processed_alerts.append(alert)
    
    processed_alerts = sorted(processed_alerts, key=lambda x: x['time'], reverse=(sort_by == 'newest'))
    
    alert_types = [
        "Critical: Face Not Visible", 
        "Suspicious: Looking LEFT", 
        "Suspicious: Looking RIGHT", 
        "Critical: Looking DOWN (Phone?)"
    ]
    
    return render_template('admin_review.html', alerts=processed_alerts, alert_types=alert_types)


# --- ম্যানেজমেন্ট রুটস (সেন্টার/রুম) ---
@app.route('/admin/centers', methods=['GET', 'POST'])
@login_required
def admin_manage_centers():
    centers = load_data(CENTERS_FILE, DEFAULT_CENTERS)
    if request.method == 'POST':
        name = request.form.get('center_name')
        if name:
            new_id = (max(c['id'] for c in centers) + 1) if centers else 1
            centers.append({"id": new_id, "name": name})
            save_data(CENTERS_FILE, centers)
        return redirect(url_for('admin_manage_centers'))
    return render_template('admin_centers.html', centers=centers)

@app.route('/admin/centers/delete/<int:id>')
@login_required
def delete_center(id):
    centers = [c for c in load_data(CENTERS_FILE, DEFAULT_CENTERS) if c['id'] != id]
    save_data(CENTERS_FILE, centers)
    rooms = [r for r in load_data(ROOMS_FILE, DEFAULT_ROOMS) if r['center_id'] != id]
    save_data(ROOMS_FILE, rooms)
    flash('Center and associated rooms deleted', 'success')
    return redirect(url_for('admin_manage_centers'))

@app.route('/admin/rooms', methods=['GET', 'POST'])
@login_required
def admin_manage_rooms():
    rooms = load_data(ROOMS_FILE, DEFAULT_ROOMS)
    centers = load_data(CENTERS_FILE, DEFAULT_CENTERS)
    if request.method == 'POST':
        name = request.form.get('room_name')
        cid = int(request.form.get('center_id'))
        if name:
            new_id = (max(r['id'] for r in rooms) + 1) if rooms else 1
            rooms.append({"id": new_id, "name": name, "center_id": cid})
            save_data(ROOMS_FILE, rooms)
        return redirect(url_for('admin_manage_rooms'))
    
    room_data = []
    for r in rooms:
        c_name = next((c['name'] for c in centers if c['id'] == r['center_id']), "Unknown")
        room_data.append({"room": r, "center_name": c_name})
    return render_template('admin_rooms.html', room_data=room_data, centers=centers)

@app.route('/admin/rooms/delete/<int:id>')
@login_required
def delete_room(id):
    rooms = [r for r in load_data(ROOMS_FILE, DEFAULT_ROOMS) if r['id'] != id]
    save_data(ROOMS_FILE, rooms)
    return redirect(url_for('admin_manage_rooms'))

# --- মেইন অ্যালার্ট রিসিভার ---
@app.route('/alert', methods=['POST'])
def receive_alert():
    data = request.json
    room_id = data.get('room_id', 'unknown_room')
    room_id_str = f"room_{room_id}"

    is_monitoring_on = MONITORING_STATE.get(room_id_str, True)
    
    if not is_monitoring_on:
        print(f"🚫 Alert Ignored: Monitoring is OFF for {room_id_str}")
        return jsonify({"status": "monitoring_off"}), 200

    all_alerts = load_data(ALERTS_FILE, [])
    alert_entry = {
        'student_id': data.get('student_id'),
        'type': data.get('type'),
        'time': datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        'video_clip_path': data.get('clip_path', None),
        'room_id': int(room_id) # ID কে int হিসেবে সেভ করা
    }
    all_alerts.append(alert_entry)
    save_data(ALERTS_FILE, all_alerts)
    
    socketio.emit('new_alert', alert_entry, to=room_id_str)
    return jsonify({"status": "success_saved"}), 200

@app.route('/video_clips/<path:filename>')
def get_clip(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

if __name__ == '__main__':
    print("--- Starting Server (Python 3.10 + MediaPipe ready) ---")
    socketio.run(app, debug=True, allow_unsafe_werkzeug=True)