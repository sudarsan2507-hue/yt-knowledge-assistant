import os
import sys

import requests

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
FRONTEND_URL = os.environ.get("FRONTEND_URL", BASE_URL)
RUN_FULL_PIPELINE = os.environ.get("RUN_FULL_PIPELINE", "0") == "1"
VIDEO_URL = os.environ.get("TEST_VIDEO_URL", "https://www.youtube.com/watch?v=jNQXAC9IVRw")


def test_pipeline():
    print(f"Testing backend at {BASE_URL}...")
    try:
        health = requests.get(f"{BASE_URL}/health", timeout=5)
        health.raise_for_status()
        print(f"[OK] Backend health: {health.json()}")
    except Exception as e:
        print(f"[FAIL] Backend not reachable: {e}")
        sys.exit(1)

    try:
        root = requests.get(FRONTEND_URL, timeout=5)
        root.raise_for_status()
        print(f"[OK] Frontend served from {FRONTEND_URL} ({len(root.text)} bytes)")
    except Exception as e:
        print(f"[FAIL] Frontend not reachable: {e}")
        sys.exit(1)

    if not RUN_FULL_PIPELINE:
        print("\n[SKIP] Full video processing disabled by default.")
        print("Set RUN_FULL_PIPELINE=1 to test /process_video and /ask.")
        return

    print(f"\nSubmitting video for processing: {VIDEO_URL}")
    try:
        response = requests.post(
            f"{BASE_URL}/process_video",
            json={"url": VIDEO_URL},
            timeout=300,
        )
        response.raise_for_status()
        data = response.json()
        print("[OK] Processing completed")
        print(f"   Title: {data.get('title')}")
        print(f"   Summary: {data.get('summary')}")
        if "error" in data:
            print(f"[FAIL] API returned error: {data['error']}")
            sys.exit(1)
    except Exception as e:
        print(f"[FAIL] Exception during processing: {e}")
        sys.exit(1)

    print("\nTesting Q&A...")
    try:
        q_response = requests.post(f"{BASE_URL}/ask", json={"question": "What is reliable?"}, timeout=60)
        q_response.raise_for_status()
        ans_data = q_response.json()
        print(f"[OK] Q&A Success. Answer: {ans_data.get('answer')}")
    except Exception as e:
        print(f"[FAIL] Exception during Q&A: {e}")
        sys.exit(1)

if __name__ == "__main__":
    test_pipeline()
