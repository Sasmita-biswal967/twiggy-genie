import unittest
from app import commerce as c

class CommerceTests(unittest.TestCase):
 def setUp(self):
  c.TOKENS.clear(); c.CARTS.clear(); c.ORDERS.clear(); c.CONFIRMATIONS.clear()
  self.t=c.create_profile({'diet':'veg','allergens':['peanut'],'city':'Bengaluru','budget':500})
 def test_dataset_counts(self): self.assertEqual(len(c.RESTAURANTS),120); self.assertEqual(len(c.DISHES),3000)
 def test_exact_ids(self): self.assertIn('R001',c.RESTAURANTS); self.assertIn('D0001',c.DISHES)
 def test_allergen_rejection(self):
  unsafe=next(x for x in c.DISHES.values() if 'peanuts' in [c.norm(a) for a in x['allergens']] and x['veg_type']=='veg')
  with self.assertRaises(c.CommerceError): c.add_to_cart(self.t,unsafe['id'])
 def test_closed_restaurant_rejection(self):
  r=next(x for x in c.RESTAURANTS.values() if not x['is_open']); d=next(x for x in c.DISHES.values() if x['restaurant_id']==r['id'] and c.allowed(x,c.profile_for(self.t)))
  with self.assertRaises(c.CommerceError): c.add_to_cart(self.t,d['id'])
 def test_confirmation_required_and_one_time(self):
  d=next(x for x in c.DISHES.values() if c.allowed(x,c.profile_for(self.t)) and c.RESTAURANTS[x['restaurant_id']]['is_open'])
  c.add_to_cart(self.t,d['id']); preview=c.preview_order(self.t); order=c.place_order(self.t,preview['confirmation_id']); self.assertEqual(order['status'],'confirmed')
  with self.assertRaises(c.CommerceError): c.place_order(self.t,preview['confirmation_id'])
 def test_user_isolation(self):
  other=c.create_profile({'diet':'veg','city':'Bengaluru'}); self.assertTrue(c.view_cart(other)['empty'])

if __name__=='__main__': unittest.main()
