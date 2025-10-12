import os
import base64
import requests
import markdown
from datetime import datetime, timezone
from flask import (
    Flask, render_template, request,
    redirect, url_for, session, send_from_directory, jsonify
)
from dotenv import load_dotenv

from flask import render_template, request, redirect, url_for, flash, session
from werkzeug.security import check_password_hash, generate_password_hash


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

from flask_babel import Babel, get_locale

babel = Babel(app)

@app.context_processor
def inject_get_locale():
    return dict(get_locale=get_locale)


from flask_babel import Babel
from flask import session
babel = Babel(app)

LANGUAGES = {
    'en': 'English',
    'af': 'Afrikaans',
    'zu': 'Zulu'
}

def get_locale():
    # Check session first
    lang = session.get('language')
    if lang in ['en', 'af', 'zu']:
        return lang
    # Fallback to browser language
    return request.accept_languages.best_match(['en', 'af', 'zu'])

babel = Babel(app, locale_selector=get_locale)


cred = credentials.Certificate("firebase-adminsdk.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_API_URL = f"https://generativelanguage.googleapis.com/v1/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"

LANG_MAP = {"en": "English", "af": "Afrikaans", "zu": "Zulu"} 

YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")

# --- Helper: map diagnosis text to video category ---
def map_text_to_category(text):
    text_lower = text.lower()

    if "blight" in text_lower:
        return "pest", "tomato blight"
    elif "rust" in text_lower:
        return "pest", "leaf rust"
    elif "mildew" in text_lower:
        return "pest", "powdery mildew"
    elif any(word in text_lower for word in ["insect", "pest", "disease", "infestation"]):
        return "pest", "crop pest control"
    elif "weed" in text_lower:
        return "weed", "weed management"
    elif any(word in text_lower for word in ["soil", "ph", "fertility", "nutrient", "compost", "texture"]):
        return "soil", "soil health"
    elif any(word in text_lower for word in ["sustainable", "organic", "regenerative", "eco-friendly"]):
        return "sustainable", "sustainable farming"
    return "", ""


@app.route("/", methods=["GET"])
def splash_screen():
    return render_template("loading.html")

@app.route("/auth", methods=["GET"])
def home():
    # Default to signup mode by passing a flag
    return render_template("auth.html", default_signup=True)

@app.route("/register", methods=["POST"])
def register():
    data = request.get_json()
    id_token = data.get("idToken")
    name = data.get("name")
    surname = data.get("surname")
    email = data.get("email")
    password = data.get("password")

    if not id_token or not name or not surname or not email or not password:
        return jsonify({'status': 'error', 'message': 'All fields are required.'}), 400

    try:
        # Verify the token to ensure it's from Firebase
        decoded_token = firebase_auth.verify_id_token(id_token)
        uid = decoded_token['uid']

        # Update user info in Firestore
        db.collection("users").document(uid).set({
            "name": f"{name} {surname}",
            "email": email,
            "role": "Farmer",  # Default role
            "created_at": firestore.SERVER_TIMESTAMP
        }, merge=True)

        # Update session
        session['user_uid'] = uid
        session['user_email'] = email
        session['user_name'] = f"{name} {surname}"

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

from flask_babel import _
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
import math
# ---------------------------
# YouTube helper + API route
# ---------------------------
def _build_category_query(category, q):
    # base keywords for each category (you can tweak)
    mapping = {
        "pest": "crop pest disease pest management",
        "weed": "weed management weed control invasive weeds crop weeding",
        "soil": "soil monitoring soil health soil testing soil management",
        "sustainable": "sustainable agriculture regenerative farming agroecology organic farming"
    }
    base = mapping.get(category, "")
    # if user typed extra search terms, append them
    if q:
        return f"{q} {base}".strip()
    return base

def search_youtube(q="", category=None, page_token=None, max_results=6):
    """
    Uses YouTube Data API v3 search.list and videos.list to return
    embeddable videos matching query + category.
    """
    if not YOUTUBE_API_KEY:
        raise RuntimeError("Missing YOUTUBE_API_KEY environment variable")

    search_url = "https://www.googleapis.com/youtube/v3/search"
    videos_url = "https://www.googleapis.com/youtube/v3/videos"

    query = _build_category_query(category, q)

    params = {
        "part": "snippet",
        "q": query,
        "type": "video",
        "videoEmbeddable": "true",   # only embeddable videos
        "maxResults": max_results,
        "key": YOUTUBE_API_KEY
    }
    if page_token:
        params["pageToken"] = page_token

    resp = requests.get(search_url, params=params, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    items = data.get("items", [])
    video_ids = [it["id"]["videoId"] for it in items if it.get("id", {}).get("videoId")]

    video_details = {}
    if video_ids:
        vd_params = {
            "part": "contentDetails,statistics,status",
            "id": ",".join(video_ids),
            "key": YOUTUBE_API_KEY
        }
        vd_resp = requests.get(videos_url, params=vd_params, timeout=10)
        vd_resp.raise_for_status()
        for v in vd_resp.json().get("items", []):
            video_details[v["id"]] = v  # keyed by videoId

    results = []
    for it in items:
        vid = it.get("id", {}).get("videoId")
        if not vid:
            continue
        snip = it.get("snippet", {})
        det = video_details.get(vid, {})
        status = det.get("status", {})
        # optional: double-check embeddable status (should be true)
        embeddable = status.get("embeddable", True)

        results.append({
            "videoId": vid,
            "title": snip.get("title"),
            "description": snip.get("description"),
            "thumbnail": snip.get("thumbnails", {}).get("high", snip.get("thumbnails", {}).get("default")),
            "channelTitle": snip.get("channelTitle"),
            "publishedAt": snip.get("publishedAt"),
            "duration": det.get("contentDetails", {}).get("duration"),   # ISO 8601
            "viewCount": det.get("statistics", {}).get("viewCount"),
            "embeddable": embeddable
        })

    return {
        "items": results,
        "nextPageToken": data.get("nextPageToken"),
        "prevPageToken": data.get("prevPageToken"),
        "totalResults": data.get("pageInfo", {}).get("totalResults")
    }

@app.route("/training/videos")
def video_library():
    if "user_email" not in session:
        return redirect(url_for("home"))

    query = request.args.get("q", "")
    category = request.args.get("category", "")

    # If no search query and no category, show default videos
    if not query and not category:
        # Default query for initial load
        query = "crop pest disease weed soil monitoring sustainable farming"
        category = None

    # Fetch videos via YouTube API
    url = "https://www.googleapis.com/youtube/v3/search"
    params = {
        "part": "snippet",
        "q": query or category,
        "type": "video",
        "maxResults": int(request.args.get("maxResults", 6)),
        "key": os.getenv("YOUTUBE_API_KEY")
    }
    r = requests.get(url, params=params)
    data = r.json()

    videos = []
    for item in data.get("items", []):
        videos.append({
            "videoId": item["id"]["videoId"],
            "title": item["snippet"]["title"],
            "description": item["snippet"].get("description", ""),
            "thumbnail": item["snippet"]["thumbnails"]["medium"]
        })

    return render_template("videos.html", videos=videos)

@app.route("/training/tutorials")
def tutorials():
    if "user_email" not in session:
        return redirect(url_for("home"))
    return render_template("tutorials.html")

@app.route("/training/videos")
def training_videos():
    if "user_email" not in session:
        return redirect(url_for("home"))

    query = request.args.get("q")
    category = request.args.get("category")

    # default suggestions
    if not query:
        query = "crop pest disease weed soil monitoring sustainable farming"

    # refine query based on filter
    if category == "pest":
        query += " pest disease management"
    elif category == "weed":
        query += " weed control"
    elif category == "soil":
        query += " soil monitoring"
    elif category == "sustainable":
        query += " sustainable agriculture"

    videos = search_youtube(query, max_results=6)
    return render_template("videos.html", videos=videos.get("items", []))

from flask_babel import _, get_locale
@app.route("/training/resources")
def training_resources():
    if "user_email" not in session:
        return redirect(url_for("home"))

    resources = [
        {
            "name": _("Crop Disease Manual"),
            "description": _("Guide to identifying and managing common crop diseases."),
            "filename": "crop_disease_manual.pdf"
        },
        {
            "name": _("Weed Control Chart"),
            "description": _("Chart showing eco-friendly weed control strategies."),
            "filename": "weed_control_chart.pdf"
        },
        {
            "name": _("Soil Health Research"),
            "description": _("Research paper on soil monitoring and fertility improvement."),
            "filename": "soil_health_research.pdf"
        },
        {
            "name": _("Sustainable Farming Guide"),
            "description": _("Practices for long-term sustainable and eco-friendly farming."),
            "filename": "sustainable_farming_guide.pdf"
        }
    ]

    return render_template("resources.html", resources=resources)

@app.route("/account")
def account():
    if "user_uid" not in session:
        return redirect(url_for("home"))

    user_uid = session['user_uid']
    try:
        user_ref = db.collection('users').document(user_uid)
        user_doc = user_ref.get()
        user_data = user_doc.to_dict() if user_doc.exists else {"name": "", "role": "Farmer", "email": session.get("user_email")}

        # Get user statistics
        analyses_ref = db.collection("analysis_results").where("email", "==", session["user_email"])
        analyses = analyses_ref.stream()
        total_analyses = 0
        unique_crops = set()

        for doc in analyses:
            total_analyses += 1
            data = doc.to_dict()
            # Extract crop types from task descriptions (simplified logic)
            task = data.get("task", "").lower()
            if "pest" in task:
                unique_crops.add("Pest Analysis")
            elif "weed" in task:
                unique_crops.add("Weed Analysis")
            elif "soil" in task:
                unique_crops.add("Soil Analysis")

        user_data["total_analyses"] = str(total_analyses)
        user_data["unique_crops"] = str(len(unique_crops))

        # Add join date (simplified - using current date for now)
        from datetime import datetime
        user_data["join_date"] = datetime.now().strftime("%B %Y")

    except Exception as e:
        print("❌ Firestore error:", e)
        user_data = {"name": "", "role": "Farmer", "email": session.get("user_email"), "total_analyses": "0", "unique_crops": "0", "join_date": "Recently"}

    return render_template("account.html", user_data=user_data)

@app.route("/usage-history")
def usage_history():
    if "user_email" not in session:
        return redirect(url_for("home"))

    try:
        docs = (
            db.collection("analysis_results")
            .where("email", "==", session["user_email"])
            .order_by("timestamp", direction=firestore.Query.ASCENDING)
            .stream()
        )

        analyses = []
        for doc in docs:   # ✅ correct indentation
            d = doc.to_dict()
            d["id"] = doc.id  # 🔑 include Firestore doc ID
            analyses.append(d)

    except Exception as e:
        print("❌ Firestore error:", e)
        analyses = []

    return render_template("usage_history.html", analyses=analyses)


@app.route("/delete-analysis/<analysis_id>", methods=["POST"])
def delete_analysis(analysis_id):
    if "user_email" not in session:
        return redirect(url_for("home"))

    try:
        # delete the doc
        db.collection("analysis_results").document(analysis_id).delete()
        print(f"✅ Deleted analysis {analysis_id}")
    except Exception as e:
        print("❌ Firestore delete error:", e)

    return redirect(url_for("history"))


from flask_babel import _

@app.route('/change-password', methods=['GET', 'POST'])
def change_password():
    if 'user_uid' not in session:
        flash(_("Please log in to change your password."), "error")
        return redirect(url_for('home'))

    uid = session['user_uid']

    if request.method == 'POST':
        current_password = request.form.get('current_password', '')
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')

        # Validation
        if new_password != confirm_password:
            flash(_("New passwords do not match."), "error")
            return redirect(url_for('change_password'))

        if len(new_password) < 6:
            flash(_("New password must be at least 6 characters."), "error")
            return redirect(url_for('change_password'))

        try:
            # 🚨 Firebase Admin SDK cannot re-authenticate a user.
            # You should verify current_password client-side (via Firebase client SDK).
            # On the server, we can only force a reset/update.
            firebase_auth.update_user(uid, password=new_password)

            flash(_("Your password has been updated successfully."), "success")
            return redirect(url_for('account'))

        except Exception as e:
            flash(_("Error updating password: %(error)s", error=str(e)), "error")
            return redirect(url_for('change_password'))

    # GET request → render form
    return render_template('change-password.html')


from flask_babel import _

@app.route("/diagnostics")
def diagnostics():
    if "user_email" not in session:
        return redirect(url_for("home"))

    try:
        docs = db.collection("analysis_results") \
                 .where("email", "==", session["user_email"]) \
                 .order_by("timestamp", direction=firestore.Query.DESCENDING) \
                 .stream()
        analyses = []
        for doc in docs:
            data = doc.to_dict()
            data["id"] = doc.id
            analyses.append(data)
    except Exception as e:
        print("❌ Firestore error:", e)
        analyses = []

    soil_analyses = [a for a in analyses if "Soil" in a.get("task", "")]
    plant_analyses = [a for a in analyses if "Pest" in a.get("task", "")]
    weed_analyses = [a for a in analyses if "Weed" in a.get("task", "")]

    return render_template(
        "diagnostics.html",
        soil_analyses=soil_analyses,
        plant_analyses=plant_analyses,
        weed_analyses=weed_analyses
    )

from flask_babel import gettext as _

@app.route('/update-profile', methods=['GET', 'POST'])
def update_profile():
    if "user_uid" not in session:
        flash(_('Please log in to update your profile.'), 'error')
        return redirect(url_for('home'))

    uid = session['user_uid']

    # Load user data (same as before)
    try:
        user_doc = db.collection('users').document(uid).get()
        if user_doc.exists:
            user_data = user_doc.to_dict()
            current_name = user_data.get('name', session.get('user_name', _('Unknown User')))
            current_email = user_data.get('email', session.get('user_email', 'unknown@example.com'))
            current_role = user_data.get('role', session.get('user_role', _('Farmer')))
        else:
            current_name = session.get('user_name', _('Unknown User'))
            current_email = session.get('user_email', 'unknown@example.com')
            current_role = session.get('user_role', _('Farmer'))
    except Exception as e:
        print(f"Error loading user data: {e}")
        current_name = session.get('user_name', _('Unknown User'))
        current_email = session.get('user_email', 'unknown@example.com')
        current_role = session.get('user_role', _('Farmer'))

    user = {'name': current_name, 'email': current_email, 'role': current_role}

    if request.method == 'POST':
        name = request.form.get('name').strip()
        email = request.form.get('email').strip().lower()
        role = request.form.get('role')

        if not name or not email or not role:
            flash(_('All fields are required.'), 'error')
            return render_template('update_profile.html', user=user)

        valid_roles = ['Farmer', 'Agronomist', 'Researcher']
        if role not in valid_roles:
            flash(_('Invalid role selected.'), 'error')
            return render_template('update_profile.html', user=user)

        try:
            db.collection('users').document(uid).set({
                'name': name,
                'email': email,
                'role': role,
                'lastUpdated': firestore.SERVER_TIMESTAMP
            }, merge=True)

            firebase_auth.update_user(uid, display_name=name)

            session['user_name'] = name
            session['user_email'] = email
            session['user_role'] = role

            flash(_('Profile updated successfully!'), 'success')
            return redirect(url_for('account'))

        except Exception as e:
            flash(_('Error updating profile: %(error)s', error=str(e)), 'error')
            return render_template('update_profile.html', user=user)

    return render_template('update_profile.html', user=user)


from flask_babel import _

@app.route('/settings', methods=['GET', 'POST'])
def settings():
    if "user_uid" not in session:
        flash(_('Please log in to access settings.'), 'error')
        return redirect(url_for('home'))

    uid = session['user_uid']

    # Load user preferences from Firestore
    try:
        user_doc = db.collection('users').document(uid).get()
        if user_doc.exists:
            user_data = user_doc.to_dict()
            prefs = user_data.get('preferences', {})
        else:
            prefs = {}
    except Exception as e:
        print(f"Error loading preferences: {e}")
        prefs = {}

    # Set defaults from Firestore or session
    preferences = {
        'darkmode': prefs.get('darkmode', session.get('darkmode', 'disabled')),
        'language': prefs.get('language', session.get('language', 'en')),
        'crop_types': prefs.get('crop_types', session.get('crop_types', ['wheat', 'corn', 'soy'])),
        'notifications': prefs.get('notifications', session.get('notifications', {'email': True, 'sms': False}))
    }

    user = {
        'name': session.get('user_name', 'Unknown User'),
        'email': session.get('user_email', 'unknown@example.com'),
        'preferences': preferences
    }

    if request.method == 'POST':
        # Update session from form
        language = request.form.get('language', 'en')
        darkmode = 'enabled' if request.form.get('darkmode') == 'enabled' else 'disabled'
        crop_types = request.form.getlist('crop_types') or ['wheat', 'corn', 'soy']
        notifications = {
            'email': 'notify_email' in request.form,
            'sms': 'notify_sms' in request.form
        }

        session['language'] = language
        session['darkmode'] = darkmode
        session['crop_types'] = crop_types
        session['notifications'] = notifications

        # Save to Firestore
        try:
            db.collection('users').document(uid).set({
                'preferences': {
                    'language': language,
                    'darkmode': darkmode,
                    'crop_types': crop_types,
                    'notifications': notifications
                },
                'lastUpdated': firestore.SERVER_TIMESTAMP
            }, merge=True)
            flash(_('Preferences saved successfully!'), 'success')
            return redirect(url_for('settings'))
        except Exception as e:
            flash(_('Error saving preferences: ') + str(e), 'error')

    # Always render template for GET or if POST fails
    return render_template('settings.html', user=user, languages=LANGUAGES, _=_)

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

    # Save image
    filename = image.filename
    image_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    image.save(image_path)

    with open(image_path, "rb") as img_file:
        image_data = base64.b64encode(img_file.read()).decode("utf-8")

    # Get user language
    user_lang = session.get("language", "en")
    LANG_MAP = {"en": "English", "af": "Afrikaans", "zu": "Zulu"}
    lang_name = LANG_MAP.get(user_lang, "English")

    # Task-specific prompt
    if "Pest" in task:
        prompt = (
            f"Respond in {lang_name}. "
            "Analyze this crop image for pests or diseases and suggest treatments. "
            "Make it simple and don't give any advice if it's not a plant with pests or diseases."
        )
    elif "Weed" in task:
        prompt = (
            f"Respond in {lang_name}. "
            "Identify any weed species in this crop image and recommend eco-friendly control methods. "
            "Make it simple and don't give any advice if it's not any type of weed."
        )
    elif "Soil" in task:
        prompt = (
            f"Respond in {lang_name}. "
            "Assess the soil in this image and provide tips to improve its health. "
            "Make it simple and don't give any advice if it's not soil."
        )
    else:
        prompt = f"Respond in {lang_name}. Analyze this image and give farming-related insights."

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
        raw_text = (
            gemini_reply.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "No response received.")
        )
        result = markdown.markdown(raw_text)
    except Exception as e:
        result = f"<strong>Error during analysis:</strong> {str(e)}"
        raw_text = result

    # Save to Firestore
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

    session["analysis_result"] = result
    session["uploaded_image"] = filename
    session.pop("chat_history", None)
    return redirect(url_for("result"))


from flask_babel import _

@app.route("/result")
def result():
    if "user_email" not in session:
        flash(_("Please log in to view results."), "error")
        return redirect(url_for("home"))

    result_html = session.get("analysis_result")
    image_filename = session.get("uploaded_image")

    if not result_html or not image_filename:
        return render_template(
            "result.html",
            result=_("<p>No analysis result found.</p>"),
            image_filename=None
        )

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

    user_lang = session.get("language", "en")
    LANG_MAP = {"en": "English", "af": "Afrikaans", "zu": "Zulu"}
    lang_name = LANG_MAP.get(user_lang, "English")

    system_prompt = (
        f"You are a helpful and friendly farming assistant. "
        f"Always respond in {lang_name}, regardless of the user input language.\n\n"
        f"🔍 Current analysis type: {functionality}\n"
        f"📊 Crop analysis result:\n{context}\n\n"
        "Please respond based on the type of user question:\n"
        "1. 💬 If the user is being friendly or says hello, respond casually with a greeting.\n"
        "2. 🌿 If the question is about the **current analysis type**, answer clearly and helpfully.\n"
        "3. 🚫 If the question is about a **different analysis type**, respond kindly with:\n"
        f"   “This result is for **{functionality}** only. Please upload a new image.”\n"
        "4. ❓ If unrelated to farming, respond playfully like:\n"
        "   “I’m your friendly farming assistant 🤖🌾 here to help with crop analysis!”\n\n"
        "When answering:\n"
        "- Use short headings/bullets\n"
        "- Add emojis 😊\n"
        "- Keep responses simple"
    )

    chat_history = session.get("chat_history", [])
    if not chat_history:
        chat_history.append({"role": "user", "parts": [{"text": system_prompt}]})

    chat_history.append({"role": "user", "parts": [{"text": question}]})
    payload = {"contents": chat_history}

    try:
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
            return jsonify({"answer": "⚠️ Sorry, I couldn't generate a response."})

        chat_history.append({"role": "model", "parts": [{"text": raw_text}]})
        session["chat_history"] = chat_history

        cleaned = clean_markdown(raw_text)
        formatted_answer = markdown.markdown(cleaned)

        return jsonify({"answer": formatted_answer})

    except Exception as e:
        print("❌ Chatbot error:", e)
        return jsonify({"answer": "⚠️ Something went wrong. Try again later."}), 500


def generate_farming_tip(user_email):
    last_result_doc = db.collection("analysis_results") \
        .where("email", "==", user_email) \
        .order_by("timestamp", direction=firestore.Query.DESCENDING) \
        .limit(1) \
        .stream()

    last_result_text = "Give me a helpful farming tip."
    for doc in last_result_doc:
        data = doc.to_dict()
        user_lang = session.get("language", "en")
        LANG_MAP = {"en": "English", "af": "Afrikaans", "zu": "Zulu"}
        lang_name = LANG_MAP.get(user_lang, "English")

        last_result_text = (
            f"Respond in {lang_name}. "
            f"Based on this analysis result: {data.get('result', '')}, "
            "give me a simple, practical farming tip. "
            "Only proceed if content is farming-related. "
            "Format as: **Heading:** Tip text."
        )

    gemini_payload = {"contents": [{"parts": [{"text": last_result_text}]}]}

    try:
        response = requests.post(
            GEMINI_API_URL,
            headers={"Content-Type": "application/json"},
            json=gemini_payload
        )
        gemini_reply = response.json()
        return (
            gemini_reply.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "Stay consistent with watering and rotate crops.")
        )
    except Exception as e:
        print("⚠️ Gemini API Error:", e)
        return "Unable to fetch tip at the moment."
@app.route("/api/tip")
def get_tip():
    if "user_email" not in session:
        return jsonify({"tip": "Not logged in."}), 401

    user_email = session["user_email"]
    now = datetime.now(timezone.utc)

    try:
        # Check if user has uploaded at least one analysis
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

        # Only proceed if analysis exists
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


def generate_farming_tip(user_email):
    last_result_doc = db.collection("analysis_results")\
        .where("email", "==", user_email)\
        .order_by("timestamp", direction=firestore.Query.DESCENDING)\
        .limit(1)\
        .stream()

    data = {}
    for doc in last_result_doc:
        data = doc.to_dict()

    user_lang = session.get("language", "en")
    lang_name = LANG_MAP.get(user_lang, "English")

    last_result_text = (
        f"Respond in {lang_name}. "
        f"Based on this analysis result: {data.get('result', '')}, "
        "give me a simple, practical farming tip. "
        "Only proceed if the content is related to farming. "
        "If unrelated, ignore it. "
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

        return gemini_reply.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get(
            "text", "Stay consistent with watering and rotate crops."
        )
    except Exception as e:
        print("⚠️ Gemini API Error:", e)
        return "Unable to fetch tip at the moment."
@app.route("/dashboard")
def dashboard():
    if "user_email" not in session:
        return redirect(url_for("home"))

    user_email = session["user_email"]
    analyses = []
    tip = _("🌱 No tip available yet.")
    now = datetime.now(timezone.utc)

    try:
        docs = db.collection("analysis_results") \
                 .where("email", "==", user_email) \
                 .order_by("timestamp", direction=firestore.Query.DESCENDING) \
                 .stream()

        for doc in docs:
            data = doc.to_dict()
            analyses.append({
                "id": doc.id,
                "task": data.get("task", _("Unknown Task")),
                "image_filename": data.get("image_filename"),
                "result": data.get("result"),
                "timestamp": data.get("timestamp")
            })

        if analyses:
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
                    tip = tip_data.get("tip", tip)
            else:
                tip = generate_farming_tip(user_email)
                tip_doc_ref.set({"tip": tip, "timestamp": now})
    except Exception as e:
        print("Firestore/Gemini Error:", e)

    tip_html = markdown.markdown(tip)
    return render_template("dashboard.html", analyses=analyses, tip_text=tip_html)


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

    
from flask_babel import _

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