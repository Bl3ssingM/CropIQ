import os
import base64
import requests
import markdown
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
def home():
    return render_template("auth.html")

from flask import request, session, jsonify
from firebase_admin import auth as firebase_auth

@app.route("/login", methods=["POST"])
def firebase_login():
    data = request.get_json()
    id_token = data.get("idToken")

    if not id_token:
        return jsonify({'error': 'Missing ID token'}), 400

    try:
        # Verify the ID token and extract user info
        decoded_token = firebase_auth.verify_id_token(id_token)
        uid = decoded_token.get('uid')
        email = decoded_token.get('email')

        # Store in Flask session
        session['user_uid'] = uid
        session['user_email'] = email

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
        'name': 'John Doe',
        'email': 'john@example.com',
        'role': 'Farmer',
        'subscription': 'Premium'
    }
    return render_template('account.html', user=user)


@app.route("/analyze", methods=["POST"])
def analyze():
    if "user_email" not in session:
        return redirect(url_for("home"))
    


    image = request.files.get("image")
    task = request.form.get("task", "General analysis")

    if not image:
        return redirect(url_for("index"))

    # Save image to the uploads folder
    filename = image.filename
    image_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    image.save(image_path)

    # Convert image to base64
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

    return redirect(url_for("result"))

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

@app.route("/dashboard")
def dashboard():
    if "user_email" not in session:
        return redirect(url_for("home"))

    user_email = session["user_email"]
    analyses = []

    try:
        docs = db.collection("analysis_results") \
                 .where("email", "==", user_email) \
                 .order_by("timestamp", direction=firestore.Query.DESCENDING) \
                 .stream()

        for doc in docs:
            data = doc.to_dict()
            analyses.append({
                "id": doc.id,
                "task": data.get("task", "Unknown Task"),
                "image_filename": data.get("image_filename"),
                "result": data.get("result"),
                "timestamp": data.get("timestamp")
            })

    except Exception as e:
        print("🔥 Firestore Error:", e)

    return render_template("dashboard.html", analyses=analyses)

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

        return render_template("analysis_detail.html", analysis=data)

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

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
