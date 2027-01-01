from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import json

db = SQLAlchemy()

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Device(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    type = db.Column(db.String(50), nullable=False)  # light, fan, lock, sensor
    status = db.Column(db.Text, default='{"on": false, "speed": 0, "energy": 0.0}')
    last_updated = db.Column(db.DateTime, default=datetime.utcnow)
    
    def get_status_dict(self):
        try:
            return json.loads(self.status) if self.status else {"on": False, "speed": 0, "energy": 0.0}
        except (json.JSONDecodeError, TypeError):
            return {"on": False, "speed": 0, "energy": 0.0}
    
    def set_status_dict(self, status_dict):
        self.status = json.dumps(status_dict)
        self.last_updated = datetime.utcnow()

class Reading(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey('device.id'), nullable=False)
    value = db.Column(db.Float)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    device = db.relationship('Device', backref=db.backref('readings', lazy=True))

class History(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey('device.id'), nullable=False)
    action = db.Column(db.String(100))  # "turned on", "speed 50%"
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    device = db.relationship('Device', backref=db.backref('history', lazy=True))

