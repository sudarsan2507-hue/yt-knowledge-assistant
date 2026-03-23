import sys
import os

# Ensure current directory is in python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from backend.app import app

if __name__ == "__main__":
    import uvicorn
    # Use the import string to allow uvicorn to reload changes
    # "backend.app:app" works because we added current dir to sys.path
    uvicorn.run(
        "backend.app:app", 
        host="0.0.0.0", 
        port=8000, 
        reload=True,
        # Prevent reload loop when writing audio/cookies
        reload_excludes=["audio", "cookies.txt", "transcripts", "*.mp3", "*.json", ".env"]
    )
