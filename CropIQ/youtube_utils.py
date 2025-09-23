# youtube_utils.py

from googleapiclient.discovery import build
import os

# You can store your API key in an environment variable for security
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")

def perform_youtube_search(query, max_results=5):
    youtube = build("youtube", "v3", developerKey=YOUTUBE_API_KEY)

    search_response = youtube.search().list(
        q=query,
        part="snippet",
        type="video",
        maxResults=max_results
    ).execute()

    results = []
    for item in search_response.get("items", []):
        video_data = {
            "title": item["snippet"]["title"],
            "description": item["snippet"]["description"],
            "url": f"https://www.youtube.com/watch?v={item['id']['videoId']}"
        }
        results.append(video_data)

    return {
        "query": query,
        "results": results
    }