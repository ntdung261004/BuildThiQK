# run.py

import threading
import time
import webbrowser
import logging

# <<< BẮT ĐẦU PHẦN THAY ĐỔI >>>
# 1. Import thêm 'socketio' từ file app.py của bạn
from app import app, socketio, get_ip_address
# <<< KẾT THÚC PHẦN THAY ĐỔI >>>

# --- CẤU HÌNH ---
HOST = '0.0.0.0'
PORT = 8080

# Lấy logger đã được cấu hình từ app để log thống nhất
logger = app.logger

# --- CÁC HÀM CHỨC NĂNG ---

def start_server():
    """Hàm này sẽ chạy server SocketIO bằng gevent."""
    logger.info("🚀 Bắt đầu khởi chạy server ở chế độ SocketIO (WebSocket)...")
    try:
        # <<< BẮT ĐẦU PHẦN THAY ĐỔI >>>
        # 2. Sử dụng socketio.run() để khởi chạy.
        #    - 'app' là ứng dụng Flask gốc.
        #    - use_reloader=False để tránh server khởi động lại hai lần.
        #    - log_output=True để hiển thị log của gevent.
        socketio.run(app, host=HOST, port=PORT, use_reloader=False, log_output=True)
        # <<< KẾT THÚC PHẦN THAY ĐỔI >>>
    except Exception as e:
        logger.error(f"❌ Lỗi nghiêm trọng khi khởi chạy server SocketIO: {e}", exc_info=True)


def open_browser():
    """Hàm này sẽ mở trình duyệt sau khi server đã sẵn sàng."""
    ip_address = get_ip_address()
    url = f"http://{ip_address}:{PORT}"
    
    logger.info(f"Đang mở trình duyệt tại: {url}")
    try:
        webbrowser.open_new(url)
    except Exception as e:
        logger.warning(f"Không thể tự động mở trình duyệt: {e}")

# --- KHỐI LỆNH CHÍNH ---

if __name__ == '__main__':
    # Chạy server trong một luồng riêng để không block các tác vụ khác
    server_thread = threading.Thread(target=start_server)
    server_thread.daemon = True
    server_thread.start()

    # Đợi một chút để server có thời gian khởi động hoàn toàn
    time.sleep(3)

    # Mở trình duyệt
    # open_browser() # Bạn có thể bỏ comment dòng này nếu muốn tự động mở

    logger.info("===================================================")
    logger.info(f"✅ Server đã sẵn sàng!")
    logger.info(f"   - Truy cập giao diện tại: http://{get_ip_address()}:{PORT}")
    logger.info(f"   - Nhấn Ctrl+C trong cửa sổ này để dừng server.")
    logger.info("===================================================")
    
    # Giữ luồng chính chạy để server không bị tắt và để bắt tín hiệu Ctrl+C
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("\n🛑 Nhận tín hiệu thoát... Đang tắt server.")