from flask import Flask, render_template, jsonify, request, Response, redirect, url_for, flash
from flask_migrate import Migrate
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from models import db, Device, Reading, History, User
from config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from wtforms import StringField, PasswordField, validators
from flask_wtf import FlaskForm
from dotenv import load_dotenv
from datetime import datetime, timedelta
import threading
import time
import random
import json
import os
import hmac
import math
import queue
import shlex
import subprocess
from urllib.parse import urlparse
from flask_cors import CORS

load_dotenv()

DEFAULT_ADMIN_EMAIL = (os.getenv('ADMIN_EMAIL', 'admin@example.com') or '').strip().lower() or 'admin@example.com'
DEFAULT_ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD')
IOT_SIMULATION_INTERVAL_SECONDS = 3

DEFAULT_DEVICE_SEED = [
    {"name": "Living Room Light", "type": "light", "status": {"on": False, "energy": 0.0}},
    {"name": "Kitchen Overhead", "type": "light", "status": {"on": False, "energy": 0.0}},
    {"name": "Kitchen Cabinet", "type": "light", "status": {"on": False, "energy": 0.0}},
    {"name": "Bedroom Ceiling", "type": "light", "status": {"on": False, "energy": 0.0}},
    {"name": "Bedroom Bedside", "type": "light", "status": {"on": False, "energy": 0.0}},
    {"name": "Hallway Light", "type": "light", "status": {"on": False, "energy": 0.0}},
    {"name": "Dining", "type": "light", "status": {"on": False, "energy": 0.0}},
    {"name": "Living Room Fan", "type": "fan", "status": {"on": False, "speed": 0, "energy": 0.0}},
    {"name": "Bedroom Fan", "type": "fan", "status": {"on": False, "speed": 0, "energy": 0.0}},
    {"name": "Kitchen Fan", "type": "fan", "status": {"on": False, "speed": 0, "energy": 0.0}},
    {"name": "Front Door", "type": "lock", "status": {"locked": True, "on": False, "energy": 0.0}},
    {"name": "Garage Door", "type": "lock", "status": {"locked": True, "on": False, "energy": 0.0}},
    {"name": "Living Room AC", "type": "ac", "status": {"on": False, "temp": 22, "mode": "cool", "energy": 0.0}},
    {"name": "Bedroom AC", "type": "ac", "status": {"on": False, "temp": 22, "mode": "cool", "energy": 0.0}},
    {"name": "Front Door CCTV", "type": "cctv", "status": {"on": True, "motion": False, "recordings": 0, "energy": 0.0}},
    {"name": "Garage CCTV", "type": "cctv", "status": {"on": True, "motion": False, "recordings": 0, "energy": 0.0}},
    {"name": "Living Temperature", "type": "sensor", "status": {"value": 24.0}},
    {"name": "Kitchen Temperature", "type": "sensor", "status": {"value": 25.0}},
    {"name": "Living Humidity", "type": "sensor", "status": {"value": 45.0}},
    {"name": "Kitchen Humidity", "type": "sensor", "status": {"value": 50.0}},
]

_iot_simulation_lock = threading.Lock()
_iot_simulation_thread = None
_clients_lock = threading.Lock()


def _is_truthy(value):
    return str(value).strip().lower() in {'1', 'true', 'yes', 'on'}


def _is_vercel_runtime():
    return _is_truthy(os.getenv('VERCEL', '0')) or bool(str(os.getenv('VERCEL_ENV', '')).strip())


IS_VERCEL_RUNTIME = _is_vercel_runtime()
AUTO_BOOTSTRAP_DB_ON_STARTUP = _is_truthy(
    os.getenv('AUTO_BOOTSTRAP_DB_ON_STARTUP', '0' if IS_VERCEL_RUNTIME else '1')
)
ENABLE_IOT_SIMULATION = _is_truthy(
    os.getenv('ENABLE_IOT_SIMULATION', '0' if IS_VERCEL_RUNTIME else '1')
)


def _can_connect_database(uri):
    if not uri:
        return False

    connect_args = {}
    if uri.startswith('postgresql'):
        connect_args['connect_timeout'] = int(os.getenv('DB_CONNECT_TIMEOUT_SECONDS', '5'))

    engine = create_engine(uri, pool_pre_ping=True, connect_args=connect_args)
    try:
        with engine.connect() as conn:
            conn.execute(text('SELECT 1'))
        return True
    except SQLAlchemyError:
        return False
    finally:
        engine.dispose()


def _configure_database_with_fallback(flask_app):
    configured_uri = flask_app.config.get('SQLALCHEMY_DATABASE_URI')
    if not configured_uri:
        flask_app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///smart_home.db'
        return

    if configured_uri.startswith('sqlite'):
        return

    if _can_connect_database(configured_uri):
        return

    fallback_default = '0' if IS_VERCEL_RUNTIME else '1'
    if _is_truthy(os.getenv('DB_FALLBACK_TO_SQLITE', fallback_default)):
        fallback_uri = os.getenv('SQLITE_FALLBACK_URI', 'sqlite:///smart_home.db')
        flask_app.config['SQLALCHEMY_DATABASE_URI'] = fallback_uri
        print('[db] WARNING: Primary database unreachable. Falling back to SQLite.')
    else:
        print('[db] WARNING: Primary database unreachable and fallback disabled.')


def _seed_admin_if_missing():
    existing_admin = User.query.filter_by(email=DEFAULT_ADMIN_EMAIL).first()
    if existing_admin or not DEFAULT_ADMIN_PASSWORD:
        return False

    admin = User(email=DEFAULT_ADMIN_EMAIL)
    admin.set_password(DEFAULT_ADMIN_PASSWORD)
    db.session.add(admin)
    return True


def _seed_devices_if_missing():
    existing_pairs = set(db.session.query(Device.name, Device.type).all())
    created = 0
    for row in DEFAULT_DEVICE_SEED:
        key = (row['name'], row['type'])
        if key in existing_pairs:
            continue
        db.session.add(
            Device(
                name=row['name'],
                type=row['type'],
                status=json.dumps(row['status'])
            )
        )
        created += 1
    return created


def _bootstrap_default_data():
    try:
        admin_created = _seed_admin_if_missing()
        devices_created = _seed_devices_if_missing()
        db.session.commit()
        if admin_created or devices_created:
            print(
                f'[db] Seed complete: admin_created={admin_created} '
                f'devices_created={devices_created}'
            )
    except SQLAlchemyError as exc:
        db.session.rollback()
        print(f'[db] WARNING: Seed skipped due to database error: {exc}')


app = Flask(__name__)
if IS_VERCEL_RUNTIME:
    vercel_instance_path = os.getenv('FLASK_INSTANCE_PATH', '/tmp/instance')
    os.makedirs(vercel_instance_path, exist_ok=True)
    app = Flask(__name__, instance_path=vercel_instance_path)
app.config.from_object(Config)
auth_required = _is_truthy(os.getenv('AUTH_REQUIRED', '1' if IS_VERCEL_RUNTIME else '0'))
app.config['LOGIN_DISABLED'] = not auth_required
if auth_required and not os.getenv('SECRET_KEY'):
    raise RuntimeError('SECRET_KEY must be configured when AUTH_REQUIRED is enabled.')
if auth_required and not DEFAULT_ADMIN_PASSWORD:
    raise RuntimeError('ADMIN_PASSWORD must be configured when AUTH_REQUIRED is enabled.')
_configure_database_with_fallback(app)
db.init_app(app)
migrate = Migrate(app, db)

arduino_origins = [
    origin.strip()
    for origin in os.getenv('ARDUINO_CORS_ORIGINS', '').split(',')
    if origin.strip()
]
if arduino_origins:
    CORS(app, resources={r'/api/arduino/*': {'origins': arduino_origins}})

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please sign in to access the dashboard.'
login_manager.login_message_category = 'info'

class LoginForm(FlaskForm):
    email = StringField('Email', validators=[validators.DataRequired(), validators.Email()])
    password = PasswordField('Password', validators=[validators.DataRequired()])

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

clients = []  # SSE clients

IR_ALLOWED_COMMANDS = {
    'power',
    'mode',
    'temp_up',
    'temp_down',
    'fan_up',
    'fan_down',
    'cctv_on',
    'cctv_off',
    'lock',
    'unlock',
    'all_off',
    'siren_on',
    'siren_off'
}

IR_GLOBAL_COMMANDS = {'lock', 'unlock', 'all_off', 'siren_on', 'siren_off'}

IR_TARGET_TYPES = {
    'power': {'light', 'fan', 'ac', 'lock', 'cctv'},
    'mode': {'ac'},
    'temp_up': {'ac'},
    'temp_down': {'ac'},
    'fan_up': {'fan'},
    'fan_down': {'fan'},
    'cctv_on': {'cctv'},
    'cctv_off': {'cctv'}
}

# Simulated IoT simulation thread (extended)
def simulate_iot():
    while True:
        time.sleep(IOT_SIMULATION_INTERVAL_SECONDS)
        with app.app_context():
            try:
                # Multiple temp/humidity sensors
                temp_devices = Device.query.filter(Device.name.like('%Temperature%')).all()
                for temp_device in temp_devices:
                    reading = Reading(device_id=temp_device.id, value=round(random.uniform(18, 32), 1))
                    db.session.add(reading)

                hum_devices = Device.query.filter(Device.name.like('%Humidity%')).all()
                for hum_device in hum_devices:
                    reading = Reading(device_id=hum_device.id, value=round(random.uniform(30, 80), 1))
                    db.session.add(reading)

                # Update energy for ON devices
                active_devices = Device.query.filter(Device.type != 'sensor').all()
                for device in active_devices:
                    status_dict = device.get_status_dict()
                    if status_dict.get('on', False):
                        consumption = random.uniform(0.01, 0.05) * (status_dict.get('speed', 50) / 100)
                        status_dict['energy'] = round(status_dict.get('energy', 0) + consumption, 2)
                        device.set_status_dict(status_dict)
                    db.session.add(device)

                db.session.commit()
                notify_clients('update')
            except SQLAlchemyError:
                db.session.rollback()

def notify_clients(event, data=None):
    message = json.dumps({'event': event, 'data': data or {}})
    with _clients_lock:
        active_clients = tuple(clients)
    for client in active_clients:
        try:
            client.put_nowait(message)
        except queue.Full:
            try:
                client.get_nowait()
            except queue.Empty:
                pass
            client.put_nowait(message)


def start_iot_simulation_once():
    global _iot_simulation_thread
    if not ENABLE_IOT_SIMULATION:
        return False
    with _iot_simulation_lock:
        if _iot_simulation_thread and _iot_simulation_thread.is_alive():
            return False
        _iot_simulation_thread = threading.Thread(target=simulate_iot, daemon=True, name='iot-simulation')
        _iot_simulation_thread.start()
        return True


def serialize_device(device):
    return {
        'id': device.id,
        'name': device.name,
        'type': device.type,
        'status': device.get_status_dict(),
        'last_updated': device.last_updated.isoformat() if device.last_updated else None
    }


def is_truthy(value):
    return str(value).strip().lower() in {'1', 'true', 'yes', 'on'}


def emit_ir_signal(command, target=None):
    """Emit through optional hardware hook command if configured."""
    template = os.getenv('IR_BLASTER_EMIT_COMMAND', '').strip()
    if not template:
        return {
            'mode': 'software',
            'emitted': False,
            'ok': True,
            'detail': 'No IR_BLASTER_EMIT_COMMAND configured'
        }

    context = {
        'command': command,
        'device_id': str(target.id) if target else '',
        'device_name': target.name if target else '',
        'device_type': target.type if target else ''
    }

    try:
        command_args = [piece.format(**context) for piece in shlex.split(template)]
    except Exception as exc:
        return {
            'mode': 'hardware',
            'emitted': False,
            'ok': False,
            'detail': f'Invalid IR_BLASTER_EMIT_COMMAND template: {exc}'
        }

    try:
        result = subprocess.run(
            command_args,
            capture_output=True,
            text=True,
            timeout=6,
            check=False
        )
    except Exception as exc:
        return {
            'mode': 'hardware',
            'emitted': False,
            'ok': False,
            'detail': f'IR emitter execution failed: {exc}'
        }

    output = (result.stdout or result.stderr or '').strip()
    return {
        'mode': 'hardware',
        'emitted': result.returncode == 0,
        'ok': result.returncode == 0,
        'detail': output[:240] if output else f'exit={result.returncode}'
    }


@app.route('/sse')
@login_required
def sse():
    def stream():
        client = queue.Queue(maxsize=100)
        with _clients_lock:
            clients.append(client)
        try:
            yield f"data: {json.dumps({'event': 'connected'})}\n\n"
            while True:
                try:
                    message = client.get(timeout=15)
                except queue.Empty:
                    yield ': keep-alive\n\n'
                else:
                    yield f'data: {message}\n\n'
        finally:
            with _clients_lock:
                if client in clients:
                    clients.remove(client)

    return Response(
        stream(),
        mimetype='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'}
    )

@app.route('/api/devices')
@login_required
def get_devices():
    devices = Device.query.all()
    return jsonify([serialize_device(d) for d in devices])

@app.route('/api/readings/<int:device_id>')
@login_required
def get_readings(device_id):
    readings = Reading.query.filter_by(device_id=device_id).order_by(Reading.timestamp.desc()).limit(100).all()
    return jsonify([{
        'value': r.value,
        'timestamp': r.timestamp.isoformat()
    } for r in readings])

@app.route('/api/history')
@login_required
def get_history():
    histories = History.query.order_by(History.timestamp.desc()).limit(50).all()
    return jsonify([{
        'action': h.action,
        'device_name': h.device.name,
        'timestamp': h.timestamp.isoformat()
    } for h in histories])

@app.route('/api/toggle/<int:device_id>', methods=['POST'])
@login_required
def toggle_device(device_id):
    device = Device.query.get(device_id)
    if device and device.type != 'sensor':
        status_dict = device.get_status_dict()
        status_dict['on'] = not status_dict.get('on', False)
        device.set_status_dict(status_dict)
        action = f"{'Turned ON' if status_dict['on'] else 'Turned OFF'} {device.name}"
        db.session.add(History(device_id=device.id, action=action))
        db.session.commit()
        notify_clients('toggle', {'device_id': device_id})
        return jsonify({'status': status_dict})
    return jsonify({'error': 'Invalid device'}), 400

@app.route('/api/device/<int:device_id>/status', methods=['POST'])
@login_required
def set_device_status(device_id):
    device = Device.query.get(device_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404

    payload = request.get_json(silent=True) or {}
    status_update = payload.get('status')
    action = str(payload.get('action', '')).strip()

    if not isinstance(status_update, dict):
        return jsonify({'error': 'status object required'}), 400

    current_status = device.get_status_dict()
    current_status.update(status_update)
    device.set_status_dict(current_status)

    db.session.add(device)
    if action:
        db.session.add(History(device_id=device.id, action=action[:100]))

    db.session.commit()
    notify_clients('status', {'device_id': device_id})
    return jsonify({'status': current_status})


@app.route('/api/ir/command', methods=['POST'])
@login_required
def ir_command():
    payload = request.get_json(silent=True) or {}
    command = str(payload.get('command', '')).strip().lower()
    target_device_id = payload.get('target_device_id')

    if command not in IR_ALLOWED_COMMANDS:
        return jsonify({'error': 'Unsupported IR command'}), 400

    target = None
    requires_target = command not in IR_GLOBAL_COMMANDS
    if requires_target:
        try:
            target_id = int(target_device_id)
        except (TypeError, ValueError):
            return jsonify({'error': 'target_device_id is required for this command'}), 400
        target = Device.query.get(target_id)
        if not target:
            return jsonify({'error': 'Target device not found'}), 404
        allowed_types = IR_TARGET_TYPES.get(command, set())
        if allowed_types and target.type not in allowed_types:
            return jsonify({'error': f'{command} not valid for device type {target.type}'}), 400

    changed_devices = {}
    history_messages = []
    ir_signal = ''

    def mark_changed(device):
        changed_devices[device.id] = device
        db.session.add(device)

    def push_history(device, action):
        history_messages.append(History(device_id=device.id, action=action[:100]))

    if command == 'power':
        status = target.get_status_dict()
        if target.type == 'lock':
            next_locked = not bool(status.get('locked', not status.get('on', False)))
            status['locked'] = next_locked
            status['on'] = not next_locked
            target.set_status_dict(status)
            mark_changed(target)
            push_history(target, f'IR {"Locked" if next_locked else "Unlocked"} {target.name}')
            ir_signal = f"POWER -> {target.name} ({'LOCKED' if next_locked else 'UNLOCKED'})"
        elif target.type == 'cctv':
            next_on = not bool(status.get('on', False))
            status['on'] = next_on
            if next_on:
                status['motion'] = False
            else:
                status['motion'] = False
            target.set_status_dict(status)
            mark_changed(target)
            push_history(target, f"CCTV {'ON' if next_on else 'OFF'} via IR power - {target.name}")
            ir_signal = f"POWER -> {target.name} ({'ON' if next_on else 'OFF'})"
        else:
            next_on = not bool(status.get('on', False))
            status['on'] = next_on
            if target.type == 'fan' and not next_on:
                status['speed'] = 0
            target.set_status_dict(status)
            mark_changed(target)
            push_history(target, f"{'Turned ON' if next_on else 'Turned OFF'} {target.name} via IR")
            ir_signal = f"POWER -> {target.name} ({'ON' if next_on else 'OFF'})"

    elif command == 'mode':
        status = target.get_status_dict()
        modes = ['cool', 'dry', 'fan', 'heat']
        current_mode = str(status.get('mode', 'cool')).lower()
        if current_mode not in modes:
            current_mode = 'cool'
        next_mode = modes[(modes.index(current_mode) + 1) % len(modes)]
        status['mode'] = next_mode
        status['on'] = True
        target.set_status_dict(status)
        mark_changed(target)
        push_history(target, f'IR mode changed - {target.name} {next_mode.upper()}')
        ir_signal = f'MODE -> {target.name} ({next_mode.upper()})'

    elif command in {'temp_up', 'temp_down'}:
        status = target.get_status_dict()
        delta = 1 if command == 'temp_up' else -1
        temp = int(status.get('temp', 22)) + delta
        temp = max(16, min(30, temp))
        status['temp'] = temp
        status['on'] = True
        target.set_status_dict(status)
        mark_changed(target)
        push_history(target, f'IR temp set {temp}C - {target.name}')
        ir_signal = f"{'TEMP +' if command == 'temp_up' else 'TEMP -'} -> {target.name} ({temp}C)"

    elif command in {'fan_up', 'fan_down'}:
        status = target.get_status_dict()
        delta = 10 if command == 'fan_up' else -10
        speed = int(status.get('speed', 0)) + delta
        speed = max(0, min(100, speed))
        status['speed'] = speed
        status['on'] = speed > 0
        target.set_status_dict(status)
        mark_changed(target)
        push_history(target, f'IR fan speed {speed}% - {target.name}')
        ir_signal = f"{'FAN +' if command == 'fan_up' else 'FAN -'} -> {target.name} ({speed}%)"

    elif command == 'cctv_on':
        status = target.get_status_dict()
        status['on'] = True
        status['motion'] = False
        target.set_status_dict(status)
        mark_changed(target)
        push_history(target, f'CCTV ON via IR - {target.name}')
        ir_signal = f'CCTV ON -> {target.name}'

    elif command == 'cctv_off':
        status = target.get_status_dict()
        status['on'] = False
        status['motion'] = False
        target.set_status_dict(status)
        mark_changed(target)
        push_history(target, f'CCTV OFF via IR - {target.name}')
        ir_signal = f'CCTV OFF -> {target.name}'

    elif command in {'lock', 'unlock'}:
        should_lock = command == 'lock'
        locks = Device.query.filter_by(type='lock').all()
        for lock in locks:
            status = lock.get_status_dict()
            status['locked'] = should_lock
            status['on'] = not should_lock
            lock.set_status_dict(status)
            mark_changed(lock)
            push_history(lock, f'IR {"Locked" if should_lock else "Unlocked"} {lock.name}')
        ir_signal = 'LOCK ALL -> Doors' if should_lock else 'UNLOCK ALL -> Doors'

    elif command == 'all_off':
        controllable = Device.query.filter(Device.type.in_(['light', 'fan', 'ac', 'lock'])).all()
        for device in controllable:
            status = device.get_status_dict()
            if device.type == 'lock':
                status['locked'] = True
                status['on'] = False
            else:
                status['on'] = False
                if device.type == 'fan':
                    status['speed'] = 0
            device.set_status_dict(status)
            mark_changed(device)
            push_history(device, f'IR all-off scene - {device.name}')
        ir_signal = 'ALL OFF -> Lights/Fans/AC'

    elif command == 'siren_on':
        ir_signal = 'SIREN ON -> Security'

    elif command == 'siren_off':
        ir_signal = 'SIREN OFF -> Security'

    for history in history_messages:
        db.session.add(history)

    db.session.commit()

    if changed_devices:
        notify_clients('status', {
            'source': 'ir',
            'device_ids': list(changed_devices.keys()),
            'command': command
        })

    emit_result = emit_ir_signal(command, target)
    strict_hw = is_truthy(os.getenv('IR_BLASTER_STRICT', '0'))
    if strict_hw and emit_result.get('mode') == 'hardware' and not emit_result.get('ok'):
        return jsonify({
            'ok': False,
            'error': 'IR hardware emit failed',
            'ir': {
                'command': command,
                'target_device_id': target.id if target else None,
                'last_signal': ir_signal,
                'hardware': emit_result
            }
        }), 502

    devices = Device.query.all()
    return jsonify({
        'ok': True,
        'devices': [serialize_device(d) for d in devices],
        'ir': {
            'command': command,
            'target_device_id': target.id if target else None,
            'last_signal': ir_signal,
            'hardware': emit_result
        }
    })

@app.route('/api/set-speed/<int:device_id>', methods=['POST'])
@login_required
def set_speed(device_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'JSON object required'}), 400

    speed = data.get('speed', 0)
    if isinstance(speed, bool) or not isinstance(speed, int) or not 0 <= speed <= 100:
        return jsonify({'error': 'Speed must be an integer from 0 to 100'}), 400
    
    device = Device.query.get(device_id)
    if device and device.type == 'fan':
        status_dict = device.get_status_dict()
        status_dict['speed'] = speed
        device.set_status_dict(status_dict)
        action = f"Fan speed set to {speed}% - {device.name}"
        db.session.add(History(device_id=device.id, action=action))
        db.session.commit()
        notify_clients('speed', {'device_id': device_id, 'speed': speed})
        return jsonify({'status': status_dict})
    return jsonify({'error': 'Invalid fan'}), 400

@app.route('/api/rooms')
@login_required
def get_rooms():
    rooms = {
        'Living Room': ['💡 Living Room Lights', '🌀 Living Fan', '🌡️ Living Temperature', '💧 Living Humidity'],
        'Kitchen': ['💡 Kitchen Lights', '🌡️ Kitchen Temperature', '💧 Kitchen Humidity'],
        'Bedroom': ['🌀 Bedroom Fan'],
        'Exterior': ['🔒 Front Door Lock', '🔒 Garage Door Lock']
    }
    return jsonify(rooms)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if app.config.get('LOGIN_DISABLED'):
        return redirect(url_for('dashboard'))

    form = LoginForm()
    if form.validate_on_submit():
        email = (form.email.data or '').strip().lower()
        password = form.password.data or ''

        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            login_user(user)
            next_page = request.args.get('next', '').strip()
            parsed_next_page = urlparse(next_page)
            if (
                parsed_next_page.path.startswith('/')
                and not next_page.startswith('//')
                and not parsed_next_page.netloc
                and not parsed_next_page.scheme
            ):
                return redirect(next_page)
            return redirect(url_for('dashboard'))

        flash('Invalid email or password', 'error')

    return render_template('login.html', form=form)

def _arduino_auth_error():
    if not auth_required:
        return None

    expected_token = os.getenv('ARDUINO_API_TOKEN', '')
    if not expected_token:
        return jsonify({'ok': False, 'error': 'Arduino API token is not configured'}), 503

    supplied_token = request.headers.get('X-Arduino-Token', '')
    if not hmac.compare_digest(supplied_token, expected_token):
        return jsonify({'ok': False, 'error': 'Unauthorized'}), 401

    return None


@app.route('/api/arduino/command', methods=['POST'])
def arduino_command():
    auth_error = _arduino_auth_error()
    if auth_error:
        return auth_error

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form.to_dict(flat=True) if request.form else {}

    cmd = str(data.get('cmd', '')).strip().upper()
    device_name = str(data.get('device', '')).strip()
    action = str(data.get('action', '')).strip().upper()

    if not cmd:
        return jsonify({'ok': False, 'error': 'cmd required'}), 400

    response = {'ok': True, 'cmd': cmd, 'device': device_name, 'action': action}

    # LED command
    if cmd.startswith('LED'):
        device = Device.query.filter(
            Device.type == 'light',
            Device.name.like('%Living%')
        ).first()
        if not device:
            return jsonify({'ok': False, 'error': 'Mapped LED device not found'}), 404

        led_on = action in {'ON', '1', 'HIGH', 'TRUE'}
        status = device.get_status_dict()
        status['on'] = led_on
        device.set_status_dict(status)
        db.session.add(
            History(
                device_id=device.id,
                action=f"Arduino: LED {'ON' if led_on else 'OFF'}"
            )
        )
        db.session.commit()
        notify_clients('update')
        response['message'] = f"LED {'ON' if led_on else 'OFF'}"

    # FAN command
    elif cmd.startswith('FAN'):
        device = Device.query.filter(
            Device.type == 'fan',
            Device.name.like('%Living%')
        ).first()
        if not device:
            return jsonify({'ok': False, 'error': 'Mapped fan device not found'}), 404

        status = device.get_status_dict()
        if 'SPEED_' in action:
            try:
                speed = int(action.replace('SPEED_', '', 1))
            except ValueError:
                return jsonify({'ok': False, 'error': 'Invalid FAN speed format'}), 400
            speed = max(0, min(100, speed))
            status['speed'] = speed
            status['on'] = speed > 0
            response['message'] = f"Fan speed {speed}%"
        elif action in {'ON', '1', 'HIGH', 'TRUE'}:
            status['on'] = True
            status['speed'] = max(1, int(status.get('speed', 50) or 50))
            response['message'] = 'Fan ON'
        else:
            status['on'] = False
            status['speed'] = 0
            response['message'] = 'Fan OFF'
        device.set_status_dict(status)
        db.session.add(History(device_id=device.id, action=f"Arduino: {response['message']}"))
        db.session.commit()
        notify_clients('update')

    # LOCK command
    elif cmd.startswith('LOCK'):
        device = Device.query.filter(
            Device.type == 'lock',
            Device.name.like('%Front%')
        ).first()
        if not device:
            return jsonify({'ok': False, 'error': 'Mapped lock device not found'}), 404

        should_lock = action in {'LOCK', 'ON', 'CLOSE', 'CLOSED', '1', 'HIGH', 'TRUE'}
        status = device.get_status_dict()
        status['locked'] = should_lock
        status['on'] = not should_lock
        device.set_status_dict(status)
        db.session.add(
            History(
                device_id=device.id,
                action=f"Arduino: Door {'Locked' if should_lock else 'Unlocked'}"
            )
        )
        db.session.commit()
        notify_clients('update')
        response['message'] = f"Door {'Locked' if should_lock else 'Unlocked'}"

    # AC command
    elif cmd.startswith('AC'):
        device = Device.query.filter(
            Device.type == 'ac',
            Device.name.like('%Living%')
        ).first()
        if not device:
            return jsonify({'ok': False, 'error': 'Mapped AC device not found'}), 404

        status = device.get_status_dict()
        if action in {'ON', '1', 'HIGH', 'TRUE'}:
            status['on'] = True
        elif action in {'OFF', '0', 'LOW', 'FALSE'}:
            status['on'] = False
        elif action in {'TEMP_UP', 'UP', '+'}:
            status['temp'] = min(int(status.get('temp', 22)) + 1, 30)
        elif action in {'TEMP_DOWN', 'DOWN', '-'}:
            status['temp'] = max(int(status.get('temp', 22)) - 1, 16)
        device.set_status_dict(status)
        db.session.add(History(device_id=device.id, action=f"Arduino: AC {action or 'UPDATE'}"))
        db.session.commit()
        notify_clients('update')
        response['message'] = f"AC {action or 'UPDATE'}"
        response['temp'] = status.get('temp', 22)

    # CCTV command
    elif cmd.startswith('CCTV'):
        device = Device.query.filter(
            Device.type == 'cctv',
            Device.name.like('%Front%')
        ).first()
        if not device:
            return jsonify({'ok': False, 'error': 'Mapped CCTV device not found'}), 404

        status = device.get_status_dict()
        if action in {'ON', '1', 'HIGH', 'TRUE'}:
            status['on'] = True
        elif action in {'OFF', '0', 'LOW', 'FALSE'}:
            status['on'] = False
        elif action in {'MOTION', 'DETECT', 'DETECTED'}:
            status['motion'] = True
            status['recordings'] = int(status.get('recordings', 0) or 0) + 1
        device.set_status_dict(status)
        db.session.add(History(device_id=device.id, action=f"Arduino: CCTV {action or 'UPDATE'}"))
        db.session.commit()
        notify_clients('update')
        response['message'] = f"CCTV {action or 'UPDATE'}"

    else:
        return jsonify({'ok': False, 'error': f'Unsupported cmd: {cmd}'}), 400

    return jsonify(response), 200


@app.route('/api/arduino/sensor', methods=['POST'])
def arduino_sensor():
    auth_error = _arduino_auth_error()
    if auth_error:
        return auth_error

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form.to_dict(flat=True) if request.form else {}

    sensor_type = str(data.get('type', '')).strip().lower()
    location = str(data.get('location', 'living')).strip().lower()
    try:
        value = float(data.get('value', 0))
    except (TypeError, ValueError):
        return jsonify({'ok': False, 'error': 'Invalid sensor value'}), 400
    if not math.isfinite(value):
        return jsonify({'ok': False, 'error': 'Sensor value must be finite'}), 400

    # Device name mapping
    name_map = {
        ('temp', 'living'): 'Living Temperature',
        ('temp', 'kitchen'): 'Kitchen Temperature',
        ('humidity', 'living'): 'Living Humidity',
        ('humidity', 'kitchen'): 'Kitchen Humidity',
    }
    device_name = name_map.get((sensor_type, location))

    if device_name:
        device = Device.query.filter_by(name=device_name).first()
        if device:
            status = device.get_status_dict()
            status['value'] = round(value, 1)
            device.set_status_dict(status)
            db.session.add(Reading(device_id=device.id, value=value))
            db.session.commit()
            notify_clients('update')
            return jsonify({'ok': True, 'device': device_name, 'value': value})

    return jsonify({'ok': False, 'error': 'Sensor not found'}), 404

@app.route('/logout')
@login_required
def logout():
    logout_user()
    if app.config.get('LOGIN_DISABLED'):
        return redirect(url_for('dashboard'))
    flash('Logged out successfully', 'success')
    return redirect(url_for('login'))

@app.route('/')
def index():
    if app.config.get('LOGIN_DISABLED') or current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/index.html')
@app.route('/smart-home-dashboard.html')
def legacy_dashboard_entry():
    return redirect(url_for('index'))

@app.route('/dashboard')
@login_required
def dashboard():
    return render_template('index.html')

@app.route('/mobile')
@login_required
def mobile_dashboard():
    return render_template('mobile.html')

@app.route('/init_db')
@login_required
def init_db():
    from db_init import init_db_func

    reset_requested = is_truthy(request.args.get('reset', '0'))
    if reset_requested and not app.debug:
        return jsonify({
            'ok': False,
            'error': 'reset=1 is allowed only when Flask debug mode is enabled'
        }), 403

    result = init_db_func(
        reset=reset_requested,
        seed=not is_truthy(request.args.get('no_seed', '0')),
        admin_email=request.args.get('admin_email') or os.environ.get('ADMIN_EMAIL', 'admin@example.com'),
        admin_password=os.environ.get('ADMIN_PASSWORD'),
        reset_admin_password=is_truthy(request.args.get('reset_admin_password', '0')),
        update_existing_devices=is_truthy(request.args.get('update_existing_devices', '0'))
    )

    simulation_started = start_iot_simulation_once()
    return jsonify({
        'ok': True,
        'result': {
            'reset': result['reset'],
            'admin': result['admin'],
            'devices': result['devices']
        },
        'simulation_started': simulation_started
    })


def initialize_runtime_state():
    effective_db_uri = str(app.config.get('SQLALCHEMY_DATABASE_URI', '') or '').strip().lower()
    force_bootstrap_for_serverless_sqlite = IS_VERCEL_RUNTIME and effective_db_uri.startswith('sqlite')
    if AUTO_BOOTSTRAP_DB_ON_STARTUP or force_bootstrap_for_serverless_sqlite:
        with app.app_context():
            try:
                db.create_all()
                _bootstrap_default_data()
            except SQLAlchemyError as exc:
                print(f'[db] WARNING: Could not create tables on startup: {exc}')
    start_iot_simulation_once()


initialize_runtime_state()

if __name__ == '__main__':
    app.run(
        debug=_is_truthy(os.getenv('FLASK_DEBUG', '0')),
        host=os.getenv('FLASK_HOST', '127.0.0.1'),
        port=int(os.getenv('FLASK_PORT', '5000'))
    )
