from fastapi import APIRouter
from sqlalchemy import select,func
from .orders import Order,Line
from .identity import DB,Admin

router=APIRouter()

@router.get('/sales')
def sales(db:DB,user:Admin):
    count,total=db.execute(select(func.count(),func.coalesce(func.sum(Order.amount),0)).where(Order.status=='placed')).one()
    groups=db.execute(select(Line.product_id,func.max(Line.title),func.sum(Line.quantity),func.sum(Line.quantity*Line.price.cast(Order.amount.type))).join(Order).where(Order.status=='placed').group_by(Line.product_id).order_by(func.sum(Line.quantity).desc()))
    return {'count':count,'total':int(total),'products':[dict(product_id=k,title=name,units=int(n),amount=int(amount))for k,name,n,amount in groups]}
