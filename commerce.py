"""Trusted commerce domain. Every mutation is transactional and user-scoped."""
import os, json, sqlite3, secrets, hashlib, hmac, time, math, re
from pathlib import Path
from contextlib import contextmanager
from typing import Literal
from pydantic import BaseModel, Field, field_validator

ROOT=Path(__file__).parent
DATA=ROOT/'data'/'twiggy_genie_v1'
RESTAURANTS={r['id']:r for r in json.loads((DATA/'restaurants.json').read_text())}
DISHES={d['id']:d for d in json.loads((DATA/'dishes.json').read_text())}
CENTERS={'Bengaluru':(12.9716,77.5946),'Mumbai':(19.076,72.8777),'Delhi':(28.6139,77.209),'Hyderabad':(17.385,78.4867),'Chennai':(13.0827,80.2707),'Pune':(18.5204,73.8567)}
ALLERGENS={'dairy','egg','gluten','peanut','shellfish','soy','tree_nut'}
DIETS={'veg','jain','eggetarian','nonveg'}
ALIASES={'peanuts':'peanut','milk':'dairy','eggs':'egg','tree nuts':'tree_nut','tree nut':'tree_nut','nuts':'tree_nut','wheat':'gluten','prawn':'shellfish','prawns':'shellfish','shrimp':'shellfish','soya':'soy'}
DB=os.getenv('DB_PATH',str(ROOT/'twiggy.sqlite3'))
class Rule(Exception): pass
def digest(v): return hashlib.sha256(v.encode()).hexdigest()
def norm(a): return ALIASES.get(a.strip().lower(),a.strip().lower().replace(' ','_'))
def now(): return int(time.time())
class Profile(BaseModel):
    diet: Literal['veg','jain','eggetarian','nonveg']='veg'
    allergens:list[str]=Field(default_factory=list,max_length=20)
    city:str='Bengaluru'
    budget:int=Field(default=500,ge=1,le=100000)
    address:str=Field(default='',max_length=240)
    lat:float|None=Field(default=None,ge=-90,le=90)
    lng:float|None=Field(default=None,ge=-180,le=180)
    @field_validator('city')
    @classmethod
    def city_valid(cls,v):
        for c in CENTERS:
            if c.lower()==v.lower(): return c
        raise ValueError('Unsupported city')
    @field_validator('allergens')
    @classmethod
    def allergy_valid(cls,v):
        result=set()
        for a in v:
            if a.strip().lower()=='nuts': result.update(['peanut','tree_nut'])
            else: result.add(norm(a))
        if not result<=ALLERGENS: raise ValueError('Unknown allergen')
        return sorted(result)
    def complete(self):
        p=self.model_dump()
        if p['lat'] is None or p['lng'] is None: p['lat'],p['lng']=CENTERS[p['city']]
        if not p['address']:p['address']='City-centre demo address, '+p['city']
        return p
@contextmanager
def tx():
    c=sqlite3.connect(DB,timeout=15);c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON'); c.execute('BEGIN IMMEDIATE')
    try:yield c;c.commit()
    except BaseException:c.rollback();raise
    finally:c.close()
def init():
    with tx() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,profile TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS carts(uid TEXT NOT NULL REFERENCES users(id),dish TEXT NOT NULL,quantity INTEGER NOT NULL CHECK(quantity>0),PRIMARY KEY(uid,dish));
        CREATE TABLE IF NOT EXISTS confirmations(hash TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),snapshot TEXT NOT NULL,expires INTEGER NOT NULL,extra INTEGER NOT NULL,used INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),payload TEXT NOT NULL,created INTEGER NOT NULL,cancelled INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS sessions(uid TEXT PRIMARY KEY REFERENCES users(id),state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS high_challenges(uid TEXT PRIMARY KEY REFERENCES users(id),snapshot TEXT NOT NULL,expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS group_invites(hash TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),expires INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS orders_user ON orders(uid,created);
        """)
def issue(c,uid):
    token=secrets.token_urlsafe(32); c.execute('INSERT INTO tokens VALUES(?,?,?)',(digest(token),uid,now()+86400*7));return token
def password_hash(password,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex()
def create_user(profile,email=None,password=None):
    uid=secrets.token_urlsafe(16)
    with tx() as c:
        try:c.execute('INSERT INTO users VALUES(?,?,?,?)',(uid,email.lower().strip() if email else None,password_hash(password) if password else None,json.dumps(profile.complete())))
        except sqlite3.IntegrityError:raise Rule('Email already registered')
        return issue(c,uid)
def login(email,password):
    with tx() as c:
        r=c.execute('SELECT * FROM users WHERE email=?',(email.lower().strip(),)).fetchone()
        if not r or not r['password'] or not hmac.compare_digest(password_hash(password,r['password'].split(':')[0]),r['password']):raise Rule('Invalid credentials')
        return issue(c,r['id'])
def identity(token):
    if not token:return None
    with tx() as c:
        r=c.execute('SELECT uid FROM tokens WHERE hash=? AND expires>?',(digest(token),now())).fetchone()
        return r['uid'] if r else None
def profile(c,uid):
    r=c.execute('SELECT profile FROM users WHERE id=?',(uid,)).fetchone()
    if not r:raise Rule('Unknown user')
    return json.loads(r[0])
def get_profile(uid):
    with tx() as c:return profile(c,uid)
def invalidate(c,uid):
    c.execute('UPDATE confirmations SET used=1 WHERE uid=? AND used=0',(uid,))
    c.execute('DELETE FROM high_challenges WHERE uid=?',(uid,))
def update_profile(uid,p):
    with tx() as c:
        c.execute('UPDATE users SET profile=? WHERE id=?',(json.dumps(p.complete()),uid))
        invalidate(c,uid)
        c.execute('DELETE FROM carts WHERE uid=?',(uid,))
        c.execute('DELETE FROM sessions WHERE uid=?',(uid,))
        c.execute('DELETE FROM group_invites WHERE uid=?',(uid,))
    return p.complete()
def permitted(d,p):
    return ((p['diet']=='nonveg') or (p['diet']=='veg' and d['veg_type']=='veg') or (p['diet']=='jain' and d['veg_type']=='veg' and d['jain_friendly']) or (p['diet']=='eggetarian' and d['veg_type'] in ('veg','egg'))) and not set(d['allergens']).intersection(p['allergens'])
def eta(d,r,p):
    a,b=map(math.radians,[p['lat'],r['lat']]); dl=math.radians(r['lng']-p['lng'])
    dist=6371*2*math.asin(min(1,math.sqrt(math.sin((a-b)/2)**2+math.cos(a)*math.cos(b)*math.sin(dl/2)**2)))
    return d['prep_minutes']+math.ceil(dist/25*60)+3
def safe_rest(r):return {k:v for k,v in r.items() if k!='description'}
def dish_view(d,p):return {**d,'delivery_eta':eta(d,RESTAURANTS[d['restaurant_id']],p),'restaurant_name':RESTAURANTS[d['restaurant_id']]['name']}
def match_dish(d,f,p):
    r=RESTAURANTS[d['restaurant_id']]
    if not r['is_open'] or r['city']!=p['city'] or not permitted(d,p):return False
    if f.get('cuisine') and f['cuisine'].lower() not in r['cuisine'].lower():return False
    if f.get('restaurant_id') and r['id']!=f['restaurant_id']:return False
    if f.get('restaurant_name') and f['restaurant_name'].lower() not in r['name'].lower():return False
    if f.get('query') and not any(all(word in field.lower() for word in f['query'].lower().split()) for field in (d['name'],r['name'],r['cuisine'])):return False
    if f.get('max_price') is not None and d['price']>f['max_price']:return False
    if f.get('min_rating') is not None and r['rating']<f['min_rating']:return False
    if f.get('max_eta') is not None and eta(d,r,p)>f['max_eta']:return False
    if f.get('min_spice') is not None and d['spice_level']<f['min_spice']:return False
    if f.get('max_spice') is not None and d['spice_level']>f['max_spice']:return False
    if f.get('veg') is True and d['veg_type']!='veg':return False
    if f.get('veg_type') and d['veg_type']!=f['veg_type']:return False
    if f.get('jain_friendly') and not d['jain_friendly']:return False
    if set(map(norm,f.get('exclude_allergens') or [])).intersection(d['allergens']):return False
    return True
def search(uid,**filters):
    p=get_profile(uid)
    if filters.get('city') and filters['city'].lower()!=p['city'].lower():return {'restaurants':[],'message':'Search city must match delivery profile'}
    # One candidate per restaurant is not enough: return several real dishes.
    ds=sorted((dish_view(d,p) for d in DISHES.values() if match_dish(d,filters,p)),key=lambda d:(-d['rating'],d['delivery_eta'],d['price'],d['id']))
    grouped={}
    for d in ds:
        grouped.setdefault(d['restaurant_id'],[]).append(d)
    rs=[{**safe_rest(RESTAURANTS[k]),'delivery_eta':min(d['delivery_eta'] for d in v),'matching_dishes':v[:8]} for k,v in grouped.items()]
    return {'restaurants':rs[:min(30,filters.get('limit') or 20)],'total_matches':len(ds)}
def menu(uid,restaurant_id,**filters):
    p=get_profile(uid);r=RESTAURANTS.get(restaurant_id)
    if not r:raise Rule('Restaurant not found')
    if r['city']!=p['city']:raise Rule('Restaurant is outside delivery city')
    ds=[dish_view(d,p) for d in DISHES.values() if d['restaurant_id']==restaurant_id and match_dish(d,{**filters,'restaurant_id':restaurant_id},p)]
    return {'restaurant':safe_rest(r),'dishes':ds}
def cart(c,uid):
    p=profile(c,uid); items=[]
    for row in c.execute('SELECT dish,quantity FROM carts WHERE uid=? ORDER BY dish',(uid,)):
        d=dish_view(DISHES[row['dish']],p)
        items.append({**d,'dish_id':d['id'],'quantity':row['quantity'],'line_total':d['price']*row['quantity']})
    return {'items':items,'total':sum(d['line_total'] for d in items),'currency':'INR','eta_minutes':max((d['delivery_eta'] for d in items),default=0),'address':p['address'],'budget':p['budget']}
def validate_cart(c,uid):
    p=profile(c,uid);v=cart(c,uid)
    if not v['items']:raise Rule('Cart is empty')
    for d in v['items']:
        r=RESTAURANTS[d['restaurant_id']]
        if not r['is_open'] or r['city']!=p['city']:raise Rule('Restaurant closed or outside delivery city')
        if not permitted(d,p):raise Rule('Diet or allergen restriction')
    if v['total']>p['budget']:raise Rule(f"Cart total ₹{v['total']} exceeds profile budget ₹{p['budget']}. Update budget explicitly in profile.")
    return v
def view(uid):
    with tx() as c:return cart(c,uid)
def mutate(uid,dish_id,quantity=1,operation='add',replace_dish_id=None,invite=None):
    if isinstance(quantity,bool) or not 0<=quantity<=100:raise Rule('Quantity out of range')
    with tx() as c:
        if invite:
            row=c.execute('SELECT uid FROM group_invites WHERE hash=? AND expires>?',(digest(invite),now())).fetchone()
            if not row or row['uid']!=uid or operation!='add':raise Rule('Group invite expired or revoked')
        if operation=='clear':
            c.execute('DELETE FROM carts WHERE uid=?',(uid,));invalidate(c,uid);return cart(c,uid)
        d=DISHES.get(dish_id); p=profile(c,uid)
        if not d:raise Rule('Unknown dish')
        if operation=='remove' or quantity==0:
            c.execute('DELETE FROM carts WHERE uid=? AND dish=?',(uid,dish_id));invalidate(c,uid);return cart(c,uid)
        r=RESTAURANTS[d['restaurant_id']]
        if not r['is_open'] or r['city']!=p['city']:raise Rule('Restaurant closed or not in delivery city')
        if not permitted(d,p):raise Rule('Blocked: diet or allergen restriction')
        if operation=='replace':
            if not replace_dish_id:raise Rule('Replacement requires old dish id')
            c.execute('DELETE FROM carts WHERE uid=? AND dish=?',(uid,replace_dish_id))
        row=c.execute('SELECT quantity FROM carts WHERE uid=? AND dish=?',(uid,dish_id)).fetchone()
        q=quantity+row[0] if operation=='add' and row else quantity
        if q>100:raise Rule('Quantity exceeds 100')
        c.execute('INSERT INTO carts VALUES(?,?,?) ON CONFLICT(uid,dish) DO UPDATE SET quantity=excluded.quantity',(uid,dish_id,q))
        v=validate_cart(c,uid);invalidate(c,uid);return v
def snapshot(v,p):return digest(json.dumps({'cart':v,'profile':p},sort_keys=True))
def preview(uid,high_value_ack=False):
    with tx() as c:
        v=validate_cart(c,uid)
        if v['total']>2000:
            snap=snapshot(v,profile(c,uid))
            if not high_value_ack:
                invalidate(c,uid)
                c.execute('INSERT INTO high_challenges VALUES(?,?,?)',(uid,snap,now()+300))
                return {**v,'confirmation_id':None,'requires_high_value_confirmation':True,'message':'Total exceeds ₹2,000. Ask user to explicitly approve high value, then preview again.'}
            challenge=c.execute('SELECT * FROM high_challenges WHERE uid=?',(uid,)).fetchone()
            if not challenge or challenge['expires']<=now() or challenge['snapshot']!=snap:raise Rule('High-value approval requires a preceding unexpired high-value preview')
        invalidate(c,uid)
        token=secrets.token_urlsafe(32);expires=now()+300
        c.execute('INSERT INTO confirmations VALUES(?,?,?,?,?,0)',(digest(token),uid,snapshot(v,profile(c,uid)),expires,int(high_value_ack)))
        return {**v,'confirmation_id':token,'expires_at':expires,'requires_high_value_confirmation':False,'message':'Show full preview and obtain explicit yes before place_order.'}
def place(uid,confirmation_id):
    with tx() as c:
        row=c.execute('SELECT * FROM confirmations WHERE hash=? AND uid=?',(digest(confirmation_id),uid)).fetchone()
        if not row or row['used'] or row['expires']<=now():raise Rule('Invalid, expired or already used confirmation')
        v=validate_cart(c,uid)
        if row['snapshot']!=snapshot(v,profile(c,uid)):raise Rule('Cart or profile changed; preview again')
        if v['total']>2000 and not row['extra']:raise Rule('High value confirmation required')
        oid='TG-'+secrets.token_hex(6).upper()
        c.execute('INSERT INTO orders VALUES(?,?,?,?,0)',(oid,uid,json.dumps(v),now()))
        invalidate(c,uid);c.execute('DELETE FROM carts WHERE uid=?',(uid,))
        return {'order_id':oid,'status':'PLACED',**v}
STATUSES=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED']
def order_payload(r):
    status='CANCELLED' if r['cancelled'] else STATUSES[min(4,max(0,(now()-r['created'])//12))]
    return {'order_id':r['id'],'status':status,'created_at':r['created'],**json.loads(r['payload'])}
def track(uid,order_id):
    with tx() as c:
        r=c.execute('SELECT * FROM orders WHERE uid=? AND id=?',(uid,order_id)).fetchone()
        if not r:raise Rule('Order not found')
        return order_payload(r)
def cancel(uid,order_id):
    with tx() as c:
        r=c.execute('SELECT * FROM orders WHERE uid=? AND id=?',(uid,order_id)).fetchone()
        if not r:raise Rule('Order not found')
        if order_payload(r)['status'] not in ('PLACED','ACCEPTED','PREPARING'):raise Rule('Order cannot be cancelled at this stage')
        c.execute('UPDATE orders SET cancelled=1 WHERE uid=? AND id=?',(uid,order_id));return {**order_payload(r),'status':'CANCELLED'}
def history(uid):
    with tx() as c:return [order_payload(r) for r in c.execute('SELECT * FROM orders WHERE uid=? ORDER BY created DESC LIMIT 20',(uid,))]
def state(uid):
    with tx() as c:
        r=c.execute('SELECT state FROM sessions WHERE uid=?',(uid,)).fetchone();return json.loads(r[0]) if r else {}
def save_state(uid,s):
    with tx() as c:c.execute('INSERT INTO sessions VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET state=excluded.state',(uid,json.dumps(s)))

def revoke_token(token):
    with tx() as c:c.execute('DELETE FROM tokens WHERE hash=?',(digest(token),))
def create_group_invite(uid):
    with tx() as c:
        c.execute('DELETE FROM group_invites WHERE uid=?',(uid,))
        token=secrets.token_urlsafe(32);expires=now()+3600
        c.execute('INSERT INTO group_invites VALUES(?,?,?)',(digest(token),uid,expires))
        return {'invite':token,'expires_at':expires}
def revoke_group(uid):
    with tx() as c:c.execute('DELETE FROM group_invites WHERE uid=?',(uid,))
def group_owner(invite):
    with tx() as c:
        row=c.execute('SELECT uid FROM group_invites WHERE hash=? AND expires>?',(digest(invite),now())).fetchone()
        if not row:raise Rule('Group invite expired or revoked')
        return row['uid']
def group_menu(invite,query=None):
    uid=group_owner(invite)
    p=get_profile(uid)
    result=search(uid,query=query,max_price=p['budget'],limit=30)
    dishes=[{k:d[k] for k in ('id','name','restaurant_name','price','veg_type','allergens','spice_level')} for r in result['restaurants'] for d in r['matching_dishes']]
    return {'dishes':dishes[:100]}
def group_add(invite,dish_id,quantity):
    uid=group_owner(invite)
    mutate(uid,dish_id,quantity,'add',invite=invite)
    return {'added':True,'dish_id':dish_id,'quantity':quantity}
