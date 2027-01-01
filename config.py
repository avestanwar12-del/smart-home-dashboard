import os
from dotenv import load_dotenv
from sqlalchemy.engine import URL

load_dotenv()


def _database_url():
    database_url = os.environ.get('DATABASE_URL')
    if database_url:
        if database_url.startswith('postgres://'):
            return database_url.replace('postgres://', 'postgresql://', 1)
        return database_url

    postgres_host = os.environ.get('POSTGRES_HOST')
    if postgres_host:
        return URL.create(
            'postgresql+psycopg2',
            username=os.environ.get('POSTGRES_USER'),
            password=os.environ.get('POSTGRES_PASSWORD'),
            host=postgres_host,
            port=int(os.environ.get('POSTGRES_PORT', '5432')),
            database=os.environ.get('POSTGRES_DB'),
        ).render_as_string(hide_password=False)

    return 'sqlite:///smart_home.db'


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-smart-home-key'
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
