import os
import base64
import requests
import markdown

def youtube_search(query, max_results=5):
    api_key = os.getenv("YOUTUBE_API_KEY")
    url = "https://www.googleapis.com/youtube/v3/search"

    params = {
        "part": "snippet",
        "q": query,
        "type": "video",
        "maxResults": max_results,
        "key": api_key
    }

    response = requests.get(url, params=params)
    if response.status_code == 200:
        items = response.json().get("items", [])
        results = []
        for item in items:
            video_id = item["id"]["videoId"]
            title = item["snippet"]["title"]
            thumbnail = item["snippet"]["thumbnails"]["medium"]["url"]
            results.append({
                "title": title,
                "video_id": video_id,
                "thumbnail": thumbnail,
                "url": f"https://www.youtube.com/watch?v={video_id}"
            })
        return results
    else:
        print("YouTube API error:", response.text)
        return []
    

from flask import (
    Flask, render_template, request,
    redirect, url_for, session, send_from_directory, jsonify
)
from dotenv import load_dotenv

# Firebase Admin SDK
import firebase_admin
from firebase_admin import credentials, auth as firebase_auth
from firebase_admin import firestore
load_dotenv()


# Flask setup
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "supersecretkey")
app.config["UPLOAD_FOLDER"] = "uploads"
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

cred = credentials.Certificate("firebase-adminsdk.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_API_URL = f"https://generativelanguage.googleapis.com/v1/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"

@app.route("/", methods=["GET"])
def splash_screen():
    return render_template("loading.html")

@app.route("/auth", methods=["GET"])
def home():
    # Default to signup mode by passing a flag
    return render_template("auth.html", default_signup=True)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    data = request.get_json()
    email = data.get("email")
    password = data.get("password")
    name = data.get("name")
    surname = data.get("surname")

    if not email or not password or not name or not surname:
        return jsonify({'status': 'error', 'message': 'All fields are required.'}), 400

    try:
        # Create user in Firebase with display name
        user = firebase_auth.create_user(
            email=email,
            password=password,
            display_name=f"{name} {surname}"
        )
        # Save extra user info in Firestore
        db.collection("users").document(user.uid).set({
            "name": f"{name} {surname}",
            "email": email
        })
        return jsonify({'status': 'success', 'message': 'User registered successfully.'}), 200

    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 400

from flask import request, session, jsonify
from firebase_admin import auth as firebase_auth
from flask import request, redirect, render_template
from flask import flash

@app.route("/login", methods=["POST"])
def firebase_login():
    data = request.get_json()
    id_token = data.get("idToken")

    if not id_token:
        return jsonify({'error': 'Missing ID token'}), 400

    try:
        # Verify token
        decoded_token = firebase_auth.verify_id_token(id_token)
        uid = decoded_token['uid']      # <- Make sure you assign uid
        email = decoded_token.get('email')

        # Fetch from Firestore
        user_doc = db.collection("users").document(uid).get()
        user_data = user_doc.to_dict() if user_doc.exists else {}

        # Fall back to Firebase display name
        if not user_data.get("name"):
            user_record = firebase_auth.get_user(uid)
            user_data["name"] = user_record.display_name or "Unknown User"

        # Save to session
        session['user_uid'] = uid
        session['user_email'] = email
        session['user_name'] = user_data.get("name", "")

        return jsonify({'status': 'success', 'message': 'User authenticated'}), 200

    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 401

@app.route("/logout")
def logout():
    session.clear()
    print("🧾 Session contents:", dict(session))
    return redirect(url_for("home"))

@app.route("/index")
def index():
    print("🧾 Session contents:", dict(session))
    if "user_email" not in session:
        return redirect(url_for("home"))
    return render_template("index.html")

@app.route("/training")
def training():
    if "user_email" not in session:
        return redirect(url_for("home"))
    return render_template("training.html")

@app.route("/account")
def account():
    if "user_email" not in session:
        return redirect(url_for("home"))

    user = {
        'name': session.get("user_name", "Unknown User"),
        'email': session.get("user_email", "unknown@example.com"),
        'role': 'Farmer',
        'subscription': 'Premium'
    }
    return render_template('account.html', user=user)

@app.route('/update-profile', methods=['GET', 'POST'])
def update_profile():
    if "user_uid" not in session:
        flash('Please log in to update your profile.', 'error')
        return redirect(url_for('home'))

    uid = session['user_uid']
    
    # Load current user data from Firestore (more reliable than session alone)
    try:
        user_doc = db.collection('users').document(uid).get()
        if user_doc.exists:
            user_data = user_doc.to_dict()
            current_name = user_data.get('name', session.get('user_name', 'Unknown User'))
            current_email = user_data.get('email', session.get('user_email', 'unknown@example.com'))
            current_role = user_data.get('role', session.get('user_role', 'Farmer'))
        else:
            # Fallback to session if no Firestore doc
            current_name = session.get('user_name', 'Unknown User')
            current_email = session.get('user_email', 'unknown@example.com')
            current_role = session.get('user_role', 'Farmer')
    except Exception as e:
        print(f"Error loading user data: {e}")
        # Fallback
        current_name = session.get('user_name', 'Unknown User')
        current_email = session.get('user_email', 'unknown@example.com')
        current_role = session.get('user_role', 'Farmer')

    user = {
        'name': current_name,
        'email': current_email,
        'role': current_role
    }

    if request.method == 'POST':
        name = request.form.get('name').strip()
        email = request.form.get('email').strip().lower()
        role = request.form.get('role')

        # Validation
        if not name or not email or not role:
            flash('All fields are required.', 'error')
            return render_template('update_profile.html', user=user)

        valid_roles = ['Farmer', 'Agronomist', 'Researcher']
        if role not in valid_roles:
            flash('Invalid role selected.', 'error')
            return render_template('update_profile.html', user=user)

        try:
            # Update Firestore
            db.collection('users').document(uid).set({
                'name': name,
                'email': email,
                'role': role,
                'lastUpdated': firestore.SERVER_TIMESTAMP
            }, merge=True)

            # Update Firebase Auth display name
            firebase_auth.update_user(uid, display_name=name)

            # Update session
            session['user_name'] = name
            session['user_email'] = email
            session['user_role'] = role

            flash('Profile updated successfully!', 'success')
            return redirect(url_for('account'))

        except Exception as e:
            flash(f'Error updating profile: {str(e)}', 'error')
            return render_template('update_profile.html', user=user)

    # GET: Render the form with current data
    return render_template('update_profile.html', user=user)

@app.route('/settings', methods=['GET', 'POST'])
def settings():
    if "user_uid" not in session:
        flash('Please log in to access settings.', 'error')
        return redirect(url_for('home'))

    uid = session['user_uid']

    # Load current user preferences from Firestore
    try:
        user_doc = db.collection('users').document(uid).get()
        if user_doc.exists:
            user_data = user_doc.to_dict()
            preferences = user_data.get('preferences', {
                'darkmode': session.get('darkmode', 'disabled'),
                'language': user_data.get('language', 'en'),
                'crop_types': user_data.get('crop_types', ['wheat', 'corn', 'soy']),
                'notifications': user_data.get('notifications', {'email': True, 'sms': False})
            })
        else:
            preferences = {
                'darkmode': session.get('darkmode', 'disabled'),
                'language': 'en',
                'crop_types': ['wheat', 'corn', 'soy'],
                'notifications': {'email': True, 'sms': False}
            }
    except Exception as e:
        print(f"Error loading user preferences: {e}")
        preferences = {
            'darkmode': session.get('darkmode', 'disabled'),
            'language': 'en',
            'crop_types': ['wheat', 'corn', 'soy'],
            'notifications': {'email': True, 'sms': False}
        }

    user = {
        'name': session.get('user_name', 'Unknown User'),
        'email': session.get('user_email', 'unknown@example.com'),
        'preferences': preferences
    }

    if request.method == 'POST':
        darkmode = request.form.get('darkmode', 'disabled')
        language = request.form.get('language', 'en')
        crop_types = request.form.getlist('crop_types') or ['wheat', 'corn', 'soy']
        notifications = {
            'email': 'notify-email' in request.form,
            'sms': 'notify-sms' in request.form
        }

        try:
            # Update Firestore with preferences
            db.collection('users').document(uid).set({
                'preferences': {
                    'darkmode': darkmode,
                    'language': language,
                    'crop_types': crop_types,
                    'notifications': notifications
                },
                'lastUpdated': firestore.SERVER_TIMESTAMP
            }, merge=True)

            # Update session
            session['darkmode'] = darkmode
            session['language'] = language
            session['crop_types'] = crop_types
            session['notifications'] = notifications

            flash('Preferences saved successfully!', 'success')
            return redirect(url_for('settings'))

        except Exception as e:
            flash(f'Error saving preferences: {str(e)}', 'error')
            return render_template('settings.html', user=user)

    # GET: Render the settings page with current preferences
    return render_template('settings.html', user=user)

@app.route('/api/save-preferences', methods=['POST'])
def save_preferences():
    if "user_uid" not in session:
        return jsonify({'status': 'error', 'message': 'Please log in to save preferences.'}), 401

    uid = session['user_uid']
    data = request.get_json()

    if not data:
        return jsonify({'status': 'error', 'message': 'No data provided.'}), 400

    darkmode = data.get('darkmode', 'disabled')
    language = data.get('language', 'en')
    crop_types = data.get('crop_types', ['wheat', 'corn', 'soy'])
    notifications = data.get('notifications', {'email': True, 'sms': False})

    try:
        # Update Firestore
        db.collection('users').document(uid).set({
            'preferences': {
                'darkmode': darkmode,
                'language': language,
                'crop_types': crop_types,
                'notifications': notifications
            },
            'lastUpdated': firestore.SERVER_TIMESTAMP
        }, merge=True)

        # Update session
        session['darkmode'] = darkmode
        session['language'] = language
        session['crop_types'] = crop_types
        session['notifications'] = notifications

        return jsonify({'status': 'success', 'message': 'Preferences saved successfully!'}), 200

    except Exception as e:
        return jsonify({'status': 'error', 'message': f'Error saving preferences: {str(e)}'}), 500

@app.route("/analyze", methods=["POST"])
def analyze():
    if "user_email" not in session:
        return redirect(url_for("home"))

    image = request.files.get("image")
    task = request.form.get("task", "General analysis")

    if not image:
        return redirect(url_for("index"))

    TASK_MAP = {
        "🛡️ Pest & Disease Detection": "pest and disease detection",
        "🌿 Weed Management": "weed detection",
        "🌱 Soil Monitoring": "soil problem analysis"
    }

    session["analysis_type"] = TASK_MAP.get(task, "general analysis")

    # Save image to the uploads folder
    filename = image.filename
    image_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    image.save(image_path)

    with open(image_path, "rb") as img_file:
        image_data = base64.b64encode(img_file.read()).decode("utf-8")

    # Prepare Gemini prompt based on task
    if "Pest" in task:
        prompt = "Analyze this crop image for pests or diseases and suggest treatments. Make it simple and don't give any advice if it's not a plant with pests or diseases."
    elif "Weed" in task:
        prompt = "Identify any weed species in this crop image and recommend eco-friendly control methods. Make it simple and don't give any advice if it's not any type of weed."
    elif "Soil" in task:
        prompt = "Assess the soil in this image and provide tips to improve its health. Make it simple and don't give any advice if it's not soil."
    else:
        prompt = "Analyze this image and give farming-related insights."

    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {
                    "inline_data": {
                        "mime_type": "image/jpeg",
                        "data": image_data
                    }
                }
            ]
        }]
    }

    headers = {"Content-Type": "application/json"}

    try:
        response = requests.post(GEMINI_API_URL, headers=headers, json=payload)
        gemini_reply = response.json()
        raw_text = gemini_reply.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "No response received.")
        result = markdown.markdown(raw_text)
    except Exception as e:
        result = f"<strong>Error during analysis:</strong> {str(e)}"
        raw_text = result  # Save the same to Firestore so it's not None

    # Save result to Firestore
    try:
        user_email = session["user_email"]
        db.collection("analysis_results").add({
            "email": user_email,
            "task": task,
            "image_filename": filename,
            "result": raw_text,
            "timestamp": firestore.SERVER_TIMESTAMP
        })
    except Exception as e:
        print(f"⚠️ Firestore error: {e}")

    # Store result and image for this session
    session["analysis_result"] = result
    session["uploaded_image"] = filename
    session.pop("chat_history", None)
    session["last_diagnosis"] = result

    return redirect(url_for("result"))

#if the user ran “🛡️ Pest & Disease Detection”, they’ll land on the Visual Library with pest-related tutorials
    return redirect(url_for("video_library", q=task))



@app.route("/result")
def result():
    if "user_email" not in session:
        return redirect(url_for("home"))

    # Retrieve data specific to the user's session
    result_html = session.get("analysis_result")
    image_filename = session.get("uploaded_image")

    if not result_html or not image_filename:
        return render_template("result.html", result="<p>No analysis result found.</p>", image_filename=None)

    return render_template("result.html", result=result_html, image_filename=image_filename)

@app.route("/uploads/<filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)

import re

def clean_markdown(text):
    text = text.strip()
    text = re.sub(r'\r\n|\r', '\n', text) 
    text = re.sub(r'\n{3,}', '\n\n', text)  
    return text

import json
import markdown
from flask import request, session, jsonify
import requests

@app.route("/api/chat", methods=["POST"])
def chat_about_result():
    if "user_email" not in session:
        return jsonify({"answer": "⚠️ Please log in first."}), 401

    question = request.json.get("question", "").strip()
    if not question:
        return jsonify({"answer": "❓ Please enter a valid question."}), 400

    context = session.get("analysis_result", "No analysis result available.")
    functionality = session.get("analysis_type", "unknown analysis type")

    system_prompt = (
        "You are a helpful and friendly farming assistant. You are given a crop analysis result along with the type of analysis performed.\n\n"
        f"🔍 Current analysis type: {functionality} (either 'pest and disease detection', 'weed detection', or 'soil problem analysis')\n"
        f"📊 Crop analysis result:\n{context}\n\n"
        "Please respond based on the type of user question:\n"
        "1. 💬 If the user is being friendly or says hello, respond casually with a greeting — don’t include crop info.\n"
        "2. 🌿 If the question is about the **current analysis type**, answer clearly and helpfully.\n"
        "3. 🚫 If the question is about a **different analysis type**, respond kindly but clearly with:\n"
        "   “This result is for **{functionality}** only. Please upload a new image to run a different analysis.”\n"
        "   - Don’t offer to switch or explain other types.\n"
        "4. ❓ If the question is unrelated to farming (like 'what are you' or 'who made you'), respond playfully with something like:\n"
        "   “I’m your friendly farming assistant 🤖🌾 here to help with crop analysis!”\n\n"
        "When answering crop-related questions:\n"
        "- Use short headings and bullet points if helpful\n"
        "- Add emojis to make the reply more friendly 😊\n"
        "- Keep responses simple and minimal, but not too minimal — don’t overwhelm the user"
    )

    chat_history = session.get("chat_history", [])

    if not chat_history:
        chat_history.append({"role": "user", "parts": [{"text": system_prompt}]})

    chat_history.append({"role": "user", "parts": [{"text": question}]})

    payload = {"contents": chat_history}

    try:
        print("📤 Payload to Gemini:\n", json.dumps(payload, indent=2))
        response = requests.post(
            GEMINI_API_URL,
            headers={"Content-Type": "application/json"},
            json=payload
        )
        response.raise_for_status()
        gemini_reply = response.json()

        raw_text = (
            gemini_reply.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )

        if not raw_text:
            return jsonify({"answer": "⚠️ Sorry, I couldn't generate a response. Please try again."})

        chat_history.append({"role": "model", "parts": [{"text": raw_text}]})
        session["chat_history"] = chat_history

        cleaned = clean_markdown(raw_text)
        formatted_answer = markdown.markdown(cleaned)

        return jsonify({"answer": formatted_answer})

    except Exception as e:
        print("❌ Chatbot error:", e)
        return jsonify({"answer": "⚠️ Something went wrong. Try again later."}), 500
 
@app.route("/api/tip")
def get_tip():
    if "user_email" not in session:
        return jsonify({"tip": "Not logged in."}), 401

    user_email = session["user_email"]
    now = datetime.now(timezone.utc)

    try:
        # ✅ Check if user has uploaded at least one analysis
        user_analysis = list(
            db.collection("analysis_results")
            .where("email", "==", user_email)
            .limit(1)
            .stream()
        )

        if not user_analysis:
            return jsonify({
                "tip": "🌱 No tip available yet. Upload an image to get personalized advice!"
            })

        # ✅ Only proceed if analysis exists
        tip_doc_ref = db.collection("user_tips").document(user_email)
        tip_doc = tip_doc_ref.get()

        if tip_doc.exists:
            tip_data = tip_doc.to_dict()
            last_generated = tip_data.get("timestamp")

            if hasattr(last_generated, 'to_datetime'):
                last_generated = last_generated.to_datetime()

            if last_generated is None or (now - last_generated).total_seconds() > 60:
                tip = generate_farming_tip(user_email)
                tip_doc_ref.set({"tip": tip, "timestamp": now})
            else:
                tip = tip_data.get("tip", "No tip found.")
        else:
            tip = generate_farming_tip(user_email)
            tip_doc_ref.set({"tip": tip, "timestamp": now})

        tip_html = markdown.markdown(tip)
        return jsonify({"tip": tip_html})

    except Exception as e:
        print("🔥 Error in /api/tip:", e)
        return jsonify({"tip": "⚠️ Unable to fetch tip."}), 500

from datetime import datetime, timezone
import requests 

def generate_farming_tip(user_email):
    last_result_doc = db.collection("analysis_results")\
        .where("email", "==", user_email)\
        .order_by("timestamp", direction=firestore.Query.DESCENDING)\
        .limit(1)\
        .stream()

    last_result_text = "Give me a helpful farming tip."
    for doc in last_result_doc:
        data = doc.to_dict()
        last_result_text = (
            f"Based on this analysis result: {data.get('result', '')}, give me a simple, practical farming tip. "
            "Only proceed if the content is related to farming. "
            "If the image or result is unrelated to farming, ignore it and do not give any tip related to it. "
            "Format the output by starting with a bold heading followed by a colon (e.g., **Irrigation Tip:**), "
            "then provide the tip text without any other bold formatting. Keep the tip short and practical."
        )

    gemini_payload = {
        "contents": [{
            "parts": [
                {"text": last_result_text}
            ]
        }]
    }

    try:
        response = requests.post(GEMINI_API_URL, headers={"Content-Type": "application/json"}, json=gemini_payload)
        gemini_reply = response.json()

        return gemini_reply.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "Stay consistent with watering and rotate crops.")
    except Exception as e:
        print("⚠️ Gemini API Error:", e)
        return "Unable to fetch tip at the moment."

@app.route("/dashboard")
def dashboard():
    if "user_email" not in session:
        return redirect(url_for("home"))

    user_email = session["user_email"]
    analyses = []
    tip = "🌱 No tip available yet."
    now = datetime.now(timezone.utc)

    try:
        # 1. Get recent analyses
        docs = db.collection("analysis_results") \
                 .where("email", "==", user_email) \
                 .order_by("timestamp", direction=firestore.Query.DESCENDING) \
                 .stream()

        for doc in docs:
            data = doc.to_dict()
            analysis_obj = {
                "id": doc.id,
                "task": data.get("task", "Unknown Task"),
                "image_filename": data.get("image_filename"),
                "result": data.get("result"),
                "timestamp": data.get("timestamp")
            }
            analyses.append(analysis_obj)

        # 2. Only proceed with tip generation if the user has at least one analysis
        if analyses:
            # 2a. Check for recent tip in Firestore
            tip_doc_ref = db.collection("user_tips").document(user_email)
            tip_doc = tip_doc_ref.get()

            if tip_doc.exists:
                tip_data = tip_doc.to_dict()
                last_generated = tip_data.get("timestamp")

                if hasattr(last_generated, 'to_datetime'):
                    last_generated = last_generated.to_datetime()

                if last_generated is None or (now - last_generated).total_seconds() > 30:
                    print("🔄 Tip is old or missing — generating new one.")
                    tip = generate_farming_tip(user_email)
                    tip_doc_ref.set({
                        "tip": tip,
                        "timestamp": now
                    })
                else:
                    tip = tip_data.get("tip", tip)
                    print("⏳ Reusing existing tip (still fresh):", tip)
            else:
                print("🆕 No tip found — generating and saving a new one.")
                tip = generate_farming_tip(user_email)
                tip_doc_ref.set({
                    "tip": tip,
                    "timestamp": now
                })
        else:
            print("🚫 No analysis found — skipping tip generation and storage.")

    except Exception as e:
        print("🔥 Firestore or Gemini Error:", e)

    tip_html = markdown.markdown(tip)
    return render_template("dashboard.html", analyses=analyses, tip_text=tip_html)

import markdown

@app.route("/analysis/<doc_id>")
def view_analysis(doc_id):
    if "user_email" not in session:
        return redirect(url_for("home"))

    try:
        doc = db.collection("analysis_results").document(doc_id).get()
        if not doc.exists:
            return "Analysis not found.", 404

        data = doc.to_dict()

        # Optional: check if the document belongs to the logged-in user
        if data["email"] != session["user_email"]:
            return "Unauthorized", 403

        # Convert Markdown to HTML for the result field
        result_html = markdown.markdown(data.get("result", ""))

        # Add the converted HTML to data or send separately
        return render_template("analysis_detail.html", analysis=data, result_html=result_html)

    except Exception as e:
        return f"Error: {str(e)}", 500

    
@app.route("/history")
def history():
    if "user_email" not in session:
        return redirect(url_for("home"))

    user_email = session["user_email"]
    docs = db.collection("analysis_results") \
             .where("email", "==", user_email) \
             .order_by("timestamp", direction=firestore.Query.DESCENDING) \
             .stream()

    analyses = []
    for doc in docs:
        data = doc.to_dict()
        analyses.append({
            "id": doc.id,
            "task": data.get("task", "Unknown Task"),
            "image_filename": data.get("image_filename"),
            "result": data.get("result"),
            "timestamp": data.get("timestamp")
        })

    return render_template("history.html", analyses=analyses)
import requests

# Replace with your actual key
YOUTUBE_API_KEY = "YOUR_YOUTUBE_API_KEY"

def fetch_youtube_videos(query, max_results=5):
    """Fetch YouTube videos from the YouTube Data API v3."""
    url = "https://www.googleapis.com/youtube/v3/search"
    params = {
        "part": "snippet",
        "q": query,
        "type": "video",
        "key": YOUTUBE_API_KEY,
        "maxResults": max_results
    }

    try:
        response = requests.get(url, params=params)
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        print(f"⚠️ YouTube API error: {e}")
        return []

    videos = []
    for item in data.get("items", []):
        videos.append({
            "title": item["snippet"]["title"],
            "videoId": item["id"]["videoId"],
            "thumbnail": item["snippet"]["thumbnails"]["high"]["url"]
        })

    return videos


@app.route("/video-library",methods=["GET","POST"])
def video_library():
    diagnosis = session.get("last_diagnosis", None)

    if diagnosis:
        videos = fetch_youtube_videos(diagnosis)
    else:
        videos = fetch_youtube_videos("crop farming tips")

    return render_template("video_library.html", videos=videos, diagnosis=diagnosis)

# app.py

from flask import Flask, request, jsonify
from youtube_utils import perform_youtube_search

@app.route('/youtube_search')
def youtube_search_route():
    query = request.args.get('query')
    if not query:
        return jsonify({"error": "Missing query parameter"}), 400

    results = perform_youtube_search(query)
    return jsonify(results)

@app.route("/resources")
def resource_center():
    if "user_email" not in session:
        return redirect(url_for("home"))

    # Predefined docs (could later move to Firestore)
    documents = [
        {"title": "Soil Health Guide", "url": "/static/docs/soil_health.pdf"},
        {"title": "Weed Management Handbook", "url": "/static/docs/weed_management.pdf"},
    ]

    # Predefined sustainability search
    videos = youtube_search("sustainable agriculture practices")

    return render_template("resources.html", documents=documents, videos=videos)



@app.route("/toggle-darkmode", methods=["POST"])
def toggle_darkmode():
    if "user_uid" not in session:
        return jsonify({'status': 'error', 'message': 'Please log in to toggle dark mode.'}), 401

    uid = session['user_uid']
    data = request.get_json()
    darkmode = data.get('darkmode', 'disabled')

    try:
        # Update Firestore
        db.collection('users').document(uid).set({
            'preferences': {'darkmode': darkmode},
            'lastUpdated': firestore.SERVER_TIMESTAMP
        }, merge=True)

        # Update session
        session['darkmode'] = darkmode

        return jsonify({'status': 'success', 'message': 'Dark mode toggled successfully!'}), 200

    except Exception as e:
        return jsonify({'status': 'error', 'message': f'Error toggling dark mode: {str(e)}'}), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)