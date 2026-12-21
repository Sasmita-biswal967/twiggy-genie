from sqlalchemy import String, Integer, Float, Boolean, ForeignKey, DateTime, Text, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime, timezone
from .db import Base

def now(): return datetime.now(timezone.utc)
class User(Base):
    __tablename__='users'
    id: Mapped[int]=mapped_column(primary_key=True)
    email: Mapped[str|None]=mapped_column(String(255), unique=True, nullable=True)
    password_hash: Mapped[str|None]=mapped_column(String(255), nullable=True)
    name: Mapped[str]=mapped_column(String(120), default='Guest')
    address: Mapped[str]=mapped_column(String(500), default='')
    city: Mapped[str]=mapped_column(String(100), default='Bengaluru')
    diet: Mapped[str]=mapped_column(String(20), default='veg')
    allergens: Mapped[list]=mapped_column(JSON, default=list)
    budget: Mapped[int]=mapped_column(Integer, default=500)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True), default=now)
class Restaurant(Base):
    __tablename__='restaurants'
    id: Mapped[str]=mapped_column(String(80), primary_key=True)
    name: Mapped[str]=mapped_column(String(200), index=True)
    description: Mapped[str]=mapped_column(Text, default='')
    cuisine: Mapped[list]=mapped_column(JSON, default=list)
    city: Mapped[str]=mapped_column(String(100), index=True)
    address: Mapped[str]=mapped_column(String(500), default='')
    rating: Mapped[float]=mapped_column(Float, default=4.0)
    delivery_fee: Mapped[float]=mapped_column(Float, default=25)
    distance_km: Mapped[float]=mapped_column(Float, default=3)
    is_open: Mapped[bool]=mapped_column(Boolean, default=True)
    opening_hour: Mapped[int]=mapped_column(Integer, default=9)
    closing_hour: Mapped[int]=mapped_column(Integer, default=23)
    dishes: Mapped[list['Dish']] = relationship(back_populates='restaurant', cascade='all, delete-orphan')
class Dish(Base):
    __tablename__='dishes'
    id: Mapped[str]=mapped_column(String(80), primary_key=True)
    restaurant_id: Mapped[str]=mapped_column(ForeignKey('restaurants.id'), index=True)
    name: Mapped[str]=mapped_column(String(200), index=True)
    description: Mapped[str]=mapped_column(Text, default='')
    cuisine: Mapped[str]=mapped_column(String(100), default='')
    diet_type: Mapped[str]=mapped_column(String(20), default='veg')
    is_veg: Mapped[bool]=mapped_column(Boolean, default=True)
    jain_friendly: Mapped[bool]=mapped_column(Boolean, default=False)
    spice_level: Mapped[int]=mapped_column(Integer, default=1)
    allergens: Mapped[list]=mapped_column(JSON, default=list)
    price: Mapped[float]=mapped_column(Float)
    prep_time: Mapped[int]=mapped_column(Integer, default=15)
    rating: Mapped[float]=mapped_column(Float, default=4.0)
    available: Mapped[bool]=mapped_column(Boolean, default=True)
    restaurant: Mapped['Restaurant']=relationship(back_populates='dishes')
class CartItem(Base):
    __tablename__='cart_items'
    id: Mapped[int]=mapped_column(primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey('users.id'), index=True)
    dish_id: Mapped[str]=mapped_column(ForeignKey('dishes.id'))
    quantity: Mapped[int]=mapped_column(Integer, default=1)
    dish: Mapped[Dish]=relationship()
class Confirmation(Base):
    __tablename__='confirmations'
    id: Mapped[str]=mapped_column(String(80), primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey('users.id'), index=True)
    cart_snapshot: Mapped[list]=mapped_column(JSON)
    total: Mapped[float]=mapped_column(Float)
    expires_at: Mapped[datetime]=mapped_column(DateTime(timezone=True))
    used: Mapped[bool]=mapped_column(Boolean, default=False)
    high_value_prompted: Mapped[bool]=mapped_column(Boolean, default=False)
class Order(Base):
    __tablename__='orders'
    id: Mapped[str]=mapped_column(String(80), primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey('users.id'), index=True)
    status: Mapped[str]=mapped_column(String(30), default='PLACED')
    items: Mapped[list]=mapped_column(JSON)
    subtotal: Mapped[float]=mapped_column(Float)
    delivery_fee: Mapped[float]=mapped_column(Float)
    total: Mapped[float]=mapped_column(Float)
    delivery_address: Mapped[str]=mapped_column(String(500), default='')
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True), default=now)
