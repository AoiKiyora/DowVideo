"""DowVideo - tải video / âm thanh từ YouTube, TikTok, Facebook. Chạy: python app.py"""
import copy
import re
import shutil
import sys
import threading
import time
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from flask import Flask, jsonify, request, send_file
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.utils import sanitize_filename

ROOT = Path(__file__).resolve().parent
TMP = ROOT / "tmp"  # file tạm, tự dọn sau KEEP_SECONDS
KEEP_SECONDS = 60 * 60
PORT = 5000
TRIES = 8

PLATFORMS = {
    "youtube": ("youtube.com", "youtu.be"),
    "tiktok": ("tiktok.com",),
    "facebook": ("facebook.com", "fb.watch", "fb.com"),
}
AUDIO = {
    "mp3-320": ("mp3", "320"),
    "mp3-192": ("mp3", "192"),
    "m4a": ("m4a", None),
}

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost"]
pool = ThreadPoolExecutor(max_workers=3)
jobs = {}
info_cache = {}  # url -> (thời điểm đọc, thông tin)
lock = threading.Lock()


class UserError(Exception):
    """Lỗi có thông báo hiển thị được cho người dùng."""


class Cancelled(Exception):
    pass


@app.errorhandler(UserError)
def on_user_error(err):
    return jsonify(error=str(err)), 400


# ---------- yt-dlp ----------

class QuietLogger:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def base_opts():
    return {
        "quiet": True,
        "noprogress": True,
        "logger": QuietLogger(),
        "noplaylist": True,
        "extract_flat": "in_playlist",
        "socket_timeout": 20,
        "retries": 3,
        "js_runtimes": {"deno": {}, "node": {}},
    }


def extract(url, opts, download=False, job=None):
    """TikTok hay trả 403 ngẫu nhiên khi mở trang video, thử lại vài lần là được."""
    for attempt in range(TRIES):
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                if job:
                    ydl.add_post_processor(NoteTotal(job), when="before_dl")
                return ydl.extract_info(url, download=download)
        except yt_dlp.utils.DownloadError as err:
            flaky = "Unable to download webpage" in str(err) and "403" in str(err)
            if not flaky or attempt == TRIES - 1 or (job and job["cancel"]):
                raise
            time.sleep(1 + attempt * 0.5)


def download(job, opts):
    """Dùng lại thông tin đã đọc ở /api/info; nếu link file đã hết hạn thì đọc lại từ đầu."""
    saved = info_cache.get(job["url"])
    if saved and time.time() - saved[0] < 600:
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.add_post_processor(NoteTotal(job), when="before_dl")
                ydl.process_ie_result(ydl.sanitize_info(copy.deepcopy(saved[1]), True), download=True)
                return
        except yt_dlp.utils.DownloadError:
            info_cache.pop(job["url"], None)
            if job["cancel"]:
                raise
    extract(job["url"], opts, download=True, job=job)


def check_url(raw):
    """Chỉ nhận http(s) tới đúng các tên miền được hỗ trợ."""
    url = str(raw or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    try:
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        host, parts = "", None
    if parts and parts.scheme in ("http", "https"):
        for name, domains in PLATFORMS.items():
            if any(host == d or host.endswith("." + d) for d in domains):
                return url, name
    raise UserError("Link này không thuộc YouTube, TikTok hay Facebook. Kiểm tra lại link rồi dán lại.")


def explain(err):
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(err))
    low = text.lower()
    rules = [
        (("audio codec", "does not contain any stream"), "Video này không có tiếng nên không tách được âm thanh."),
        (("not a bot", "too many requests", "429", "403"),
         "Nền tảng đang tạm chặn vì có quá nhiều yêu cầu. Đợi vài phút rồi thử lại."),
        (("private",), "Video ở chế độ riêng tư nên không tải được."),
        (("confirm your age", "age-restricted"), "Video giới hạn độ tuổi, cần đăng nhập nên không tải được."),
        (("log in", "login", "sign in", "cookies", "registered users"),
         "Video yêu cầu đăng nhập. Chỉ tải được video công khai."),
        (("available in your country", "geo restrict", "your location"),
         "Video bị chặn ở khu vực của bạn."),
        (("unsupported url", "no video formats", "no video could be found"),
         "Không tìm thấy video trong link này. Hãy dùng link của chính video, không phải trang cá nhân hay bài ảnh."),
        (("cannot parse data", "unable to extract"),
         "Không đọc được video. Video có thể không công khai, hoặc yt-dlp cần cập nhật (chạy lại chay.bat)."),
        (("unavailable", "removed", "404", "not available"), "Video không còn tồn tại hoặc đã bị gỡ."),
        (("getaddrinfo", "timed out", "connection", "resolve"),
         "Không kết nối được tới nền tảng. Kiểm tra mạng rồi thử lại."),
        (("ffmpeg", "ffprobe"), "Không xử lý được file. Kiểm tra FFmpeg đã được cài trên máy chưa."),
    ]
    for keys, message in rules:
        if any(k in low for k in keys):
            return message
    app.logger.warning("yt-dlp: %s", text)
    return "Không tải được video này. Thử lại, hoặc chạy lại chay.bat để cập nhật yt-dlp."


def size_of(fmt):
    return fmt.get("filesize") or fmt.get("filesize_approx") or 0


def is_h264(fmt):
    return (fmt.get("vcodec") or "").startswith(("avc", "h264"))


def label_of(fmt):
    """Tên chất lượng quen thuộc (1080p) kể cả với video dọc và khung siêu rộng."""
    h, w = fmt["height"], fmt.get("width") or 0
    if not w:
        return h
    return max(min(w, h), round(max(w, h) * 9 / 16))


def video_options(info):
    formats = info.get("formats") or []
    audio = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    m4a = [f for f in audio if f.get("ext") == "m4a" and (f.get("audio_channels") or 2) <= 2] or audio
    audio_size = size_of(m4a[-1]) if m4a else 0
    # Bản có sẵn cả hình lẫn tiếng nhưng không ghi độ phân giải (Facebook).
    ready = {f["format_id"]: f for f in formats if f.get("format_id") in ("hd", "sd")}

    best = {}
    for index, f in enumerate(formats):  # yt-dlp xếp từ kém đến tốt
        if not f.get("height") or f.get("vcodec") == "none":
            continue
        if ready and not audio and f.get("acodec") == "none":
            continue  # chọn bản này sẽ ra video câm
        label = label_of(f)
        if label < 144:
            continue
        rank = (is_h264(f), f["height"], f.get("acodec") == "none", index)
        if label not in best or rank > best[label][0]:
            best[label] = (rank, f)

    options = []
    for label in sorted(best, reverse=True):
        f = best[label][1]
        size = size_of(f)
        if size and f.get("acodec") == "none":
            size += audio_size
        options.append({"id": str(f["height"]), "label": f"{label}p", "size": size or None, "compat": is_h264(f)})
    if not any(o["compat"] for o in options):
        options = [{"id": k, "label": k.upper(), "size": None, "compat": True}
                   for k in ("hd", "sd") if k in ready] + options
    return options or [{"id": "best", "label": "Tốt nhất", "size": None, "compat": True}]


def audio_options(duration):
    def est(kbps):
        return int(duration * kbps * 125) if duration else None
    return [
        {"id": "mp3-320", "label": "MP3 320 kbps", "size": est(320)},
        {"id": "mp3-192", "label": "MP3 192 kbps", "size": est(192)},
        {"id": "m4a", "label": "M4A gốc", "size": est(128)},
    ]


def clean_title(info):
    """Bỏ phần đếm lượt xem và tên tác giả mà Facebook ghép vào tiêu đề."""
    title = info.get("title") or "Video"
    title = re.sub(r"^[\d.,]+[KMB]? (views|reactions|lượt xem)\b[^|]*\| ", "", title)
    author = info.get("uploader")
    if author:
        title = title.removesuffix(f" | {author}")
    return title.strip() or "Video"


M4A = "ba[ext=m4a][audio_channels<=?2]"  # AAC stereo


def format_selector(kind, quality, platform):
    if kind == "audio":
        if platform == "tiktok":  # luồng "audio" của TikTok là nhạc nền gốc, không phải tiếng của video
            return "b[format_id!=download]/b/ba"
        return f"{M4A}/ba[ext=m4a]/ba/b" if quality == "m4a" else "ba[audio_channels<=?2]/ba/b"
    if quality == "best":
        return f"bv+{M4A}/bv+ba/b/bv*"
    if quality in ("hd", "sd"):
        return f"{quality}/b"
    h, avc = f"[height={quality}]", "[vcodec~='^(avc|h264)']"
    # Ưu tiên H.264 + AAC vì mở được trên mọi máy.
    return "/".join([
        f"bv{h}{avc}+{M4A}", f"b{h}{avc}",
        f"bv{h}+{M4A}", f"bv{h}+ba", f"b{h}", f"bv*{h}",
    ])


# ---------- Công việc tải ----------

def public(job):
    return {k: job[k] for k in (
        "id", "title", "platform", "kind", "label", "status", "percent", "speed", "eta", "size", "error")}


class NoteTotal(PostProcessor):
    """Ghi lại tổng dung lượng trước khi tải để phần trăm tính trên cả hình lẫn tiếng."""

    def __init__(self, job):
        super().__init__()
        self.job = job

    def run(self, info):
        parts = info.get("requested_formats") or [info]
        sizes = [size_of(p) for p in parts]
        self.job["total"] = sum(sizes) if all(sizes) else 0
        self.job["parts"] = len(parts)
        return [], info


def run_job(job):
    folder = TMP / job["id"]
    done = {}

    def check_cancel():
        if job["cancel"]:
            raise Cancelled

    def on_progress(d):
        check_cancel()
        name = d.get("filename")
        got = d.get("downloaded_bytes") or 0
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        done[name] = (got, total)
        if job["total"]:
            ratio = sum(g for g, _ in done.values()) / job["total"]
        else:
            ratio = sum(g / t for g, t in done.values() if t) / job["parts"]
        job.update(status="downloading", speed=d.get("speed"), eta=d.get("eta"),
                   percent=max(job["percent"], min(99, round(ratio * 100, 1))))

    def on_postprocess(d):
        check_cancel()
        if d["status"] == "started" and done:  # bỏ qua các bước chạy trước khi tải
            job.update(status="processing", speed=None, eta=None)

    try:
        check_cancel()
        job["status"] = "preparing"
        folder.mkdir(parents=True, exist_ok=True)
        opts = base_opts() | {
            "format": format_selector(job["kind"], job["quality"], job["platform"]),
            "outtmpl": str(folder / "media.%(ext)s"),
            "progress_hooks": [on_progress],
            "postprocessor_hooks": [on_postprocess],
        }
        if job["kind"] == "audio":
            codec, bitrate = AUDIO[job["quality"]]
            to_audio = {"key": "FFmpegExtractAudio", "preferredcodec": codec}
            if bitrate:
                to_audio["preferredquality"] = bitrate
            opts["postprocessors"] = [to_audio, {"key": "FFmpegMetadata"}]
        else:
            opts["merge_output_format"] = "mp4"
            opts["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]

        download(job, opts)
        check_cancel()

        files = [p for p in folder.iterdir() if p.is_file() and p.suffix not in (".part", ".ytdl")]
        if not files:
            raise UserError("Tải xong nhưng không thấy file. Thử lại một lần nữa.")
        result = max(files, key=lambda p: p.stat().st_size)
        job.update(status="done", percent=100, file=result, size=result.stat().st_size,
                   speed=None, eta=None, finished=time.time())
    except Exception as err:  # noqa: BLE001 - mọi lỗi đều phải báo về giao diện
        if job["cancel"]:
            job["status"] = "cancelled"
        else:
            job.update(status="error", error=str(err) if isinstance(err, UserError) else explain(err))
        job["finished"] = time.time()
        shutil.rmtree(folder, ignore_errors=True)


def janitor():
    while True:
        time.sleep(300)
        limit = time.time() - KEEP_SECONDS
        with lock:
            old = [k for k, j in jobs.items() if j["finished"] and j["finished"] < limit]
            for key in old:
                del jobs[key]
        for key in old:
            shutil.rmtree(TMP / key, ignore_errors=True)


def find_job(job_id):
    job = jobs.get(job_id)
    if not job:
        raise UserError("Lượt tải này đã hết hạn. Hãy tải lại từ link gốc.")
    return job


# ---------- API ----------

@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.post("/api/info")
def api_info():
    url, platform = check_url(request.get_json().get("url"))
    try:
        info = extract(url, base_opts())
    except Exception as err:  # noqa: BLE001
        raise UserError(explain(err)) from err
    if not info or info.get("_type") == "playlist":
        raise UserError("Đây là link danh sách hoặc kênh. Hãy mở một video rồi dán link của video đó.")
    if info.get("is_live"):
        raise UserError("Video đang phát trực tiếp. Hãy đợi buổi phát kết thúc rồi tải.")
    while len(info_cache) >= 20:
        info_cache.pop(next(iter(info_cache)), None)
    info_cache[url] = (time.time(), info)
    return jsonify(
        url=url, platform=platform,
        title=clean_title(info),
        author=info.get("uploader") or info.get("channel") or "",
        duration=info.get("duration"),
        thumbnail=info.get("thumbnail"),
        video=video_options(info),
        audio=audio_options(info.get("duration")),
    )


@app.get("/api/jobs")
def api_jobs():
    with lock:
        return jsonify([public(j) for j in reversed(jobs.values())])


@app.post("/api/jobs")
def api_create():
    data = request.get_json()
    url, platform = check_url(data.get("url"))
    kind, quality = data.get("kind"), str(data.get("quality"))
    valid = quality in AUDIO if kind == "audio" else (
        kind == "video" and re.fullmatch(r"best|hd|sd|[0-9]{2,5}", quality))
    if not valid:
        raise UserError("Định dạng không hợp lệ. Hãy chọn lại.")
    job = {
        "id": uuid.uuid4().hex, "url": url, "platform": platform, "kind": kind, "quality": quality,
        "title": str(data.get("title") or "Video")[:300], "label": str(data.get("label") or "")[:40],
        "status": "queued", "percent": 0, "speed": None, "eta": None, "size": None, "error": None,
        "file": None, "total": 0, "parts": 1, "cancel": False, "finished": None,
    }
    with lock:
        jobs[job["id"]] = job
    pool.submit(run_job, job)
    return jsonify(public(job)), 201


@app.delete("/api/jobs/<job_id>")
def api_delete(job_id):
    """Đang tải thì hủy; đã xong thì xóa khỏi danh sách cùng file tạm."""
    job = find_job(job_id)
    job["cancel"] = True
    if job["finished"]:
        with lock:
            jobs.pop(job_id, None)
        shutil.rmtree(TMP / job_id, ignore_errors=True)
    return "", 204


@app.get("/api/jobs/<job_id>/file")
def api_file(job_id):
    job = find_job(job_id)
    if job["status"] != "done" or not job["file"].exists():
        raise UserError("File chưa sẵn sàng hoặc đã bị dọn. Hãy tải lại.")
    name = sanitize_filename(job["title"])[:120].strip(" .") or "video"
    return send_file(job["file"], as_attachment=True, download_name=name + job["file"].suffix)


if __name__ == "__main__":
    shutil.rmtree(TMP, ignore_errors=True)
    TMP.mkdir(exist_ok=True)
    threading.Thread(target=janitor, daemon=True).start()
    if not shutil.which("ffmpeg"):
        print("Thiếu FFmpeg. Cài bằng lệnh: winget install Gyan.FFmpeg")
    if "--no-browser" not in sys.argv:
        threading.Timer(1, webbrowser.open, [f"http://127.0.0.1:{PORT}"]).start()
    print(f"DowVideo: http://127.0.0.1:{PORT}  (Ctrl+C để dừng)")
    app.run(host="127.0.0.1", port=PORT, threaded=True)
