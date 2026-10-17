"""
Model Downloader Utility
========================
Downloads pretrained YOLO face detection weights.
"""

import os
import sys
import urllib.request

MODELS = {
    "yolov8n-face": {
        "filename": "yolov8n-face.pt",
        "url": "https://huggingface.co/arnabdhar/YOLOv8-Face-Detection/resolve/main/model.pt",
        "desc": "YOLOv8n Dedicated Face Detection model (fast, accurate)"
    },
    "yolov8n": {
        "filename": "yolov8n.pt",
        "url": "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8n.pt",
        "desc": "Standard Ultralytics YOLOv8 Nano model (detects person/head)"
    }
}


def download_progress(count, block_size, total_size):
    if total_size > 0:
        percent = int(count * block_size * 100 / total_size)
        mb_downloaded = (count * block_size) / (1024 * 1024)
        mb_total = total_size / (1024 * 1024)
        sys.stdout.write(f"\rDownloading: {percent}% [{mb_downloaded:.1f}MB / {mb_total:.1f}MB]")
        sys.stdout.flush()


def download_file(url, target_path):
    print(f"Downloading from:\n  {url}\nTo:\n  {target_path}")
    opener = urllib.request.build_opener()
    opener.addheaders = [("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")]
    urllib.request.install_opener(opener)

    try:
        urllib.request.urlretrieve(url, target_path, reporthook=download_progress)
        print("\n[SUCCESS] Download completed successfully!\n")
        return True
    except Exception as e:
        print(f"\n[ERROR] Download failed: {e}")
        if os.path.exists(target_path):
            os.remove(target_path)
        return False


def main():
    print("=" * 60)
    print("YOLO Face Model Downloader")
    print("=" * 60)

    target_name = "yolov8n-face"
    if len(sys.argv) > 1:
        target_name = sys.argv[1].lower().replace(".pt", "")

    if target_name not in MODELS:
        print(f"Unknown model '{target_name}'. Available: {list(MODELS.keys())}")
        return

    info = MODELS[target_name]
    target_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), info["filename"])

    if os.path.exists(target_path) and os.path.getsize(target_path) > 1000000:
        print(f"[INFO] '{info['filename']}' already exists ({os.path.getsize(target_path)/(1024*1024):.2f} MB).")
        return

    print(f"Target: {info['desc']}")
    download_file(info["url"], target_path)


if __name__ == "__main__":
    main()
