from app import app, db
from models import Device, User
import argparse
import json
import os


SEED_DEVICES = [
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

DEFAULT_ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', 'admin@example.com')
DEFAULT_ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD')


def _normalize_email(email):
    return str(email or '').strip().lower()


def ensure_schema(reset=False):
    if reset:
        db.drop_all()
    db.create_all()


def ensure_admin_user(email=DEFAULT_ADMIN_EMAIL, password=DEFAULT_ADMIN_PASSWORD, reset_password=False):
    email = _normalize_email(email)
    if not email:
        raise ValueError('Admin email cannot be empty')

    created = False
    password_changed = False

    admin = User.query.filter_by(email=email).first()
    if (not admin or reset_password) and not password:
        raise ValueError('Set ADMIN_PASSWORD or pass an admin password before creating or resetting the admin account.')
    if not admin:
        admin = User(email=email)
        admin.set_password(password)
        db.session.add(admin)
        created = True
        password_changed = True
    elif reset_password:
        admin.set_password(password)
        password_changed = True

    return {
        'email': email,
        'created': created,
        'password_changed': password_changed
    }


def seed_devices(update_existing=False):
    created = 0
    updated = 0

    for row in SEED_DEVICES:
        existing = Device.query.filter_by(name=row["name"], type=row["type"]).first()
        if not existing:
            db.session.add(
                Device(
                    name=row["name"],
                    type=row["type"],
                    status=json.dumps(row["status"])
                )
            )
            created += 1
            continue

        if update_existing:
            existing.status = json.dumps(row["status"])
            db.session.add(existing)
            updated += 1

    return {
        'created': created,
        'updated': updated
    }


def init_db_func(
    reset=False,
    seed=True,
    admin_email=DEFAULT_ADMIN_EMAIL,
    admin_password=DEFAULT_ADMIN_PASSWORD,
    reset_admin_password=False,
    update_existing_devices=False
):
    if reset_admin_password and not admin_password:
        raise ValueError('Set ADMIN_PASSWORD or pass an admin password before resetting the admin account.')

    ensure_schema(reset=reset)

    result = {
        'reset': bool(reset),
        'database_uri': app.config.get('SQLALCHEMY_DATABASE_URI', ''),
        'admin': {'created': False, 'password_changed': False, 'email': _normalize_email(admin_email)},
        'devices': {'created': 0, 'updated': 0}
    }

    if seed:
        if admin_password:
            result['admin'] = ensure_admin_user(
                email=admin_email,
                password=admin_password,
                reset_password=reset_admin_password
            )
        result['devices'] = seed_devices(update_existing=update_existing_devices)

    db.session.commit()
    return result


def parse_args():
    parser = argparse.ArgumentParser(description='Initialize/seed Smart Home database safely.')
    parser.add_argument('--reset', action='store_true', help='Drop all tables before creating schema.')
    parser.add_argument('--no-seed', action='store_true', help='Create schema only, skip admin/device seed.')
    parser.add_argument('--admin-email', default=DEFAULT_ADMIN_EMAIL, help='Admin email to create or update.')
    parser.add_argument('--admin-password', default=DEFAULT_ADMIN_PASSWORD, help='Admin password for created account.')
    parser.add_argument(
        '--reset-admin-password',
        action='store_true',
        help='Reset password for existing admin user email.'
    )
    parser.add_argument(
        '--update-existing-devices',
        action='store_true',
        help='Overwrite status for already existing seeded devices.'
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    with app.app_context():
        outcome = init_db_func(
            reset=args.reset,
            seed=not args.no_seed,
            admin_email=args.admin_email,
            admin_password=args.admin_password,
            reset_admin_password=args.reset_admin_password,
            update_existing_devices=args.update_existing_devices
        )

    print('Database setup completed:')
    print(f"- reset: {outcome['reset']}")
    print(f"- admin email: {outcome['admin']['email']}")
    print(f"- admin created: {outcome['admin']['created']}")
    print(f"- admin password changed: {outcome['admin']['password_changed']}")
    print(f"- devices created: {outcome['devices']['created']}")
    print(f"- devices updated: {outcome['devices']['updated']}")
