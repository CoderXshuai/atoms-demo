from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select
from sqlalchemy.orm import Mapped,mapped_column
from .db import Base,transaction

router=APIRouter()
class Entry(Base):
    __tablename__="entries"
    id:Mapped[int]=mapped_column(primary_key=True)
    title:Mapped[str]
    done:Mapped[bool]
    notes:Mapped[str]

class Edit(BaseModel):
    title:str=Field(min_length=1,max_length=180)
    done:bool=False
    notes:str=Field(default="",max_length=1600)

@router.get("/entries")
def read(db=Depends(transaction,scope="function")):
    return db.scalars(select(Entry).order_by(Entry.id)).all()

@router.post("/entries")
def add(body:Edit,db=Depends(transaction,scope="function")):
    entry=Entry(**body.model_dump())
    db.add(entry)
    db.flush()
    return entry

@router.put("/entries/{pk}")
def edit(pk:int,body:Edit,db=Depends(transaction,scope="function")):
    entry=db.get(Entry,pk,with_for_update=True)
    if not entry:raise HTTPException(404)
    for key,value in body.model_dump().items():setattr(entry,key,value)
    db.flush()
    return entry

@router.delete("/entries/{pk}")
def delete(pk:int,db=Depends(transaction,scope="function")):
    entry=db.get(Entry,pk,with_for_update=True)
    if not entry:raise HTTPException(404)
    db.delete(entry)
    return {"ok":True}
