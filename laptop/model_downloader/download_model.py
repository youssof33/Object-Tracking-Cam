import argparse
import os
import sys
import urllib.request


# Available models
MODELS = {
    "yolov8n-face": {
        "filename": "yolov8n-face.pt",
        "url": "https://huggingface.co/arnabdhar/YOLOv8-Face-Detection/resolve/main/model.pt",
        "desc": "YOLOv8n face detection model",
    },
    "yolov8n": {
        "filename": "yolov8n.pt",
        "url": "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8n.pt",
        "desc": "Standard YOLOv8n model",
    },
}

# Save models in the face tracker folder
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(os.path.dirname(SCRIPT_DIR), "face_tracker")


# Show download progress
def download_progress(count, block_size, total_size):
    if total_size > 0:
        percent = int(count * block_size * 100 / total_size)
        mb_downloaded = (count * block_size) / (1024 * 1024)
        mb_total = total_size / (1024 * 1024)
        sys.stdout.write(f"\rDownloading: {percent}% [{mb_downloaded:.1f}MB / {mb_total:.1f}MB]")
        sys.stdout.flush()


# Download a file from a URL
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


# Command line entry point
def main():
    parser = argparse.ArgumentParser(description="Download pretrained YOLO model weights")
    parser.add_argument(
        "model",
        nargs="?",
        default="yolov8n-face",
        help="Model to download: yolov8n-face (default) or yolov8n",
    )
    args = parser.parse_args()

    target_name = args.model.lower().replace(".pt", "")
    if target_name not in MODELS:
        print(f"Unknown model '{target_name}'. Available: {', '.join(MODELS)}")
        sys.exit(1)

    print("=" * 60)
    print("YOLO Face Model Downloader")
    print("=" * 60)

    info = MODELS[target_name]
    os.makedirs(MODEL_DIR, exist_ok=True)
    target_path = os.path.join(MODEL_DIR, info["filename"])

    # Skip download if the model already exists
    if os.path.exists(target_path) and os.path.getsize(target_path) > 1_000_000:
        size_mb = os.path.getsize(target_path) / (1024 * 1024)
        print(f"[INFO] '{info['filename']}' already exists ({size_mb:.2f} MB).")
        return

    print(f"Target: {info['desc']}")
    if not download_file(info["url"], target_path):
        sys.exit(1)


if __name__ == "__main__":
    main()
