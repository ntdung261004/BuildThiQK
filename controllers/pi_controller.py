# controllers/pi_controller.py

from flask import Blueprint, request, jsonify, Response
from flask_socketio import emit
import os
import queue
import time
import base64
from threading import Lock

# <<< BẮT ĐẦU PHẦN THAY ĐỔI LỚN >>>
# 1. Import 'socketio' và 'app' từ file app chính của bạn.
from app import socketio, app
# <<< KẾT THÚC PHẦN THAY ĐỔI LỚN >>>

from models import db, Shot, TrainingSession, SessionStatus

# Tạo Blueprint và sử dụng logger chung của ứng dụng
pi_bp = Blueprint('pi_bp', __name__)
logger = app.logger

# --- Các biến trạng thái toàn cục (được quản lý an toàn bằng Lock) ---
STATE_LOCK = Lock()
ACTIVE_SHOOTER_STATE = {'session_id': None, 'soldier_id': None}
COMMAND_QUEUE = queue.Queue(maxsize=10)

# Các biến mới để quản lý kết nối WebSocket của Pi
pi_connected = False
last_heartbeat = 0
pi_connection_sid = None # Biến để lưu session ID của Pi, giúp phân biệt Pi với các trình duyệt

latest_processed_data = {
    'time': '--:--:--', 'target': 'Chưa có kết quả', 'score': '--.-',
    'image_data': None, 'shot_id': None
}

# =======================================================================
# === LOGIC MỚI: SỬ DỤNG SOCKET.IO ĐỂ XỬ LÝ KẾT NỐI VÀ STREAM VIDEO ===
# =======================================================================

@socketio.on('connect')
def handle_connect():
    """
    Sự kiện này được kích hoạt khi bất kỳ client nào (Pi hoặc trình duyệt) kết nối.
    request.sid là một ID duy nhất cho mỗi kết nối.
    """
    logger.info(f"SOCKET.IO: Client đã kết nối với SID: {request.sid}")

@socketio.on('disconnect')
def handle_disconnect():
    """
    Sự kiện này được kích hoạt khi một client ngắt kết nối.
    """
    global pi_connected, last_heartbeat, pi_connection_sid
    with STATE_LOCK:
        # Quan trọng: Kiểm tra xem client vừa ngắt kết nối có phải là Pi không.
        if request.sid == pi_connection_sid:
            pi_connected = False
            last_heartbeat = 0
            pi_connection_sid = None # Reset SID khi Pi ngắt kết nối
            logger.warning(f"SOCKET.IO: Raspberry Pi (SID: {request.sid}) đã ngắt kết nối.")
        else:
            logger.info(f"SOCKET.IO: Một trình duyệt (SID: {request.sid}) đã ngắt kết nối.")

@socketio.on('pi_heartbeat')
def handle_pi_heartbeat(data):
    """
    Sự kiện này được Pi gửi định kỳ để báo rằng nó vẫn "sống".
    Đây là nơi chúng ta xác định đâu là kết nối của Pi.
    """
    global pi_connected, last_heartbeat, pi_connection_sid
    with STATE_LOCK:
        # Nếu đây là heartbeat đầu tiên, hoặc SID thay đổi, ghi nhận kết nối của Pi
        if not pi_connected or pi_connection_sid != request.sid:
            logger.info(f"✅ SOCKET.IO: Raspberry Pi đã kết nối thành công với SID: {request.sid}")
            pi_connection_sid = request.sid
        
        pi_connected = True
        last_heartbeat = time.time()

@socketio.on('pi_stream')
def handle_pi_stream(data):
    """
    Đây là sự kiện chính: Nhận khung hình từ Pi và phát lại cho tất cả trình duyệt.
    """
    # emit() sẽ gửi sự kiện 'server_stream' đến các client.
    # - broadcast=True: Gửi cho tất cả mọi người.
    # - include_self=False: Không gửi lại cho chính người gửi (là Pi).
    emit('server_stream', data, broadcast=True, include_self=False)

# =====================================================================
# === CÁC API ENDPOINT KHÁC (Được giữ lại hoặc tinh chỉnh) ===
# =====================================================================

@pi_bp.route('/connection-status')
def connection_status():
    """
    Kiểm tra xem Pi có còn kết nối không, dựa vào heartbeat gần nhất.
    Frontend vẫn gọi API này để cập nhật banner trạng thái.
    """
    with STATE_LOCK:
        # Coi là mất kết nối nếu không nhận được heartbeat trong 5 giây
        is_connected = (time.time() - last_heartbeat) < 5
    
    status = 'connected' if is_connected else 'disconnected'
    return jsonify({'status': status})

@pi_bp.route('/processed_data_upload', methods=['POST'])
def processed_data_upload():
    """Endpoint này vẫn được Pi sử dụng để gửi kết quả bắn (điểm số, ảnh đã xử lý)."""
    global latest_processed_data
    data = request.get_json()
    if not data:
        return jsonify({'status': 'error', 'message': 'Invalid data'}), 400

    data['shot_id'] = time.time()
    data['saved_to_db'] = False

    active_session_id, active_soldier_id = None, None
    with STATE_LOCK:
        active_session_id = ACTIVE_SHOOTER_STATE.get('session_id')
        active_soldier_id = ACTIVE_SHOOTER_STATE.get('soldier_id')
    
    if active_session_id and active_soldier_id:
        try:
            current_session = db.session.get(TrainingSession, active_session_id)
            if current_session and current_session.status != SessionStatus.COMPLETED:
                image_data = data.get('image_data')
                image_filename = None

                if image_data:
                    try:
                        image_filename = f"shot_{active_session_id}_{active_soldier_id}_{int(time.time())}.jpg"
                        image_path = os.path.join(app.config['SHOT_IMAGE_FOLDER'], image_filename)
                        img_bytes = base64.b64decode(image_data)
                        with open(image_path, 'wb') as f:
                            f.write(img_bytes)
                        logger.info(f"✅ Đã lưu ảnh kết quả: {image_path}")
                    except Exception as e:
                        logger.error(f"❌ Lỗi khi lưu ảnh kết quả: {e}", exc_info=True)
                        image_filename = None

                new_shot = Shot(
                    session_id=active_session_id,
                    soldier_id=active_soldier_id,
                    score=data.get('score'),
                    target_name=data.get('target'),
                    result_image_path=image_filename
                )
                db.session.add(new_shot)
                db.session.commit()
                
                logger.info(f"💾 Đã lưu lần bắn vào DB cho session {active_session_id}")
                data['saved_to_db'] = True
            else:
                status_str = "không tồn tại" if not current_session else "đã kết thúc"
                logger.warning(f"⚠️ Từ chối lưu vì phiên #{active_session_id} {status_str}.")
        except Exception as e:
            db.session.rollback()
            logger.error(f"❌ Lỗi khi lưu lần bắn vào DB: {e}", exc_info=True)
    else:
        logger.warning("⚠️ Nhận dữ liệu bắn nhưng không lưu vì không có xạ thủ được kích hoạt.")

    with STATE_LOCK:
        latest_processed_data.update(data)
    
    # THÊM MỚI: Sau khi nhận được kết quả, phát nó qua WebSocket cho các trình duyệt
    socketio.emit('new_processed_data', latest_processed_data)
    logger.info("SOCKET.IO: Đã phát dữ liệu kết quả bắn mới cho các trình duyệt.")
    
    return jsonify({'status': 'success'})
    
@pi_bp.route('/data_feed')
def data_feed():
    with STATE_LOCK:
        return jsonify(latest_processed_data)

# Các API để gửi lệnh từ web đến Pi vẫn giữ nguyên.
@pi_bp.route('/set_zoom', methods=['POST'])
def set_zoom():
    data = request.get_json()
    zoom_level = data.get('zoom')
    if zoom_level:
        command = {'type': 'zoom', 'value': zoom_level}
        try:
            COMMAND_QUEUE.put_nowait(command)
            return jsonify({'status': 'success', 'message': f'Đã gửi lệnh zoom {zoom_level}x'})
        except queue.Full:
            return jsonify({'status': 'error', 'message': 'Hàng đợi lệnh đang đầy.'}), 503
    return jsonify({'status': 'error', 'message': 'Dữ liệu không hợp lệ.'}), 400
    
@pi_bp.route('/set_center', methods=['POST'])
def set_center():
    data = request.get_json()
    center_value = data.get('center')
    if isinstance(center_value, dict) and 'x' in center_value and 'y' in center_value:
        command = {'type': 'center', 'value': center_value}
    else:
        return jsonify({'status': 'error', 'message': 'Dữ liệu không hợp lệ.'}), 400

    try:
        COMMAND_QUEUE.put_nowait(command)
        return jsonify({'status': 'success', 'message': 'Đã gửi lệnh hiệu chỉnh tâm'})
    except queue.Full:
        return jsonify({'status': 'error', 'message': 'Hàng đợi lệnh đang đầy.'}), 503

@pi_bp.route('/get_command')
def get_command():
    response_data = {
        'command': None,
        'timestamp': time.time()
    }
    try:
        command = COMMAND_QUEUE.get_nowait()
        response_data['command'] = command
    except queue.Empty:
        pass
    
    return jsonify(response_data)

# Các endpoint quản lý trạng thái xạ thủ (giữ nguyên, không thay đổi)
@pi_bp.route('/api/activate_shooter', methods=['POST'])
def activate_shooter():
    data = request.get_json()
    session_id = data.get('session_id')
    soldier_id = data.get('soldier_id')

    if not session_id or not soldier_id:
        return jsonify({'error': 'Thiếu thông tin'}), 400

    with STATE_LOCK:
        ACTIVE_SHOOTER_STATE['session_id'] = str(session_id)
        ACTIVE_SHOOTER_STATE['soldier_id'] = str(soldier_id)
        latest_processed_data.update({
            'time': '--:--:--', 'target': '--', 'score': '--.-', 'shot_id': None
        })
    
    logger.info(f"🔫 Đã kích hoạt xạ thủ ID {soldier_id} cho phiên {session_id}")
    return jsonify({'status': 'success'})

@pi_bp.route('/api/session/<int:session_id>/active_shooter', methods=['GET'])
def get_active_shooter_for_session(session_id):
    with STATE_LOCK:
        active_session_id = ACTIVE_SHOOTER_STATE.get('session_id')
        active_soldier_id = ACTIVE_SHOOTER_STATE.get('soldier_id')

    if active_session_id and int(active_session_id) == session_id:
        return jsonify({'active_soldier_id': int(active_soldier_id)})
    
    return jsonify({'active_soldier_id': None})

@pi_bp.route('/api/deactivate_shooter', methods=['POST'])
def deactivate_shooter():
    with STATE_LOCK:
        session_id = ACTIVE_SHOOTER_STATE['session_id']
        ACTIVE_SHOOTER_STATE['session_id'] = None
        ACTIVE_SHOOTER_STATE['soldier_id'] = None
    
    logger.info(f"🔴 Xạ thủ đã được hủy kích hoạt cho phiên {session_id} (người dùng rời trang).")
    return jsonify({'status': 'deactivated'})