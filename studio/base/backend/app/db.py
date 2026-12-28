"""One transaction per request. Migrations and credentials are provided at launch."""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase,sessionmaker
from sqlalchemy.pool import NullPool

class Base(DeclarativeBase):
    pass

url=os.environ['DATABASE_URL'].replace("postgresql://","postgresql+psycopg://",1)
if not url.startswith('postgresql+psycopg://'):
    raise ValueError('Use a project PostgreSQL database')
engine=create_engine(url,poolclass=NullPool,connect_args={'prepare_threshold':None},hide_parameters=True)
Session=sessionmaker(engine,expire_on_commit=False)

def transaction():
    with Session.begin() as db:
        yield db
