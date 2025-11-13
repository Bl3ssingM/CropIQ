import os
import base64
import requests
import markdown
import re
import io
import threading
from gtts import gTTS
from datetime import datetime, timezone, timedelta
from functools import lru_cache
from flask import (
    Flask, render_template, request,
    redirect, url_for, session, send_from_directory, jsonify, send_file
)
from dotenv import load_dotenv

# Global cache for video recommendations
video_cache = {}

def clear_old_cache_entries():
    """Clear cache entries older than 1 hour"""
    current_time = datetime.now()
    expired_keys = [k for k, v in video_cache.items() 
                   if current_time - v['timestamp'] > timedelta(hours=1)]
    for k in expired_keys:
        video_cache.pop(k)

@lru_cache(maxsize=100)
def get_relevant_keywords(analysis_text):
    """Get relevant keywords for an analysis"""
    if not analysis_text:
        return ""
        
    try:
        gemini_prompt = (
            "Based on this crop analysis result, suggest 2-3 relevant keywords "
            "for searching educational farming videos. Focus on the specific "
            "crop issues, treatments, or techniques mentioned. Return only the "
            "keywords separated by spaces, no other text:\n\n" + analysis_text
        )

        gemini_payload = {
            "contents": [{
                "parts": [{"text": gemini_prompt}]
            }]
        }

        response = requests.post(
            GEMINI_API_URL,
            headers={"Content-Type": "application/json"},
            json=gemini_payload,
            timeout=10
        )
        response.raise_for_status()
        gemini_reply = response.json()
        return (
            gemini_reply.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "").strip()
        )
    except Exception as e:
        print("Gemini API error:", e)
        return ""

def batch_check_relevance(videos, analysis_context):
    """Check relevance of multiple videos in a single API call"""
    if not videos or not analysis_context:
        return [True] * len(videos)
    
    try:
        # Prepare a batch of videos for analysis
        video_texts = []
        for i, video in enumerate(videos, 1):
            snippet = video.get("snippet", {})
            title = snippet.get("title", "").replace("\n", " ")
            desc = snippet.get("description", "").replace("\n", " ")[:200]  # Truncate long descriptions
            video_texts.append(f"Video {i}: {title} - {desc}")
        
        prompt = f"""
        Given this farming analysis context: {analysis_context[:500]}
        
        For each video below, respond with only 'yes' or 'no' based on its relevance to the farming context.
        Return answers as a comma-separated list. Example: 'yes,no,yes'
        
        {chr(10).join(video_texts)}
        """

        response = requests.post(
            GEMINI_API_URL,
            headers={"Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=10
        )
        response.raise_for_status()
        
        result = response.json()
        answers = (
            result.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "").strip()
        )
        
        # Parse comma-separated responses
        relevance = [ans.strip().lower() == "yes" for ans in answers.split(",")]
        
        # If we got fewer responses than videos, assume remaining are relevant
        while len(relevance) < len(videos):
            relevance.append(True)
            
        return relevance[:len(videos)]  # Truncate if we got too many responses
        
    except Exception as e:
        print("Batch relevance check error:", e)
        return [True] * len(videos)  # On error, consider all videos relevant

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

# Serve uploaded files from the uploads directory
@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    """Return uploaded file from the uploads directory."""
    try:
        return send_from_directory(app.config.get("UPLOAD_FOLDER", "uploads"), filename)
    except Exception as e:
        # Return a 404 if file not found or any other issue occurs
        return ("File not found", 404)


from flask_babel import Babel, get_locale
from flask import session, request, jsonify, redirect

babel = Babel(app)

@app.context_processor
def inject_get_locale():
    return dict(get_locale=get_locale)

LANGUAGES = {
    'en': 'English',
    'af': 'Afrikaans',
    'zu': 'Zulu'
}

babel = Babel(app)

def get_locale():
    """Detect user language preference (session first, then browser)."""
    lang = session.get('language')
    if lang in LANGUAGES:
        return lang
    return request.accept_languages.best_match(LANGUAGES.keys())

babel = Babel(app, locale_selector=get_locale)

# Inject language info into templates
@app.context_processor
def inject_get_locale():
    return dict(get_locale=get_locale, LANGUAGES=LANGUAGES)

# ================================
# 🗣 Language Switch Route
# ================================
@app.route('/set_language/<lang>')
def set_language(lang):
    """Update user’s session language preference."""
    if lang not in LANGUAGES:
        return jsonify({'error': 'Unsupported language'}), 400

    session['language'] = lang
    print(f"🌐 Language set to: {lang}")

    # Optional redirect (useful if triggered via a dropdown)
    next_url = request.args.get('next')
    if next_url:
        return redirect(next_url)

    return jsonify({
        'message': f'Language switched to {LANGUAGES[lang]}',
        'lang': lang
    })


cred = credentials.Certificate("firebase-adminsdk.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_API_URL = f"https://generativelanguage.googleapis.com/v1/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"

LANG_MAP = {"en": "English", "af": "Afrikaans", "zu": "Zulu"} 

YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")

# Video recommendation caching and helper functions
_video_cache = {}

def _clear_old_cache():
    """Remove cached video entries older than 1 hour"""
    current_time = datetime.now()
    expired = [k for k, v in _video_cache.items() 
              if current_time - v['timestamp'] > timedelta(hours=1)]
    for k in expired:
        _video_cache.pop(k)

def _get_video_keywords(analysis_text):
    """Extract relevant keywords from analysis text"""
    if not analysis_text:
        return ""
    
    try:
        prompt = (
            "Based on this crop analysis result, suggest 2-3 relevant keywords "
            "for searching educational farming videos. Focus on specific crop issues, "
            "treatments, or techniques mentioned. Return only keywords separated by "
            "spaces, no other text:\n\n" + analysis_text
        )
        
        response = requests.post(
            GEMINI_API_URL,
            headers={"Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=5
        )
        response.raise_for_status()
        
        result = response.json()
        return (
            result.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "").strip()
        )
    except Exception as e:
        print("Keyword extraction error:", e)
        return ""

def _filter_videos(videos, context):
    """Filter videos based on relevance to context"""
    if not videos or not context:
        return videos[:10]
    
    try:
        # Prepare video summaries for batch processing
        summaries = [
            f"Video {i+1}: {v['snippet']['title']}"
            for i, v in enumerate(videos)
        ]
        
        prompt = f"""
        Context: {context[:300]}...
        
        For each video, reply only with yes/no for relevance to the farming context.
        Format: comma-separated list (e.g., 'yes,no,yes')
        
        {chr(10).join(summaries)}
        """
        
        response = requests.post(
            GEMINI_API_URL,
            headers={"Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=5
        )
        response.raise_for_status()
        
        result = response.json()
        answers = (
            result.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "").strip()
        ).split(",")
        
        # Filter videos based on relevance
        relevant_videos = [
            video for video, ans in zip(videos, answers + ["yes"] * len(videos))
            if ans.strip().lower() == "yes"
        ]
        
        return relevant_videos[:6]
        
    except Exception as e:
        print("Video filtering error:", e)
        return videos[:6]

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

# ===================== TTS =====================
speech_cache = {}
speech_lock = threading.Lock()

@app.route('/tts', methods=['POST'])
def tts():
    try:
        data = request.get_json(silent=True) or {}
        text = (data.get('text') or "").strip()
        if not text:
            return jsonify({'error': 'No text provided'}), 400

        # Determine language from Babel
        lang = str(get_locale() or 'en')
        if lang not in LANGUAGES:
            lang = 'en'
        print(f"🗣 Generating TTS for language: {lang}")

        # Generate cache key
        key = hash((text, lang))

        # Thread-safe cache lookup
        with speech_lock:
            if key in speech_cache:
                print("🪄 Using cached speech")
                return send_file(io.BytesIO(speech_cache[key]), mimetype='audio/mpeg')

        # Generate new speech (outside lock for concurrency)
        try:
            tts = gTTS(text, lang=lang)
            mp3_fp = io.BytesIO()
            tts.write_to_fp(mp3_fp)
            mp3_fp.seek(0)
            audio_data = mp3_fp.getvalue()
        except Exception as e:
            print(f"❌ TTS generation failed: {e}")
            return jsonify({'error': 'TTS generation failed'}), 500

        # Cache the generated result
        with speech_lock:
            if len(speech_cache) > 100:  # limit cache size
                oldest_key = next(iter(speech_cache))
                speech_cache.pop(oldest_key)
            speech_cache[key] = audio_data

        # Return audio file
        return send_file(io.BytesIO(audio_data), mimetype='audio/mpeg')

    except Exception as e:
        print(f"🔥 Unexpected TTS error: {e}")
        return jsonify({'error': 'Internal server error'}), 500
    
    
PASSWORD_REGEX = re.compile(
    r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&])[A-Za-z\d@$!%*?&]{8,}$'
)

@app.route("/register", methods=["POST"])
def register():
    try:
        data = request.get_json()
        id_token = data.get("idToken")
        name = data.get("name", "").strip()
        surname = data.get("surname", "").strip()
        email = data.get("email", "").strip()

        # Verify ID token
        decoded = firebase_auth.verify_id_token(id_token)
        uid = decoded["uid"]
        email_verified = decoded.get("email_verified", False)

        if not email_verified:
          return jsonify({
        'status': 'error',
        'message': 'Your Google account email is not verified.'
       }), 401


        # Save user to Firestore
        user_data = {
            "uid": uid,
            "name": name,
            "surname": surname,
            "email": email,
            "verified": decoded.get("email_verified", False),
        }
        db.collection("users").document(uid).set(user_data)

        # Save session
        session['user_uid'] = uid
        session['user_email'] = email
        session['user_name'] = name

        # Return JSON with redirect URL
        return jsonify({
            "status": "success",
            "message": "Account created successfully.",
            "redirect": url_for("index")
        }), 201

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "message": str(e)}), 500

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
        uid = decoded_token['uid']
        email = decoded_token.get('email')
        email_verified = decoded_token.get("email_verified", False)

        if not email_verified:
          return jsonify({
           'status': 'error',
           'message': 'Your Google account email is not verified.'
    }), 401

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
    Fetches embeddable YouTube videos (data only).
    Returns a dict: {"items": [...], "details": {...}}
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
        "videoEmbeddable": "true",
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
            video_details[v["id"]] = v

    return {"items": items, "details": video_details}

# Define your categories and associated keywords
CATEGORY_KEYWORDS = {
    "weed management": ["weed", "grass", "herbicide", "invasive plant"],
    "pest and disease": ["pest", "disease", "insect", "fungus", "infection", "blight"],
    "soil monitoring": ["soil", "moisture", "nutrients", "fertility", "ph", "texture"]
}

def extract_analysis_categories(analysis_text):
    """
    Returns a list of categories that match the analysis text.
    """
    analysis_lower = analysis_text.lower()
    matched_categories = []

    for category, keywords in CATEGORY_KEYWORDS.items():
        for kw in keywords:
            if kw in analysis_lower:
                matched_categories.append(category)
                break

    return matched_categories

from hashlib import sha1
import google.generativeai as genai
import json

@app.route("/training/videos")
def video_library():
    if "user_email" not in session:
        return redirect(url_for("home"))

    import os, json, re, requests
    from datetime import datetime, timedelta, timezone
    from google.cloud import firestore
    import google.generativeai as genai

    user_email = session["user_email"]
    selected_category = request.args.get("category", "").strip().lower()
    query = request.args.get("q", "").strip()

    CACHE_FILE = "video_cache.json"
    CACHE_TTL = timedelta(hours=1)  # cache expiry time

    # --- Cache utilities ---
    def load_cache():
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, "r") as f:
                    data = json.load(f)
                    for k in data:
                        ts = data[k]['timestamp']
                        data[k]['timestamp'] = datetime.fromisoformat(ts).astimezone(timezone.utc)
                    return data
            except Exception as e:
                print("Error loading cache:", e)
        return {}

    def save_cache(cache):
        try:
            serializable = {
                k: {"videos": v["videos"], "timestamp": v["timestamp"].isoformat()}
                for k, v in cache.items()
            }
            with open(CACHE_FILE, "w") as f:
                json.dump(serializable, f)
        except Exception as e:
            print("Error saving cache:", e)

    def clear_old_cache_entries(cache):
        now = datetime.now(timezone.utc)
        expired = [k for k, v in cache.items() if now - v['timestamp'] > CACHE_TTL]
        for k in expired:
            cache.pop(k)
        return cache

    # --- Fetch recent analyses ---
    try:
        user_docs = (
            db.collection("analysis_results")
            .where("email", "==", user_email)
            .order_by("timestamp", direction=firestore.Query.DESCENDING)
            .limit(10)
            .stream()
        )
        analyses = [
            {"result": d.to_dict().get("result", ""), "timestamp": d.to_dict().get("timestamp")}
            for d in user_docs if d.to_dict().get("result")
        ]
    except Exception as e:
        print("Firestore error:", e)
        analyses = []

    if not analyses:
        return render_template(
            "videos.html",
            videos=[],
            notice=_("Please analyze your crops first to get personalized video recommendations! 🌱")
        )

    # --- Select analysis based on category ---
    if not selected_category:
        # When no category is selected
        return render_template(
            "videos.html",
            videos=[],
            notice=_("Please select a video category above to start watching related farming videos! 🎥")
        )
    elif selected_category == "all":
        selected_analysis = " ".join(a["result"] for a in analyses[:5])
        latest_analysis_ts = max(a["timestamp"] for a in analyses)
        category_context = "all"
    else:
        category_context = selected_category
        selected_item = next(
            (a for a in analyses if category_context in a["result"].lower()), None
        )
        if not selected_item:
            return render_template(
                "videos.html",
                videos=[],
                notice=_(f"No videos found for '{category_context}'. Try selecting a different category.")
            )
        selected_analysis = selected_item["result"]
        latest_analysis_ts = selected_item["timestamp"]

    # --- Ensure timestamp is timezone-aware ---
    if latest_analysis_ts.tzinfo is None:
        latest_analysis_ts = latest_analysis_ts.replace(tzinfo=timezone.utc)
    else:
        latest_analysis_ts = latest_analysis_ts.astimezone(timezone.utc)

    # --- Handle caching ---
    video_cache = clear_old_cache_entries(load_cache())
    cache_key = f"{user_email}_{selected_category}_{query}"

    if cache_key in video_cache and video_cache[cache_key]["timestamp"] >= latest_analysis_ts:
        print(f"✅ Returning cached videos for {cache_key}")
        videos = video_cache[cache_key]["videos"]
        notice = _(f"(From cache) Videos are based on your most recent {category_context}-related analysis.")
        return render_template("videos.html", videos=videos, notice=notice)

    # --- Check relevance and get keywords with Gemini ---
    try:
        model = genai.GenerativeModel("gemini-2.5-flash")
        prompt = f"""
        You are an agricultural expert.
        Analysis: {selected_analysis}
        Selected Category: "{category_context}"

        First, determine if this analysis is RELEVANT to the selected category.
        Then format your response as JSON:
        {{
          "is_relevant": true/false,
          "reason": "Brief explanation why it is/isn't relevant",
          "search_query_keywords": ["keyword 1", "keyword 2", "keyword 3"] // Only if relevant
        }}

        Examples:
        - If analysis is about weeds but category is "pest", return is_relevant: false
        - If analysis is about soil pH and category is "soil", return is_relevant: true
        - If analysis isn't about farming at all, return is_relevant: false
        """
        response = model.generate_content(
            prompt,
            generation_config=genai.GenerationConfig(response_mime_type="application/json")
        )
        text = response.text.strip()
        match = re.search(r'\{[\s\S]*\}', text)
        data = json.loads(match.group(0)) if match else {}

        chosen_summary = data.get("chosen_analysis_summary", "").strip()
        detected_category = data.get("detected_category", category_context)
        keywords = data.get("search_query_keywords", [])

        if isinstance(keywords, str):
            try:
                keywords = json.loads(keywords)
            except Exception:
                keywords = [keywords]

        # Clean keywords and keep short
        keywords = [re.sub(r'\*\*|\*', '', k).strip() for k in keywords if k.strip()]
        selected_keywords = keywords[:2] if len(keywords) > 1 else keywords

        if query:
            search_query = f"{query} {selected_keywords[0]}" if selected_keywords else query
        else:
            search_query = selected_keywords[0] if selected_keywords else category_context

    except Exception as e:
        print("⚠️ Gemini reasoning error:", e)
        chosen_summary = selected_analysis[:200]
        detected_category = category_context
        search_query = "crop pest control"

    # --- Fetch YouTube videos ---
    try:
        url = "https://www.googleapis.com/youtube/v3/search"
        params = {
            "part": "snippet",
            "q": search_query,
            "type": "video",
            "maxResults": 12,
            "key": os.getenv("YOUTUBE_API_KEY"),
            "relevanceLanguage": session.get("language", "en"),
            "order": "relevance",
            "videoEmbeddable": "true",
        }

        print("📺 YouTube query being sent:")
        print("Query string:", params["q"])
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        items = response.json().get("items", [])

        # --- Retry with fallback if empty ---
        if not items:
            fallback_query = f"{detected_category} farming tips"
            print(f"⚙️ No results, retrying with fallback query: {fallback_query}")
            params["q"] = fallback_query
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            items = response.json().get("items", [])

        if not items:
            if selected_category:
                return render_template(
                    "videos.html",
                    videos=[],
                    notice=_("No relevant videos found for the selected category.")
                )
            else:
                return render_template(
                    "videos.html",
                    videos=[],
                    notice=_("Please select a video category above to start watching related farming videos! 🎥")
                )

        videos = [
            {
                "videoId": v["id"]["videoId"],
                "title": v["snippet"]["title"],
                "description": v["snippet"].get("description", ""),
                "thumbnail": v["snippet"]["thumbnails"]["medium"],
            }
            for v in items
        ]

        # --- Cache results ---
        video_cache[cache_key] = {"videos": videos, "timestamp": datetime.now(timezone.utc)}
        save_cache(video_cache)

        notice = _(f"Videos are based on your most recent {detected_category}-related analysis.")
        return render_template("videos.html", videos=videos, notice=notice)

    except Exception as e:
        print("Video fetch error:", e)
        return render_template(
            "videos.html",
            videos=[],
            notice=_("Error fetching videos. Please try again later.")
        )

    
@app.route("/api/suggest-videos")
def suggest_videos():
    if "user_email" not in session:
        return jsonify({"error": "Please log in first."}), 401

    user_email = session["user_email"]
    category = (request.args.get("category") or "").strip().lower()

    # --- Fetch user analyses ---
    try:
        docs = (
            db.collection("analysis_results")
            .where("email", "==", user_email)
            .order_by("timestamp", direction=firestore.Query.DESCENDING)
            .limit(10)
            .stream()
        )
        analyses = [doc.to_dict() for doc in docs]
    except Exception as e:
        return jsonify({"error": f"Firestore error: {str(e)}"}), 500

    # --- No analyses case ---
    if not analyses:
        return jsonify({
            "videos": [],
            "notice": (
                "You haven't analyzed any crops yet. "
                "Upload one in Diagnostics to get video recommendations!"
            )
        })

    # --- Build Gemini prompt ---
    combined_text = " ".join([a.get("result", "") for a in analyses])
    prompt = (
        f"Summarize the key farming topic or issue from this {category or 'general'} analysis "
        f"as a few words suitable for a YouTube search query:\n\n{combined_text}"
    )

    try:
        gemini_payload = {"contents": [{"parts": [{"text": prompt}]}]}
        response = requests.post(
            GEMINI_API_URL,
            headers={"Content-Type": "application/json"},
            json=gemini_payload
        )
        gemini_reply = response.json()
        topic = (
            gemini_reply.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", f"{category or 'farming'} tips")
            .strip()
        )
    except Exception:
        topic = f"{category or 'farming'} tips"

    # --- Fetch videos from YouTube ---
    try:
        raw = search_youtube(q=topic, max_results=6)
        items = raw.get("items", [])
        videos = []

        for it in items:
            vid = it.get("id", {}).get("videoId")
            snippet = it.get("snippet", {})
            if vid:
                videos.append({
                    "videoId": vid,
                    "title": snippet.get("title", ""),
                    "description": snippet.get("description", ""),
                    "thumbnail": snippet.get("thumbnails", {}).get("medium", {"url": ""})
                })

        # --- No related videos found ---
        if not videos:
            if category:
                return jsonify({
                    "videos": [],
                    "notice": "No related videos found. Try analyzing another crop or category!"
                })
            else:
                return jsonify({
                    "videos": [],
                    "notice": "Please select a category above to view relevant farming videos! 🎥"
                })

        # --- Successful return ---
        return jsonify({
            "query": topic,
            "videos": videos
        })

    except Exception as e:
        return jsonify({"error": f"YouTube API error: {str(e)}"}), 500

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

STRONG_PASSWORD_REGEX = re.compile(
    r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&])[A-Za-z\d@$!%*?&]{8,}$'
)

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

        if not STRONG_PASSWORD_REGEX.match(new_password):
            flash(_("Password must be at least 8 characters, include uppercase, lowercase, number & special character."), "error")
            return redirect(url_for('change_password'))

        try:
            firebase_auth.update_user(uid, password=new_password)

            flash(_("Your password has been updated successfully."), "success")
            return redirect(url_for('account'))

        except Exception as e:
            flash(_("Error updating password: %(error)s", error=str(e)), "error")
            return redirect(url_for('change_password'))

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

def clean_markdown(text):
    text = text.strip()
    text = re.sub(r'\r\n|\r', '\n', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text

@app.route("/api/chat/send", methods=["POST"])
def api_chat_send():
    if "user_uid" not in session:
        return jsonify({"error": "unauthenticated"}), 401

    payload = request.get_json(silent=True) or {}
    chat_id = payload.get("chat_id")
    user_msg = payload.get("message", "").strip()
    context = payload.get("context")
    
    if not user_msg:
        return jsonify({"error": "empty message"}), 400

    uid = session["user_uid"]
    chat_ref, is_new = get_or_create_chat(uid, chat_id)

    save_message(chat_ref, user_msg, is_user=True)

    history_messages = load_messages(chat_ref)
    gemini_history = format_messages_for_gemini(history_messages)

    lang = session.get("language", "en")
    lang_name = LANG_MAP.get(lang, "English")

    system_prompt = (
        f"You are CropIQ, a helpful and friendly farming assistant. "
        f"Always respond in {lang_name}, regardless of the user input language. "
        "Keep responses concise, helpful, and use markdown (like **bold** or lists) and emojis 🌾."
    )

    if is_new and context:
        system_prompt += (
            "\n\n--- IMPORTANT CONTEXT ---\n"
            "The user is starting this chat from their dashboard. Their recent analyses are:\n"
            f"{context}\n"
            "Use this context to answer their first question if it's relevant.\n"
            "---------------------------"
        )

    gemini_payload = {
        "contents": gemini_history,
        "system_instruction": {"parts": [{"text": system_prompt}]}
    }

    try:
        resp = requests.post(GEMINI_API_URL, json=gemini_payload, timeout=12)
        resp.raise_for_status()
        raw_text = (
            resp.json()
            .get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "I’m not sure how to help with that.")
            .strip()
        )
        bot_html = markdown.markdown(raw_text)
    except Exception as e:
        print(f"❌ Gemini chat error: {e}")
        bot_html = "<p>Sorry, I couldn’t reach the AI right now.</p>"

    save_message(chat_ref, bot_html, is_user=False)

    if is_new:
        try:
            title_prompt = (
                f"Based on this user's first message: \"{user_msg}\", "
                "create a very short chat title (4 words max). "
                "Return *only* the title, nothing else."
            )
            title_resp = requests.post(
                GEMINI_API_URL,
                json={"contents": [{"parts": [{"text": title_prompt}]}]},
                timeout=5
            )
            new_title = title_resp.json().get("candidates", [{}])[0] \
                                .get("content", {}).get("parts", [{}])[0] \
                                .get("text", "New Chat").strip().replace("*", "")
            chat_ref.set({"title": new_title}, merge=True)
        except Exception:
            pass

    messages = load_messages(chat_ref)
    return jsonify({"chat_id": chat_ref.id, "title": chat_ref.get("title") or "CropIQ Assistant", "messages": messages})

    if "user_email" not in session:
        return jsonify({"answer": "⚠️ Please log in first."}), 401

    question = None
    if request.is_json:
        question = request.json.get("question", "").strip()
    else:
        question = request.form.get("question", "").strip()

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
        f"   'This result is for **{functionality}** only. Please upload a new image.'\n"
        "4. ❓ If unrelated to farming, respond playfully like:\n"
        "   'I’m your friendly farming assistant 🤖🌾 here to help with crop analysis!'\n\n"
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
            json=payload,
            timeout=10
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
@app.route("/api/chat/rename/<chat_id>", methods=["PUT"])
def api_chat_rename(chat_id):
    if "user_uid" not in session:
        return jsonify({"error": "unauthenticated"}), 401

    uid = session["user_uid"]
    payload = request.get_json(silent=True) or {}
    new_title = payload.get("title", "").strip()

    if not new_title:
        return jsonify({"error": "new title is empty"}), 400

    try:
        chat_ref = db.collection("users").document(uid).collection("chats").document(chat_id)
        chat_ref.set({"title": new_title}, merge=True)
        return jsonify({"status": "success", "new_title": new_title})
    except Exception as e:
        print(f"Error renaming chat: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/chat/<chat_id>", methods=["DELETE"])
def api_chat_delete(chat_id):
    if "user_uid" not in session:
        return jsonify({"error": "unauthenticated"}), 401

    uid = session["user_uid"]

    try:
        chat_ref = db.collection("users").document(uid).collection("chats").document(chat_id)
        messages_coll_ref = chat_ref.collection("messages")
        delete_firestore_collection(messages_coll_ref, batch_size=50)
        chat_ref.delete()
        return jsonify({"status": "success"})
    except Exception as e:
        print(f"Error deleting chat: {e}")
        return jsonify({"error": str(e)}), 500

@app.route("/api/chat", methods=["POST"])
def chat_about_result():
    if "user_email" not in session:
        return jsonify({"answer": "⚠️ Please log in first."}), 401

    if request.is_json:
        question = request.json.get("question", "").strip()
    else:
        question = request.form.get("question", "").strip()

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
        f"   'This result is for **{functionality}** only. Please upload a new image.'\n"
        "4. ❓ If unrelated to farming, respond playfully like:\n"
        "   'I’m your friendly farming assistant 🤖🌾 here to help with crop analysis!'\n\n"
        "When answering:\n- Use short headings/bullets\n- Add emojis 😊\n- Keep responses simple"
    )

    chat_history = session.get("chat_history", [])
    chat_history.append({"role": "user", "parts": [{"text": question}]})

    payload = {
        "contents": chat_history,
        "system_instruction": {"parts": [{"text": system_prompt}]} if len(chat_history) == 1 else {}
    }

    try:
        response = requests.post(
            GEMINI_API_URL,
            headers={"Content-Type": "application/json"},
            json=payload,
            timeout=10
        )
        response.raise_for_status()
        gemini_reply = response.json()

        raw_text = (
            gemini_reply.get("candidates", [{}])[0]
            .get("content", {}).get("parts", [{}])[0]
            .get("text", "").strip()
        )

        if not raw_text:
            return jsonify({"answer": "⚠️ Sorry, I couldn't generate a response."})

        chat_history.append({"role": "model", "parts": [{"text": raw_text}]})

        # Insert system prompt as initial message for chat structure
        if len(chat_history) == 2:
            chat_history.insert(0, {"role": "user", "parts": [{"text": system_prompt}]})
            chat_history.insert(1, {"role": "model", "parts": [{"text": "OK, I'm ready to help!"}]})

        session["chat_history"] = chat_history

        formatted_answer = markdown.markdown(clean_markdown(raw_text))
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

        if data["email"] != session["user_email"]:
            return "Unauthorized", 403

        result_html = markdown.markdown(data.get("result", ""))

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
        ts = data.get("timestamp")
        try:
            if hasattr(ts, "to_datetime"):
                ts = ts.to_datetime()
            elif not isinstance(ts, datetime):
                ts = None
        except Exception:
            ts = None

        analyses.append({
            "id": doc.id,
            "task": data.get("task", "Unknown Task"),
            "image_filename": data.get("image_filename"),
            "result": data.get("result"),
            "timestamp": ts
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
        db.collection('users').document(uid).set({
            'preferences': {'darkmode': darkmode},
            'lastUpdated': firestore.SERVER_TIMESTAMP
        }, merge=True)

        session['darkmode'] = darkmode

        return jsonify({'status': 'success', 'message': 'Dark mode toggled successfully!'}), 200

    except Exception as e:
        return jsonify({'status': 'error', 'message': f'Error toggling dark mode: {str(e)}'}), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)