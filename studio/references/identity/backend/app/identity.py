"""Isolated app accounts. One owner bootstrap, subsequent signups are customers."""
import hashlib
import secrets
import time
from typing import Annotated
from fastapi import APIRouter,Depends,Header,HTTPException
from pydantic import BaseModel,Field
from pwdlib import PasswordHash
from sqlalchemy import ForeignKey,String,delete,select,text
from sqlalchemy.orm import Mapped,mapped_column,Session
from .db import Base,transaction

class User(Base):
    __tablename__='accounts'
    id:Mapped[int]=mapped_column(primary_key=True)
    name:Mapped[str]=mapped_column(String(32),unique=True)
    password_hash:Mapped[str]
    role:Mapped[str]

class Login(Base):
    __tablename__='sessions'
    digest:Mapped[str]=mapped_column(String(64),primary_key=True)
    user_id:Mapped[int]=mapped_column(ForeignKey('accounts.id'))
    expires:Mapped[int]

class Credentials(BaseModel):
    name:str=Field(pattern=r'^[\p{L}0-9_-]{2,32}$')
    password:str=Field(min_length=8,max_length=128)

router=APIRouter()
DB=Annotated[Session,Depends(transaction,scope="function")]
hasher=PasswordHash.recommended()
def digest(s):return hashlib.sha256(s.encode()).hexdigest()

def identify(db:DB,authorization:Annotated[str|None,Header()]=None):
    if not authorization or not authorization.startswith('Bearer '):
        raise HTTPException(401,'请先登录')
    record=db.get(Login,digest(authorization[7:]))
    if not record or record.expires<time.time():
        raise HTTPException(401,'登录已过期')
    return db.get(User,record.user_id)

Actor=Annotated[User,Depends(identify)]
def require_admin(user:Actor):
    if user.role!='admin':raise HTTPException(403,'需要管理员权限')
    return user
Admin=Annotated[User,Depends(require_admin)]

@router.get('/setup')
def setup(db:DB):
    return {'initialized':bool(db.scalar(select(User.id).limit(1)))}

def ticket(db,user):
    token=secrets.token_urlsafe(32)
    db.execute(delete(Login).where(Login.expires<int(time.time())))
    db.add(Login(digest=digest(token),user_id=user.id,expires=int(time.time())+28800))
    return dict(token=token,role=user.role,name=user.name,id=user.id)

@router.post('/signup',status_code=201)
def signup(data:Credentials,db:DB):
    db.execute(text('SELECT pg_advisory_xact_lock(3789921)'))
    if db.scalar(select(User.id).where(User.name==data.name)):
        raise HTTPException(409,'账号已存在')
    role='buyer' if db.scalar(select(User.id).limit(1)) else 'admin'
    user=User(name=data.name,role=role,password_hash=hasher.hash(data.password))
    db.add(user)
    db.flush()
    return ticket(db,user)

@router.post('/login')
def login(data:Credentials,db:DB):
    user=db.scalar(select(User).where(User.name==data.name))
    if not user or not hasher.verify(data.password,user.password_hash):
        raise HTTPException(401,'账号或密码错误')
    return ticket(db,user)

@router.post('/logout')
def logout(db:DB,user:Actor,authorization:Annotated[str,Header()]):
    db.execute(delete(Login).where(Login.digest==digest(authorization[7:])))
    return {'ok':True}
