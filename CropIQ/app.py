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

load_dotenv()

# Flask setup
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "supersecretkey")
app.config["UPLOAD_FOLDER"] = "uploads"
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

cred = credentials.Certificate("firebase-adminsdk.json")
firebase_admin.initialize_app(cred)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_API_URL = f"https://generativelanguage.googleapis.com/v1/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"

@app.route("/", methods=["GET"])
def home():
    return render_template("auth.html")

@app.route("/login", methods=["POST"])
def firebase_login():
    id_token = request.json.get("idToken")
    try:
        decoded_token = firebase_auth.verify_id_token(id_token)
        session['user_email'] = decoded_token['email']
        return jsonify({'status': 'success'}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 401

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

@app.route("/analyze", methods=["POST"])
def analyze():
    if "user_email" not in session:
        return redirect(url_for("home"))

    image = request.files.get("image")
    task = request.form.get("task", "General analysis")

    if not image:
        return redirect(url_for("index"))

    filename = image.filename
    image_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    image.save(image_path)

    with open(image_path, "rb") as img_file:
        image_data = base64.b64encode(img_file.read()).decode("utf-8")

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
                {"inline_data": {
                    "mime_type": "image/jpeg",
                    "data": image_data
                }}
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

    session["analysis_result"] = result
    session["uploaded_image"] = filename

    return redirect(url_for("result"))

@app.route("/result")
def result():
    if "user_email" not in session:
        return redirect(url_for("home"))

    result_html = session.get("analysis_result", "No analysis result found.")
    image_filename = session.get("uploaded_image")
    return render_template("result.html", result=result_html, image_filename=image_filename)

@app.route("/uploads/<filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
