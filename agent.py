"""Genie: constrained language planner, remote MCP client, explicit consent state machine."""
import os,re,json,time,asyncio
from datetime import datetime, timezone, timedelta
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
import commerce as c

BASE_NAMES=sorted({d['name'].split(' (')[0].lower() for d in c.DISHES.values()},key=len,reverse=True)
CUISINES=sorted({r['cuisine'].lower() for r in c.RESTAURANTS.values()},key=len,reverse=True)
NUMBERS={'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,'ten':10,'ek':1,'do':2,'teen':3}
YES={'yes','yes please','confirm','confirm order','place order','go ahead','haan','ha','han','order it','yes confirm'}
HIGH_YES={'yes approve high value','approve high value','yes high value','approve','yes'}
def parse(text):
    t=text.lower().strip()
    f={}; qty=1
    if m:=re.search(r'(?:under|below|within|less than|budget(?: of)?|up to|upto|tak)\s*(?:₹|rs\.?\s*)?\s*(\d+)',t):f['total_limit']=int(m[1])
    elif m:=re.search(r'(\d+)\s*(?:rupees|rupaye)?\s*(?:ke andar|ke under|tak)',t):f['total_limit']=int(m[1])
    if m:=re.search(r'(\d+)\s*(?:min(?:ute)?s?|mins)\b',t):f['max_eta']=int(m[1])
    if 'less spicy' in t or 'mild' in t or 'not spicy' in t or 'light' in t: f['max_spice']=2
    elif any(x in t for x in ['spicy','teekha','tikha']):f['min_spice']=4
    if m:=re.search(r'(?:rating(?: above| at least)?|rated above)\s*(\d(?:\.\d)?)',t):f['min_rating']=float(m[1])
    elif 'high-rated' in t or 'highly rated' in t:f['min_rating']=4.2
    if 'vegetarian' in t or re.search(r'\bveg\b',t):f['veg']=True
    if 'jain' in t:f['jain_friendly']=True
    for allergen,aliases in {'peanut':['peanut','moongfali'],'dairy':['dairy','milk'],'gluten':['gluten','wheat'],'soy':['soy'],'egg':['egg','eggs'],'shellfish':['shellfish'],'tree_nut':['tree nut','tree_nut']}.items():
        if any(re.search(r'(?:no|without|avoid|allergic to|allergy to|bina)\s+(?:any\s+)?'+re.escape(a),t) or a+' free' in t or a+'-free' in t for a in aliases):f.setdefault('exclude_allergens',[]).append(allergen)
    for name in BASE_NAMES:
        if name in t:f['query']=name;break
    if 'chicken biryani' in t:f['query']='chicken biryani'
    if 'paneer biryani' in t:f['query']='paneer biryani'
    if 'paneer' in t and 'query' not in f and 'swap' not in t:f['query']='paneer'
    for cuisine in CUISINES:
        if cuisine in t and not f.get('query'):f['cuisine']=cuisine;break
    if 'dessert' in t or 'sweet' in t:f['cuisine']='Desserts'
    if any(tw in t for tw in ('what is good now','what’s good now',"what's good now",'suggest for now','recommend for now')):
        hour=datetime.now(timezone(timedelta(hours=5,minutes=30))).hour
        f['cuisine']='South Indian' if 5<=hour<11 else 'Healthy' if 11<=hour<16 else 'North Indian'
    for r in c.RESTAURANTS.values():
        if r['name'].lower() in t:f['restaurant_name']=r['name'];break
    # A named restaurant that isn't in the supplied catalogue must never be fabricated.
    if 'restaurant_name' not in f and (m:=re.search(r'(?:order from|from)\s+(.+?)(?:,|$)',t)):
        if len(m[1].split())>=2:f['restaurant_name']=m[1].strip()
    if m:=re.search(r'(?:for|make it|quantity|change to|set to)\s+(\d+|'+ '|'.join(NUMBERS)+r')\b',t):
        qty=int(m[1]) if m[1].isdigit() else NUMBERS[m[1]]
    elif m:=re.search(r'\b(\d+)\s+(?:paneer|chicken|veg|egg|biryani|dosa|idli|pizza|thali)',t):qty=int(m[1])
    if re.search(r'\b(?:double|make it two|do kar do)\b',t):qty=2
    action='search'
    if re.search(r'\b(make it|double|quantity|change to|set to|do kar do)\b',t):action='quantity'
    elif any(x in t for x in ('swap','replace','less spicy','instead')):action='swap'
    elif any(x in t for x in ('clear cart','empty cart','remove everything')):action='clear'
    elif 'remove' in t:action='remove'
    elif t in ('cart','view cart','show cart','preview','checkout'):action='preview'
    elif 'cancel' in t:action='cancel'
    elif 'track' in t or 'where is my order' in t:action='track'
    elif 'usual' in t or 'last order' in t or 'order again' in t:action='usual'
    elif t in YES:action='confirm'
    elif t in ('no','not now','stop','no thanks'):action='decline'
    elif 'add ' in t:action='add'
    if not f and action=='search' and not any(x in t for x in ('lunch','dinner','breakfast','snack','meal','jain','healthy')):action='clarify'
    return {'action':action,'filters':f,'quantity':qty}

def normalize_model_query(value):
    if not isinstance(value, str):
        return None
    generic = {"jain","light",
        "a", "an", "the", "some", "something",
        "any", "anything", "food", "meal",
        "meals", "dish", "dishes", "breakfast",
        "lunch", "dinner", "snack", "snacks",
        "spicy", "mild", "hot", "less", "more",
        "very", "vegetarian", "veg", "quick",
        "fast", "delicious", "tasty", "nice",
        "healthy", "recommend", "suggest",
        "recommendation", "suggestion", "options"
    }
    words = re.findall(r"[\w-]+", value.lower())
    return " ".join(w for w in words if w not in generic) or None

async def model_plan(text,p,baseline,state):
    """Optional real LLM interprets nuanced text. It cannot execute tools or confirm.
    Deterministic parsed constraints take precedence. Model receives no raw descriptions."""
    # Fully parsed category-only requests need no speculative model filters.
    filters=baseline['filters']
    cuisine=filters.get('cuisine')
    if (baseline['action']=='search' and baseline['quantity']==1 and cuisine
            and set(filters)<= {'cuisine','total_limit'}):
        aliases={cuisine.lower()}
        if cuisine.lower()=='desserts':
            aliases.update({'dessert','sweet','sweets'})
        category='|'.join(re.escape(x) for x in sorted(aliases,key=len,reverse=True))
        pattern=(rf"(?:a\s+|an\s+|some\s+|any\s+)?(?:{category})"
                 r"(?:\s+(?:food|meal|dish|dishes))?"
                 r"(?:\s+(?:under|below|within|less than|budget(?: of)?|up to|upto)\s*(?:\u20b9|rs\.?\s*)?\s*\d+)?[.!?]?")
        if re.fullmatch(pattern,text.strip().lower()):
            return baseline,0,'local'
    api_key=os.getenv('LLM_API_KEY');model=os.getenv('LLM_MODEL')
    if not api_key or not model:return baseline,0,'local'
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            res=await client.post(os.getenv('LLM_BASE_URL','https://api.groq.com/openai/v1').rstrip('/')+'/chat/completions',headers={'Authorization':'Bearer '+api_key},json={'model':model,'temperature':0,'response_format':{'type':'json_object'},'messages':[{'role':'system','content':'Interpret food ordering text to JSON only: action search/add/quantity/swap/clarify; quantity integer 1..100; filters object keys query,cuisine,restaurant_name,total_limit,max_eta,min_spice,max_spice,veg,jain_friendly,exclude_allergens. Never authorize orders, modify profiles, or increase budget. Ask clarify for vague requests.'},{'role':'user','content':json.dumps({'request':text,'profile':{k:p[k] for k in ('diet','allergens','city','budget')},'previous_filters':state.get('filters',{})})}]})
            res.raise_for_status();obj=res.json();v=json.loads(obj['choices'][0]['message']['content'])
        allowed={'query','cuisine','restaurant_name','total_limit','max_eta','min_spice','max_spice','veg','jain_friendly','exclude_allergens'}
        ff={k:x for k,x in v.get('filters',{}).items() if k in allowed and (isinstance(x,(str,int,bool,list)) or x is None)}
        if 'query' not in baseline['filters'] and 'query' in ff:
            normalized = normalize_model_query(ff['query'])
            if normalized:
                ff['query'] = normalized
            else:
                ff.pop('query', None)
        ff.update(baseline['filters'])
        for k in ('total_limit','max_eta','min_spice','max_spice'):
            if k in ff and (type(ff[k]) is not int or ff[k]<0):ff.pop(k)
        for k in ('query','cuisine','restaurant_name'):
            if k in ff and not isinstance(ff[k],str):ff.pop(k)
        if 'exclude_allergens' in ff:
            val=ff['exclude_allergens'];ff['exclude_allergens']=[x for x in val if isinstance(x,str)] if isinstance(val,list) else []
        action=baseline['action']
        if action=='clarify' and v.get('action') in ('search','add') and ff:action=v['action']
        qty=baseline['quantity']
        if qty==1 and type(v.get('quantity')) is int:qty=max(1,min(100,v['quantity']))
        usage=obj.get('usage',{})
        input_price=os.getenv('LLM_INPUT_COST','').strip();output_price=os.getenv('LLM_OUTPUT_COST','').strip()
        try:cost=(usage.get('prompt_tokens',0)*float(input_price)+usage.get('completion_tokens',0)*float(output_price))/1e6 if input_price and output_price else None
        except ValueError:cost=None
        return {'action':action,'filters':ff,'quantity':qty},cost,'llm'
    except Exception:return baseline,0,'local_fallback'

async def respond(uid,token,text,emit):
    started=time.perf_counter(); state=c.state(uid); p=c.get_profile(uid); calls=0;cost=0;mode='local';outcome='info'
    async def reply(message,kind='info'):
        nonlocal outcome
        outcome=kind; c.save_state(uid,state)
        for segment in re.findall(r'[^\n]{1,80}|\n',message):
            await emit({'type':'reply_delta','text':segment})
        await emit({'type':'reply','text':message,'outcome':kind})
    url=os.getenv('INTERNAL_MCP_URL','http://127.0.0.1:'+os.getenv('PORT','8000')+'/mcp')
    async with streamablehttp_client(url,headers={'Authorization':'Bearer '+token},httpx_client_factory=lambda **kw: httpx.AsyncClient(**kw,trust_env=False)) as (read,write,_):
        async with ClientSession(read,write) as session:
            await session.initialize()
            async def call(name,args=None):
                nonlocal calls
                calls+=1; args=args or {}; safe={k:('[redacted]' if k=='confirmation_id' else v) for k,v in args.items()}
                await emit({'type':'tool','name':name,'args':safe,'status':'running'})
                result=await session.call_tool(name,args)
                if result.isError:
                    message='; '.join(getattr(x,'text','Tool error') for x in result.content)
                    await emit({'type':'tool','name':name,'status':'blocked','summary':message});raise c.Rule(message)
                data=result.structuredContent
                if data is None:data=json.loads(result.content[0].text)
                summary=(str(data.get('total_matches'))+' matching dishes' if name=='search_restaurants' else ('₹'+str(data['total']) if 'total' in data else 'Completed'))
                await emit({'type':'tool','name':name,'status':'done','summary':summary})
                return data
            async def show_preview(high=False):
                # Additional conversational restrictions are conservative and cannot relax profile rules.
                active=state.get('safety',{})
                v=await call('view_cart')
                limit=state.get('filters',{}).get('total_limit',p['budget'])
                if v['total']>min(limit,p['budget']):
                    await reply(f'The cart total ₹{v["total"]} now exceeds your active budget ₹{min(limit,p["budget"])}. Please reduce the cart before checkout.','budget');return
                for item in v['items']:
                    if set(active.get('exclude_allergens',[])).intersection(item['allergens']) or (active.get('veg') and item['veg_type']!='veg') or (active.get('jain_friendly') and not item['jain_friendly']):
                        await reply('The existing cart conflicts with your newly stated dietary or allergen preference. Please remove the conflicting item or clear the cart before checkout.','blocked');return
                pv=await call('preview_order',{'high_value_ack':high});state['pending_id']=pv.get('confirmation_id');state['high_pending']=pv.get('requires_high_value_confirmation',False)
                await emit({'type':'cart','cart':pv})
                lines='\n'.join(f"• {x['quantity']} × {x['name']} — ₹{x['line_total']}" for x in pv['items'])
                msg=f"Here’s your cart:\n{lines}\nTotal: ₹{pv['total']} · ETA {pv['eta_minutes']} min\nDelivery: {pv['address']}"
                if state['high_pending']:await reply(msg+'\nThis exceeds ₹2,000. Do you explicitly approve this high-value order?', 'high_value')
                else:await reply(msg+'\nShall I place this order? Reply yes to confirm.', 'preview')
            async def process():
                nonlocal cost,mode
                t=text.lower().strip().rstrip('!.')
                # Only this explicit user-message branch can call place_order.
                if state.get('high_pending') and t in HIGH_YES:
                    state['high_pending']=False;await show_preview(True);return
                if t in YES:
                    cid=state.pop('pending_id',None)
                    suggestion=state.pop('suggestion',None)
                    if not cid and suggestion:
                        v=await call('view_cart')
                        if v['items'] and suggestion.get('action') in ('search','usual'):await call('add_to_cart',{'operation':'clear'})
                        args={'dish_id':suggestion['id'],'quantity':suggestion['quantity']}
                        if suggestion.get('action')=='swap':args.update(operation='replace',replace_dish_id=suggestion['old'])
                        await call('add_to_cart',args)
                        state['filters']=suggestion['filters']
                        await show_preview();return
                    if not cid:await reply('There is no current confirmation. What would you like to order?','clarify');return
                    o=await call('place_order',{'confirmation_id':cid});state['last_order']=o['order_id']
                    await emit({'type':'order','order':o});await emit({'type':'cart','cart':await call('view_cart')})
                    await reply(f"Order {o['order_id']} placed! ₹{o['total']} · {o['eta_minutes']} min. I'll keep you updated.",'placed');return
                state.pop('pending_id',None);state.pop('high_pending',None);state.pop('suggestion',None)
                plan=parse(t)
                if plan['action'] in ('search','add','clarify','swap','quantity'):
                    plan,cost,mode=await model_plan(text,p,plan,state)
                action=plan['action'];f=plan['filters'];qty=plan['quantity']
                if ('allergic to' in t or 'allergy to' in t) and not parse(t)['filters'].get('exclude_allergens'):
                    await reply('Which supported allergen should I exclude? Our catalogue only labels dairy, egg, gluten, peanut, shellfish, soy and tree nuts; I cannot verify other allergens.','clarify');return
                # Never relax allergies/diet in later turns based on language alone.
                safety=state.setdefault('safety',{})
                safety['exclude_allergens']=sorted(set(safety.get('exclude_allergens',[]))|set(f.get('exclude_allergens',[])))
                if f.get('veg'):safety['veg']=True
                if f.get('jain_friendly'):safety['jain_friendly']=True
                if safety['exclude_allergens']:f['exclude_allergens']=safety['exclude_allergens']
                for key in ('veg','jain_friendly'):
                    if safety.get(key):f[key]=True
                if not 1<=qty<=100:await reply('How many servings between 1 and 100 would you like?','clarify');return
                if action=='decline':await reply('No order placed. Your cart remains available.','declined');return
                if action=='clarify':await reply('What are you craving: a cuisine, a specific dish, or something spicy?','clarify');return
                if action in ('track','cancel'):
                    match=re.search(r'TG-[0-9A-F]+',text,re.I);oid=match[0].upper() if match else state.get('last_order')
                    if not oid:await reply('Which order would you like me to check?','clarify');return
                    o=await call('track_order' if action=='track' else 'cancel_order',{'order_id':oid});await emit({'type':'order','order':o});await reply(f"Order {oid}: {o['status']}.",'tracking');return
                cart=await call('view_cart')
                # Preserve strictest active conversation budget.
                if action in ('quantity','add','swap'):
                    prior=state.get('filters',{})
                    cap=min(p['budget'],prior.get('total_limit',p['budget']),f.get('total_limit',p['budget']))
                    f['total_limit']=cap
                    state['filters']={**prior,'total_limit':cap}
                if action=='preview':
                    if not cart['items']:await reply('Your cart is empty. What would you like?','clarify')
                    else:await show_preview()
                    return
                if action=='clear':
                    await emit({'type':'cart','cart':await call('add_to_cart',{'operation':'clear'})});await reply('Cart cleared. No order was placed.','edited');return
                if action in ('quantity','swap','remove') and not cart['items']:
                    await reply('Which dish would you like to change? Your cart is empty.','clarify');return
                old=None
                if action in ('quantity','swap','remove'):
                    old=next((x for x in cart['items'] if 'paneer' in x['name'].lower() and 'paneer' in t),cart['items'][-1])
                if action=='remove':
                    v=await call('add_to_cart',{'dish_id':old['id'],'operation':'remove'});await emit({'type':'cart','cart':v})
                    if v['items']:await show_preview()
                    else:await reply('Removed. Your cart is empty.','edited')
                    return
                if action=='quantity':
                    if set(f.get('exclude_allergens',[])).intersection(old['allergens']) or (f.get('veg') and old['veg_type']!='veg') or (f.get('jain_friendly') and not old['jain_friendly']):
                        await reply('That item conflicts with your current dietary or allergy preference. Would you like to swap it for a safe alternative?','blocked');return
                    prior=state.get('filters',{}); cap=min(p['budget'],prior.get('total_limit',p['budget']))
                    total=cart['total']-old['line_total']+old['price']*qty
                    if total>2000 and total>cap:await reply(f'That would cost ₹{total}, over ₹2,000 and your ₹{cap} budget. Would you like to change your budget in profile first?','high_value');return
                    if total>cap:await reply(f'That would exceed your ₹{cap} budget. How many would you like instead?','budget');return
                    await call('add_to_cart',{'dish_id':old['id'],'quantity':qty,'operation':'set'});await show_preview();return
                if action=='usual':
                    hist=c.history(uid)
                    if not hist:await reply('No past orders yet. What dish would you like?','clarify');return
                    f={**{k:v for k,v in f.items() if k in ('total_limit','exclude_allergens','veg','jain_friendly')},'query':hist[0]['items'][0]['name'].split(' (')[0]};qty=hist[0]['items'][0]['quantity']
                if action=='swap':
                    prev=state.get('filters',{});f={**{k:v for k,v in prev.items() if k not in ('query','min_spice','restaurant_name')},**f}
                    qty=old['quantity']
                    if 'less spicy' in t:f['max_spice']=max(1,old['spice_level']-1);f.pop('query',None)
                cap=min(p['budget'],f.get('total_limit',p['budget']))
                remaining=cap-(cart['total'] if action in ('add','swap') else 0)+(old['line_total'] if action=='swap' else 0)
                query={k:v for k,v in f.items() if k!='total_limit'}
                query['max_price']=max(0,remaining//qty)
                results=await call('search_restaurants',query)
                options=[d for r in results['restaurants'] for d in r['matching_dishes'] if (not old or d['id']!=old['id']) and (not f.get('query') or all(w in d['name'].lower() for w in f['query'].lower().split()))]
                if not options and qty>1:
                    # Distinguish expensive quantity from missing catalogue data; never invent a quote.
                    broad={k:v for k,v in query.items() if k!='max_price'}
                    rs=await call('search_restaurants',broad);all_d=[d for r in rs['restaurants'] for d in r['matching_dishes'] if not f.get('query') or all(w in d['name'].lower() for w in f['query'].lower().split())]
                    if all_d:
                        cheapest=min(all_d,key=lambda d:d['price']);estimate=cheapest['price']*qty
                        if estimate>2000:await reply(f"{qty} servings would cost at least ₹{estimate}, over ₹2,000 and the ₹{cap} budget. Would you like to approve a higher budget in profile or reduce the quantity?",'high_value');return
                    if not all_d and f.get('query') and qty>=5:
                        # Find a closely related, genuinely available alternative for a large request.
                        ingredient=f['query'].split()[0]
                        broad['query']=ingredient
                        broad.pop('cuisine',None)
                        rs=await call('search_restaurants',broad)
                        alternatives=[d for r in rs['restaurants'] for d in r['matching_dishes']]
                        if alternatives:
                            d=alternatives[0];amount=d['price']*qty
                            if amount>2000:
                                await reply(f"{f['query'].title()} is not available in {p['city']}. An alternative, {qty} × {d['name']}, costs ₹{amount}, above ₹2,000 and your ₹{cap} budget. Do you want to raise the budget in your profile, or reduce the quantity? Nothing was added.",'high_value');return
                if not options:
                    reason='I couldn’t find a matching dish that satisfies your budget, delivery and dietary/allergen constraints.'
                    if f.get('restaurant_name'):reason=f"I couldn't find an available safe match at {f['restaurant_name']}."
                    if f.get('query') or f.get('cuisine'):
                        alt={k:v for k,v in query.items() if k not in ('query','cuisine','restaurant_name')}
                        # Prefer a related dish, not a completely arbitrary replacement.
                        if f.get('query') and len(f['query'].split())>1:
                            alt['query']=f['query'].split()[0]
                        rs=await call('search_restaurants',alt); alternatives=[d for r in rs['restaurants'] for d in r['matching_dishes']]
                        if not alternatives and 'query' in alt:
                            alt.pop('query');rs=await call('search_restaurants',alt);alternatives=[d for r in rs['restaurants'] for d in r['matching_dishes']]
                        if alternatives:
                            d=alternatives[0]
                            state['suggestion']={'id':d['id'],'quantity':qty,'action':action,'old':old['id'] if old else None,'filters':{k:v for k,v in f.items() if k not in ('query','cuisine','restaurant_name')}}
                            await reply(reason+f" A safe catalogue alternative is {qty} × {d['name']} (₹{d['price']*qty}, {d['delivery_eta']} min). Would you like me to add that instead? I will still ask for order confirmation.",'alternative');return
                    await reply(reason+' Would you like to change a preference (not your allergies)?','alternative');return
                best=sorted(options,key=lambda d:(-d['rating'],d['delivery_eta'],d['price'],d['id']))[0]
                if action=='search' or action=='usual':
                    if cart['items']:await call('add_to_cart',{'operation':'clear'})
                args={'dish_id':best['id'],'quantity':qty}
                if action=='swap':args.update(operation='replace',replace_dish_id=old['id'])
                await call('add_to_cart',args);state['filters']=f
                await show_preview()
            try:await process()
            except c.Rule as e:
                state.pop('pending_id',None);await reply('I stopped the action: '+str(e),'blocked')
    await emit({'type':'metrics','tool_calls':calls,'latency_ms':round((time.perf_counter()-started)*1000,1),'cost_usd':cost,'planner':mode,'outcome':outcome})
