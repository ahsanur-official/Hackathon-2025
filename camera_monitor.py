import cv2
import mediapipe as mp
import time
import requests
import os
import threading
import datetime

# --- কনফিগারেশন ---
ROOM_ID = 1  # এই ক্যামেরাটি রুম ১-এর জন্য।
SERVER_URL = "http://127.0.0.1:5000/alert"
CLIP_FOLDER = "video clips"
HOLD_TIME_THRESHOLD = 3.0 # ৩ সেকেন্ড রুল
FPS = 20.0 # ভিডিও ফ্রেম রেট

if not os.path.exists(CLIP_FOLDER):
    os.makedirs(CLIP_FOLDER)

# MediaPipe ফেস মেশ সেটআপ
mp_face_mesh = mp.solutions.face_mesh
face_mesh = mp_face_mesh.FaceMesh(
    max_num_faces=5, 
    min_detection_confidence=0.5, 
    min_tracking_confidence=0.5)

# --- ক্যামেরা খোলার চেষ্টা ---
print("Trying to open camera...")
cap = cv2.VideoCapture(0) 
if not cap.isOpened():
    print("Camera index 0 failed. Trying index 1...")
    cap = cv2.VideoCapture(1) 
    if not cap.isOpened():
        print("Error: Could not open any camera.")
        exit()
cap.set(cv2.CAP_PROP_FPS, FPS)
print("Camera opened successfully.")

# --- নতুন: রেকর্ডিং স্টেট ভেরিয়েবল ---
is_recording = False
video_out = None
current_clip_name = None
current_recording_state = None # কী রেকর্ড হচ্ছে? (e.g., "Looking LEFT")

# --- ডিটেকশন স্টেট ভেরিয়েবল ---
suspicious_start_time = None
current_suspicious_state = None # AI কী দেখছে? (e.g., "Looking LEFT")
last_alert_time = 0

# --- নতুন: রেকর্ডিং শুরু করার ফাংশন ---
def start_recording(state):
    global is_recording, video_out, current_clip_name, current_recording_state, last_alert_time
    
    # যদি একই ইভেন্ট এরইমধ্যে রেকর্ড হতে থাকে, তবে নতুন করে শুরু করার দরকার নেই
    if is_recording and current_recording_state == state:
        return

    print(f"--- 3-second threshold reached for {state}. Starting recording... ---")
    is_recording = True
    current_recording_state = state
    
    timestamp_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    alert_type_simple = state.split(': ')[-1].split(' ')[0]
    current_clip_name = f"Room{ROOM_ID}_{alert_type_simple}_{timestamp_str}.webm"
    out_path = os.path.join(CLIP_FOLDER, current_clip_name)
    
    fourcc = cv2.VideoWriter_fourcc(*'VP80') # WEBM কোডেক
    video_out = cv2.VideoWriter(out_path, fourcc, FPS, (640, 480)) # সাইজ (width, height)
    
    # সার্ভারে অ্যালার্ট পাঠানো (শুধুমাত্র একবার, রেকর্ডিং-এর শুরুতে)
    try:
        response = requests.post(SERVER_URL, json={
            "room_id": ROOM_ID,
            "type": state,
            "clip_path": current_clip_name
        })
        if response.status_code == 200 and response.json().get('status') == 'monitoring_off':
             print("Server ignored alert (Monitoring OFF).")
        else:
             print(f"⚠️ ALERT SENT: {state}")
        last_alert_time = time.time()
    except:
        print("Server connection failed.")

# --- নতুন: রেকর্ডিং বন্ধ করার ফাংশন ---
def stop_recording():
    global is_recording, video_out, current_recording_state
    if not is_recording: return
    
    print(f"--- Incident '{current_recording_state}' ended. Stopping recording. ---")
    print(f"✅ Evidence Saved: {current_clip_name}")
    
    is_recording = False
    if video_out:
        video_out.release()
    video_out = None
    current_recording_state = None

print(f"--- Room {ROOM_ID} Advanced Continuous Monitoring Started ---")

while cap.isOpened():
    success, original_frame = cap.read() # আসল ফ্রেম (রেকর্ডিং-এর জন্য)
    if not success: 
        time.sleep(0.1)
        continue

    # --- নতুন: রেকর্ডিং লজিক ---
    # যদি রেকর্ডিং চালু থাকে, তবে আসল ফ্রেমটি ভিডিও ফাইলে লেখা
    if is_recording and video_out is not None:
        video_out.write(original_frame)
    
    # --- ডিটেকশন লজিক ---
    image_flipped = cv2.flip(original_frame, 1) # উল্টানো ফ্রেম (প্রিভিউ-এর জন্য)
    rgb_image = cv2.cvtColor(image_flipped, cv2.COLOR_BGR2RGB)
    results = face_mesh.process(rgb_image)
    img_h, img_w, _ = image_flipped.shape
    
    room_state = "Normal" 
    suspicious_face_found = False

    if results.multi_face_landmarks:
        for face_landmarks in results.multi_face_landmarks:
            nose_tip = face_landmarks.landmark[1]
            x, y = nose_tip.x * img_w, nose_tip.y * img_h
            
            state_for_this_face = "Normal"
            if x < img_w * 0.30: 
                state_for_this_face = "Suspicious: Looking LEFT"
            elif x > img_w * 0.70: 
                state_for_this_face = "Suspicious: Looking RIGHT"
            elif y > img_h * 0.70: 
                state_for_this_face = "Critical: Looking DOWN (Phone?)"
            
            if state_for_this_face != "Normal":
                room_state = state_for_this_face
                suspicious_face_found = True
                cv2.circle(image_flipped, (int(x), int(y)), 7, (0, 0, 255), -1) # লাল বৃত্ত
                break # একজন সাসপিশিয়াস পেলেই লুপ ব্রেক
            else:
                cv2.circle(image_flipped, (int(x), int(y)), 7, (0, 255, 0), -1) # সবুজ বৃত্ত
        
        if not suspicious_face_found:
            room_state = "Normal"
    else:
        room_state = "Critical: Face Not Visible"

    # --- নতুন: স্টেট ম্যানেজমেন্ট (কখন রেকর্ডিং শুরু বা বন্ধ হবে) ---
    if room_state == "Normal":
        # যদি কোনো ঘটনা রেকর্ড হচ্ছিল, তবে তা এখন বন্ধ করা
        if is_recording:
            stop_recording()
        # টাইমার রিসেট
        suspicious_start_time = None
        current_suspicious_state = None
    
    else: # যদি সাসপিশিয়াস কিছু হয়
        # যদি এটি একটি নতুন ধরনের সাসপিশিয়াস আচরণ হয়
        if current_suspicious_state != room_state:
            if is_recording:
                stop_recording() # আগের রেকর্ডিং বন্ধ করা (যেমন: Left থেকে Down-এ গেলে)
            
            # নতুন আচরণের জন্য টাইমার শুরু করা
            current_suspicious_state = room_state
            suspicious_start_time = time.time()
        
        else: # যদি একই আচরণ চলতে থাকে
            if suspicious_start_time is None: 
                 suspicious_start_time = time.time()
                 
            elapsed = time.time() - suspicious_start_time
            
            if elapsed >= HOLD_TIME_THRESHOLD and not is_recording:
                start_recording(room_state)
            
   
    if current_suspicious_state:
        elapsed_display = time.time() - (suspicious_start_time or time.time())
        cv2.putText(image_flipped, f"State: {current_suspicious_state} ({elapsed_display:.1f}s)", (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 165, 255), 2)
    if is_recording:
         cv2.putText(image_flipped, f"RECORDING: {current_recording_state}", (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)

    cv2.imshow(f'Room {ROOM_ID} Monitor', image_flipped)
    if cv2.waitKey(5) & 0xFF == ord('q'): 
        break

if is_recording:
    stop_recording()
cap.release()
cv2.destroyAllWindows()