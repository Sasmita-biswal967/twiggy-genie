from pydantic import BaseModel, Field, EmailStr
from typing import Literal
class ProfileIn(BaseModel):
    diet: Literal['veg','jain','eggetarian','nonveg']='veg'
    allergens: list[str]=[]
    city: str='Bengaluru'
    budget: int=Field(default=500, ge=1, le=100000)
class SignupIn(BaseModel):
    email: str
    password: str=Field(min_length=8)
    name: str='Foodie'
    address: str=''
    city: str='Bengaluru'
    diet: Literal['veg','nonveg','jain','eggetarian']='veg'
    allergens: list[str]=[]
    budget: int=500
class LoginIn(BaseModel): email: str; password: str
class CartAddIn(BaseModel): dish_id: str; quantity: int=Field(default=1, ge=1, le=20)
class SearchIn(BaseModel):
    query: str=''
    city: str|None=None
    cuisine: str|None=None
    veg_only: bool=False
    max_price: float|None=None
    min_rating: float|None=None
    max_eta: int|None=None
    spice_level: int|None=None
class ChatIn(BaseModel): message: str; history: list[dict]=[]
