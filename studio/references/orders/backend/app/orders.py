"""Lock SKUs in a stable order and commit the order and stock changes together."""
import hashlib
import json
from datetime import datetime,timezone
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import BigInteger,ForeignKey,UniqueConstraint,select,text
from sqlalchemy.orm import Mapped,mapped_column
from .db import Base
from .identity import User,Actor,DB
from .catalog import Product,Stock

router=APIRouter()
class Order(Base):
    __tablename__='orders'
    __table_args__=(UniqueConstraint('user_id','request_id'),)
    id:Mapped[int]=mapped_column(primary_key=True)
    user_id:Mapped[int]=mapped_column(ForeignKey('accounts.id'),index=True)
    request_id:Mapped[str]
    fingerprint:Mapped[str]
    status:Mapped[str]=mapped_column(default='placed')
    amount:Mapped[int]=mapped_column(BigInteger)
    created_at:Mapped[datetime]=mapped_column(default=lambda:datetime.now(timezone.utc).replace(tzinfo=None))

class Line(Base):
    __tablename__='order_lines'
    order_id:Mapped[int]=mapped_column(ForeignKey('orders.id'),primary_key=True)
    product_id:Mapped[int]=mapped_column(ForeignKey('products.id'),primary_key=True)
    title:Mapped[str]
    quantity:Mapped[int]
    price:Mapped[int]

class Item(BaseModel):
    model_config=ConfigDict(extra='forbid')
    product_id:int=Field(gt=0,strict=True)
    quantity:int=Field(gt=0,le=10000,strict=True)
class Checkout(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:str=Field(min_length=8,max_length=80)
    items:list[Item]=Field(min_length=1,max_length=60)

def detail(db,order):
    rows=db.scalars(select(Line).where(Line.order_id==order.id).order_by(Line.product_id))
    return dict(id=order.id,user=db.get(User,order.user_id).name,status=order.status,amount=order.amount,created=order.created_at.isoformat()+'Z',
        items=[dict(title=i.title,product_id=i.product_id,quantity=i.quantity,price=i.price) for i in rows])

@router.get('/orders')
def orders(db:DB,user:Actor):
    q=select(Order).order_by(Order.id.desc()).limit(200)
    if user.role!='admin':q=q.where(Order.user_id==user.id)
    return [detail(db,o) for o in db.scalars(q)]

@router.post('/orders')
def place(data:Checkout,db:DB,user:Actor):
    counts={}
    for line in data.items:
        counts[line.product_id]=counts.get(line.product_id,0)+line.quantity
    fp=hashlib.sha256(json.dumps(counts,sort_keys=True).encode()).hexdigest()
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),{'key':str(user.id)+'/'+data.request_id})
    existing=db.scalar(select(Order).where(Order.user_id==user.id,Order.request_id==data.request_id))
    if existing:
        if existing.fingerprint!=fp:raise HTTPException(409,'重复请求的内容不同')
        return detail(db,existing)
    order=Order(user_id=user.id,amount=0,request_id=data.request_id,fingerprint=fp)
    db.add(order)
    db.flush()
    for pid,qty in sorted(counts.items()):
        item=db.get(Product,pid,with_for_update=True)
        if not item or not item.active:raise HTTPException(409,'商品不可用')
        stock=db.get(Stock,pid,with_for_update=True)
        if stock.units<qty:raise HTTPException(409,f'{item.title} 库存不足')
        stock.units-=qty
        stock.revision+=1
        order.amount+=item.price*qty
        db.add(Line(order_id=order.id,product_id=pid,quantity=qty,title=item.title,price=item.price))
    db.flush()
    return detail(db,order)

@router.post('/orders/{oid}/cancel')
def cancel(oid:int,db:DB,user:Actor):
    order=db.get(Order,oid,with_for_update=True)
    if not order or (order.user_id!=user.id and user.role!='admin'):
        raise HTTPException(404,'未找到订单')
    if order.status=='placed':
        lines=db.scalars(select(Line).where(Line.order_id==oid).order_by(Line.product_id))
        for line in lines:
            stock=db.get(Stock,line.product_id,with_for_update=True)
            stock.units+=line.quantity
            stock.revision+=1
        order.status='cancelled'
    return detail(db,order)
