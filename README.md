# DowVideo

Web tải video và âm thanh từ YouTube, TikTok, Facebook. Miễn phí, không quảng cáo, chạy ngay trên máy của bạn.

- **Video:** MP4, tới 4K nếu bản gốc có
- **Âm thanh:** MP3 320, MP3 192, M4A gốc
- Xem tiến độ, tốc độ, hủy giữa chừng, tải nhiều file cùng lúc
- Giao diện tiếng Việt, có chế độ sáng và tối

## Cài đặt trên Windows

**1. Cài các phần mềm cần thiết** (chỉ làm một lần). Mở PowerShell, chạy lần lượt:

```powershell
winget install Python.Python.3.13
winget install Gyan.FFmpeg
winget install OpenJS.NodeJS.LTS
```

**2. Tải DowVideo:** bấm nút **Code** màu xanh ở đầu trang này, chọn **Download ZIP**, rồi giải nén.

**3. Chạy:** nhấp đúp `chay.bat`. Lần đầu mất khoảng một phút để cài thư viện, sau đó trình duyệt tự mở http://127.0.0.1:5000.

Giữ cửa sổ đen mở trong lúc dùng. Đóng cửa sổ đó là tắt DowVideo.

## macOS và Linux

Cần Python 3.10+, FFmpeg và Node.js. Chưa được chạy thử trên hai hệ điều hành này.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

## Khi gặp lỗi

- **Bỗng không tải được:** các nền tảng thay đổi thường xuyên. Đóng rồi mở lại `chay.bat` để cập nhật yt-dlp.
- **Video riêng tư hoặc cần đăng nhập:** không hỗ trợ, chỉ tải được video công khai.
- **TikTok đọc link lâu:** TikTok hay từ chối ngẫu nhiên, DowVideo đang tự thử lại.
- **Báo thiếu Python hoặc FFmpeg dù đã cài:** khởi động lại máy rồi chạy lại.

File tạm nằm trong thư mục `tmp/`, tự xóa sau 1 giờ và mỗi khi khởi động lại.

## Lưu ý

Chỉ tải nội dung của bạn hoặc nội dung bạn được phép sử dụng, và tuân thủ điều khoản của từng nền tảng. DowVideo không liên kết với YouTube, TikTok hay Facebook.

Xây dựng trên [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org) và [Flask](https://flask.palletsprojects.com).
