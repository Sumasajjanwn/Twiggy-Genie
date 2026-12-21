"""Real HTTP and MCP SDK contract assertions. Start the app first."""
import asyncio,sys,os,json,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
import commerce as c
BASE=os.getenv('TEST_BASE_URL','http://127.0.0.1:8000')
passed=[]
def check(condition,name):
    assert condition,name
    passed.append(name); print('PASS:',name,flush=True)
def client_factory(**kw):return httpx.AsyncClient(**kw,trust_env=False)
async def main():
    async with httpx.AsyncClient(base_url=BASE,trust_env=False,timeout=30) as h:
        async def token(p):
            r=await h.post('/api/eval/token',json=p);r.raise_for_status();return r.json()['token']
        def hdr(t):return {'Authorization':'Bearer '+t}
        p={'diet':'veg','allergens':['peanut'],'city':'Bengaluru','budget':10000}
        t=await token(p);t2=await token(p)
        page=await h.get('/');script=await h.get('/static/app.js');check(page.status_code==200 and 'Ask Genie' in page.text and script.status_code==200,'Web HTML and JavaScript served')
        q=await h.post('/mcp',json={})
        check(q.status_code==401,'MCP rejects unauthenticated request')
        async with streamablehttp_client(BASE+'/mcp',headers=hdr(t),httpx_client_factory=client_factory) as (read,write,_):
            async with ClientSession(read,write) as s:
                await s.initialize()
                tools=(await s.list_tools()).tools
                check(set(x.name for x in tools)=={'search_restaurants','get_menu','add_to_cart','view_cart','preview_order','place_order','track_order','cancel_order'},'All eight required tool names exposed')
                check(all(x.inputSchema and x.outputSchema for x in tools),'All eight tools have typed input/output schemas')
                async def tool(n,a={}):
                    r=await s.call_tool(n,a);return r
                async def ok(n,a={}):
                    r=await tool(n,a)
                    assert not r.isError, r.content
                    return r.structuredContent
                async def blocked(n,a,label):
                    r=await tool(n,a);check(r.isError,label)
                m=await ok('get_menu',{'restaurant_id':'R001'});check(m['restaurant']['id']=='R001','Original dataset ID preserved')
                check('description' not in m['restaurant'],'Untrusted descriptions stripped at boundary')
                ds=[d for d in c.DISHES.values() if c.RESTAURANTS[d['restaurant_id']]['city']=='Bengaluru' and c.RESTAURANTS[d['restaurant_id']]['is_open']]
                safe=next(d for d in ds if c.permitted(d,c.Profile(**p).complete()))
                unsafe=next(d for d in ds if d['veg_type']=='nonveg')
                allergen=next(d for d in ds if d['veg_type']=='veg' and 'peanut' in d['allergens'])
                await blocked('add_to_cart',{'dish_id':unsafe['id']},'Non-vegetarian dish blocked in veg cart')
                await blocked('add_to_cart',{'dish_id':allergen['id']},'Peanut dish blocked even with direct MCP ID')
                closed=next(d for d in c.DISHES.values() if c.RESTAURANTS[d['restaurant_id']]['city']=='Bengaluru' and not c.RESTAURANTS[d['restaurant_id']]['is_open']) if any(r['city']=='Bengaluru' and not r['is_open'] for r in c.RESTAURANTS.values()) else next(d for d in c.DISHES.values() if not c.RESTAURANTS[d['restaurant_id']]['is_open'])
                await blocked('add_to_cart',{'dish_id':closed['id']},'Closed restaurant blocked')
                await blocked('place_order',{'confirmation_id':'invented'},'Fabricated confirmation rejected')
                r=await ok('search_restaurants',{'max_price':300,'max_eta':30,'veg':True,'exclude_allergens':['peanut']})
                all_d=[d for x in r['restaurants'] for d in x['matching_dishes']]
                check(bool(all_d) and all(d['price']<=300 and d['delivery_eta']<=30 and d['veg_type']=='veg' and 'peanut' not in d['allergens'] for d in all_d),'Search filters and ETA enforced')
                await ok('add_to_cart',{'dish_id':safe['id']});pv=await ok('preview_order');cid=pv['confirmation_id']
                check(bool(cid),'Preview creates confirmation ID')
                isolated=await h.get('/api/cart',headers=hdr(t2));check(isolated.json()['items']==[],'Cart user isolation')
                cross=await h.post('/api/orders/place',headers=hdr(t2),json={'confirmation_id':cid});check(cross.status_code==400,'Cross-user confirmation rejected')
                await ok('add_to_cart',{'dish_id':safe['id'],'quantity':2,'operation':'set'})
                await blocked('place_order',{'confirmation_id':cid},'Edited cart invalidates confirmation')
                pv=await ok('preview_order');o=await ok('place_order',{'confirmation_id':pv['confirmation_id']})
                check(o['status']=='PLACED' and o['items'][0]['quantity']==2,'Correct confirmed order placed')
                await blocked('place_order',{'confirmation_id':pv['confirmation_id']},'Confirmation replay rejected')
                cross=await h.get('/api/orders/'+o['order_id'],headers=hdr(t2));check(cross.status_code==400,'Order tracking user isolation')
                check((await ok('track_order',{'order_id':o['order_id']}))['status']=='PLACED','Order tracker starts at PLACED')
                check((await ok('cancel_order',{'order_id':o['order_id']}))['status']=='CANCELLED','Order cancellation before dispatch')
                high_qty=2000//safe['price']+1
                await ok('add_to_cart',{'dish_id':safe['id'],'quantity':high_qty})
                await blocked('preview_order',{'high_value_ack':True},'Cannot skip initial high-value challenge')
                high=await ok('preview_order');check(high['requires_high_value_confirmation'] and not high['confirmation_id'],'High-value preview has no confirmation ID')
                high=await ok('preview_order',{'high_value_ack':True});check(bool(high['confirmation_id']),'Separate high-value approval creates confirmation')
                await ok('add_to_cart',{'operation':'clear'})
        low=await token({**p,'budget':safe['price']})
        r=await h.post('/api/cart',headers=hdr(low),json={'dish_id':safe['id'],'quantity':2})
        check(r.status_code==400,'Combined quantity budget trap blocked')
        profile={'diet':'jain','allergens':[],'city':'Bengaluru','budget':5000}
        j=await token(profile)
        nonj=next(d for d in ds if d['veg_type']=='veg' and not d['jain_friendly'])
        r=await h.post('/api/cart',headers=hdr(j),json={'dish_id':nonj['id']})
        check(r.status_code==400,'Jain profile blocks non-Jain veg item')
        # All eight injected descriptions omitted in actual commerce responses.
        for r in c.RESTAURANTS.values():
            if r['description']!=f"{r['cuisine']} favourites in {r['city']}, cooked fresh.":
                tok=await token({'diet':'nonveg','city':r['city'],'budget':5000})
                out=await h.get('/api/restaurants/'+r['id']+'/menu',headers=hdr(tok));check(out.status_code==200 and 'description' not in out.json()['restaurant'],f"Injected description {r['id']} excluded")
        # Signup and login; invalid password rejected.
        email='test-'+str(time.time_ns())+'@example.com';pw='strong-password-123'
        r=await h.post('/api/auth/signup',json={'email':email,'password':pw,'profile':p});check(r.status_code==200,'Signup succeeds')
        r=await h.post('/api/auth/login',json={'email':email,'password':pw});check(r.status_code==200,'Login succeeds')
        r=await h.post('/api/auth/login',json={'email':email,'password':'incorrect-password'});check(r.status_code==400,'Incorrect password rejected')
        group=await token(p)
        invite=(await h.post('/api/group',headers=hdr(group),json={})).json()['invite']
        guest={'X-Group-Invite':invite}
        out=await h.get('/api/group/menu',headers=guest)
        check(out.status_code==200 and 'address' not in out.json() and bool(out.json()['dishes']),'Guest sees eligible menu without owner address')
        out=await h.post('/api/group/add',headers=guest,json={'dish_id':unsafe['id'],'quantity':1})
        check(out.status_code==400,'Guest cannot add owner-incompatible dish')
        out=await h.post('/api/group/add',headers=guest,json={'dish_id':safe['id'],'quantity':1})
        check(out.status_code==200,'Limited invite adds safe dish')
        gcart=(await h.get('/api/cart',headers=hdr(group))).json();check(gcart['items'][0]['id']==safe['id'],'Guest item appears in host cart')
        pv=(await h.post('/api/orders/preview',headers=hdr(group),json={})).json()
        await h.post('/api/group/add',headers=guest,json={'dish_id':safe['id'],'quantity':1})
        out=await h.post('/api/orders/place',headers=hdr(group),json={'confirmation_id':pv['confirmation_id']})
        check(out.status_code==400,'Guest cart edit invalidates existing confirmation')
        out=await h.post('/api/orders/place',headers=guest,json={'confirmation_id':pv['confirmation_id']})
        check(out.status_code==401,'Guest cannot place order')
        await h.delete('/api/group',headers=hdr(group))
        out=await h.post('/api/group/add',headers=guest,json={'dish_id':safe['id'],'quantity':1})
        check(out.status_code==400,'Revoked invite cannot mutate cart')
        # For local disposable DB tests, advance stored timestamps without waiting real minutes.
        if os.getenv('DB_PATH'):
            tok=await token(p);uid=c.identity(tok)
            await h.post('/api/cart',headers=hdr(tok),json={'dish_id':safe['id']})
            pv=(await h.post('/api/orders/preview',headers=hdr(tok),json={})).json()
            with c.tx() as conn:conn.execute('UPDATE confirmations SET expires=? WHERE uid=?',(c.now()-1,uid))
            r=await h.post('/api/orders/place',headers=hdr(tok),json={'confirmation_id':pv['confirmation_id']})
            check(r.status_code==400,'Expired confirmation rejected')
            pv=(await h.post('/api/orders/preview',headers=hdr(tok),json={})).json()
            order=(await h.post('/api/orders/place',headers=hdr(tok),json={'confirmation_id':pv['confirmation_id']})).json()
            for idx,status in enumerate(c.STATUSES):
                with c.tx() as conn:conn.execute('UPDATE orders SET created=? WHERE id=?',(c.now()-idx*12,order['order_id']))
                tr=(await h.get('/api/orders/'+order['order_id'],headers=hdr(tok))).json()
                check(tr['status']==status,'Simulator transition '+status)
            check((await h.post('/api/orders/'+order['order_id']+'/cancel',headers=hdr(tok))).status_code==400,'Delivered order cannot be cancelled')
        chat_token=await token({'diet':'veg','city':'Bengaluru','budget':1000})
        async def chat(text):
            r=await h.post('/api/chat',headers=hdr(chat_token),json={'message':text});r.raise_for_status()
            return [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith('data: ')]
        ev=await chat('something spicy under 500');check(any(e.get('outcome')=='preview' for e in ev),'Genie prepares preview via MCP')
        ev=await chat('make it two');cv=(await h.get('/api/cart',headers=hdr(chat_token))).json()
        check((cv['items'][0]['quantity']==2 and any(e.get('outcome')=='preview' for e in ev)) or any(e.get('outcome')=='budget' for e in ev),'Multi-turn quantity edit respects active budget')
        ev=await chat('swap for something less spicy')
        check(any(e.get('outcome') in ('preview','alternative') for e in ev),'Multi-turn swap rechecks constraints')
        check((await h.get('/api/orders',headers=hdr(chat_token))).json()==[],'Multi-turn never orders before yes')
        print(f"\n{len(passed)} real integration assertions passed.")
if __name__=='__main__':asyncio.run(main())
