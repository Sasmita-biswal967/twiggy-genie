import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db import Base
from app.models import User, Restaurant, Dish
from app import commerce

@pytest.fixture
def db():
    engine=create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    session=sessionmaker(bind=engine)()
    yield session
    session.close(); engine.dispose()

@pytest.fixture
def catalog(db):
    user=User(city='Bengaluru',diet='veg',allergens=['peanuts'],budget=500)
    restaurant=Restaurant(id='r1',name='Demo',city='Bengaluru',cuisine=['South Indian'],is_open=True,distance_km=2,delivery_fee=20)
    db.add_all([user,restaurant]); db.flush()
    db.add_all([
      Dish(id='safe',restaurant_id='r1',name='Idli',price=80,is_veg=True,diet_type='veg',allergens=[],prep_time=10),
      Dish(id='allergen',restaurant_id='r1',name='Peanut chutney',price=30,is_veg=True,diet_type='veg',allergens=['peanuts']),
      Dish(id='meat',restaurant_id='r1',name='Chicken curry',price=180,is_veg=False,diet_type='nonveg',allergens=[]),
      Dish(id='jain',restaurant_id='r1',name='Jain dal',price=140,is_veg=True,diet_type='veg',jain_friendly=True,allergens=[]),
      Dish(id='expensive',restaurant_id='r1',name='Family feast',price=2100,is_veg=True,diet_type='veg',allergens=[]),
    ]); db.commit(); return user,restaurant

def test_allergen_and_diet_guards(db,catalog):
    user,_=catalog
    with pytest.raises(HTTPException): commerce.add_item(db,user,'allergen',1)
    with pytest.raises(HTTPException): commerce.add_item(db,user,'meat',1)
    assert commerce.add_item(db,user,'safe',1)['items'][0]['dish_id']=='safe'

def test_confirmation_is_user_bound_and_one_time(db,catalog):
    user,_=catalog; commerce.add_item(db,user,'safe',1); preview=commerce.preview(db,user)
    other=User(city='Bengaluru',diet='veg',allergens=[],budget=500); db.add(other); db.commit()
    with pytest.raises(HTTPException): commerce.place(db,other,preview['confirmation_id'])
    order=commerce.place(db,user,preview['confirmation_id']); assert order['status']=='PLACED'
    with pytest.raises(HTTPException): commerce.place(db,user,preview['confirmation_id'])

def test_high_value_requires_extra_confirmation(db,catalog):
    user,_=catalog; commerce.add_item(db,user,'expensive',1); preview=commerce.preview(db,user)
    assert preview['requires_extra_confirmation'] is True
    with pytest.raises(HTTPException) as exc: commerce.place(db,user,preview['confirmation_id'])
    assert exc.value.status_code==428
    assert commerce.place(db,user,preview['confirmation_id'],True)['status']=='PLACED'

def test_closed_restaurant_rejected(db,catalog):
    user,restaurant=catalog; restaurant.is_open=False; db.commit()
    with pytest.raises(HTTPException): commerce.add_item(db,user,'safe',1)

def test_eta_includes_prep_and_distance(db,catalog):
    user,restaurant=catalog; dish=db.get(Dish,'safe')
    assert commerce.eta(restaurant,dish)==21


def test_quantity_update_is_exact_and_zero_removes(db,catalog):
    user,_=catalog; commerce.add_item(db,user,'safe',1)
    updated=commerce.update_item(db,user,'safe',2)
    assert updated['items'][0]['quantity']==2
    removed=commerce.update_item(db,user,'safe',0)
    assert removed['items']==[]


def test_eggetarian_rejects_meat(db,catalog):
    user,_=catalog; user.diet='eggetarian'; db.commit()
    with pytest.raises(HTTPException): commerce.add_item(db,user,'meat',1)
