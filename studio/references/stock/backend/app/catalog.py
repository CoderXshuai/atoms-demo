from fastapi import APIRouter,HTTPException,status
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import CheckConstraint,ForeignKey,select
from sqlalchemy.orm import Mapped,mapped_column
from .db import Base
from .identity import Actor,Admin,DB

router=APIRouter()
class Product(Base):
    __tablename__='products'
    __table_args__=(CheckConstraint('price>0'),)
    id:Mapped[int]=mapped_column(primary_key=True)
    sku:Mapped[str]=mapped_column(unique=True)
    title:Mapped[str]
    price:Mapped[int]
    active:Mapped[bool]=mapped_column(default=True)

class Stock(Base):
    __tablename__='inventory'
    __table_args__=(CheckConstraint('units>=0'),)
    product_id:Mapped[int]=mapped_column(ForeignKey('products.id'),primary_key=True)
    units:Mapped[int]
    revision:Mapped[int]=mapped_column(default=1)

class NewProduct(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True,extra='forbid')
    title:str=Field(min_length=1,max_length=70)
    sku:str=Field(min_length=1,max_length=30)
    price:int=Field(ge=1,le=100000000,strict=True)
    units:int=Field(ge=0,le=1000000,strict=True)

class Update(NewProduct):
    revision:int
    active:bool

def show(item,stock):
    return dict(id=item.id,sku=item.sku,title=item.title,price=item.price,active=item.active,units=stock.units,revision=stock.revision)

def reserve_sku(db,sku,skip=None):
    from sqlalchemy import text
    db.execute(text("select pg_advisory_xact_lock(hashtext(:sku))"),{'sku':sku})
    if db.scalar(select(Product.id).where(Product.sku==sku,Product.id!=skip)):
        raise HTTPException(409,'商品编码已存在')

@router.get('/products')
def products(db:DB,user:Actor):
    q=select(Product,Stock).join(Stock).order_by(Product.id)
    if user.role!='admin':q=q.where(Product.active)
    return [show(p,s) for p,s in db.execute(q)]

@router.post('/products',status_code=status.HTTP_201_CREATED)
def add(data:NewProduct,db:DB,user:Admin):
    reserve_sku(db,data.sku)
    item=Product(title=data.title,price=data.price,sku=data.sku)
    db.add(item)
    db.flush()
    stock=Stock(product_id=item.id,units=data.units)
    db.add(stock)
    db.flush()
    return show(item,stock)

@router.put('/products/{pid}')
def edit(pid:int,data:Update,db:DB,user:Admin):
    item=db.get(Product,pid,with_for_update=True)
    if not item:raise HTTPException(404,'未找到商品')
    stock=db.get(Stock,pid,with_for_update=True)
    if stock.revision!=data.revision:raise HTTPException(409,'库存已变化，请刷新后重新编辑')
    reserve_sku(db,data.sku,pid)
    item.title,item.sku,item.price,item.active=data.title,data.sku,data.price,data.active
    stock.units=data.units
    stock.revision+=1
    return show(item,stock)

@router.delete('/products/{pid}')
def archive(pid:int,db:DB,user:Admin):
    item=db.get(Product,pid,with_for_update=True)
    if not item:raise HTTPException(404,'未找到商品')
    item.active=False
    db.get(Stock,pid,with_for_update=True).revision+=1
    return {'ok':True}
