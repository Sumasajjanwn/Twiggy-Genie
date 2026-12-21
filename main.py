"""FastAPI application, REST commerce, remote MCP, and Genie SSE."""
import os,json,asyncio,re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from fastapi import FastAPI,HTTPException,Depends,Request,Header
from fastapi.responses import FileResponse,JSONResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
import commerce as c
from mcp_server import mcp,mcp_app
from agent import respond

@asynccontextmanager
async def lifespan(app):
    c.init()
    async with mcp.session_manager.run():yield
app=FastAPI(title='Twiggy Genie Commerce',version='1.0.0',lifespan=lifespan)
@app.middleware('http')
async def auth_mcp(request,call_next):
    if request.url.path.rstrip('/')=='/mcp':
        token=request.headers.get('authorization','')
        if not token.lower().startswith('bearer ') or not c.identity(token[7:]):
            return JSONResponse({'error':'Unauthorized'},status_code=401,headers={'WWW-Authenticate':'Bearer'})
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    if request.url.path.startswith('/api/') or request.url.path=='/mcp':response.headers['Cache-Control']='no-store'
    response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    return response
@app.exception_handler(c.Rule)
async def rule_handler(request,e):return JSONResponse({'error':str(e)},status_code=400)
def auth(request:Request):
    v=request.headers.get('authorization','')
    token=v[7:] if v.lower().startswith('bearer ') else ''
    uid=c.identity(token)
    if not uid:raise HTTPException(401,'Invalid or expired bearer token',headers={'WWW-Authenticate':'Bearer'})
    return uid,token
class Credentials(BaseModel):
    email:str=Field(min_length=5,max_length=254,pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
    password:str=Field(min_length=8,max_length=128)
class Signup(Credentials):
    profile:c.Profile
class CartEdit(BaseModel):
    dish_id:str=''
    quantity:int=Field(default=1,ge=0,le=100)
    operation:Literal['add','set','remove','replace','clear']='add'
    replace_dish_id:str|None=None
class GroupAdd(BaseModel):
    dish_id:str
    quantity:int=Field(default=1,ge=1,le=10)
class Preview(BaseModel):
    high_value_ack:bool=False
class Place(BaseModel):
    confirmation_id:str=Field(min_length=1,max_length=256)
class Message(BaseModel):
    message:str=Field(min_length=1,max_length=2000)
@app.get('/api/health')
def health():return {'status':'ok','restaurants':len(c.RESTAURANTS),'dishes':len(c.DISHES),'planner':'llm + deterministic' if os.getenv('LLM_API_KEY') and os.getenv('LLM_MODEL') else 'deterministic'}
@app.post('/api/eval/token')
def eval_token(p:c.Profile):return {'token':c.create_user(p)}
@app.post('/api/auth/signup')
def signup(s:Signup):return {'token':c.create_user(s.profile,s.email,s.password)}
@app.post('/api/auth/login')
def login(s:Credentials):return {'token':c.login(s.email,s.password)}
@app.post('/api/auth/logout')
def logout(user=Depends(auth)):
    c.revoke_token(user[1]);return {'ok':True}
@app.post('/api/group')
def invite(user=Depends(auth)):return c.create_group_invite(user[0])
@app.delete('/api/group')
def revoke(user=Depends(auth)):
    c.revoke_group(user[0]);return {'ok':True}
@app.get('/api/group/menu')
def group_menu(query:str|None=None,x_group_invite:str=Header(...)):return c.group_menu(x_group_invite,query)
@app.post('/api/group/add')
def group_add(data:GroupAdd,x_group_invite:str=Header(...)):return c.group_add(x_group_invite,data.dish_id,data.quantity)
@app.get('/api/profile')
def profile(user=Depends(auth)):return c.get_profile(user[0])
@app.put('/api/profile')
def update(p:c.Profile,user=Depends(auth)):return c.update_profile(user[0],p)
@app.get('/api/restaurants')
def search(query:str|None=None,cuisine:str|None=None,max_price:int|None=None,min_rating:float|None=None,max_eta:int|None=None,veg:bool|None=None,user=Depends(auth)):
    return c.search(user[0],query=query,cuisine=cuisine,max_price=max_price,min_rating=min_rating,max_eta=max_eta,veg=veg)
@app.get('/api/restaurants/{restaurant_id}/menu')
def menu(restaurant_id:str,user=Depends(auth)):return c.menu(user[0],restaurant_id)
@app.get('/api/cart')
def cart(user=Depends(auth)):return c.view(user[0])
@app.post('/api/cart')
def edit(data:CartEdit,user=Depends(auth)):return c.mutate(user[0],**data.model_dump())
@app.post('/api/orders/preview')
def preview(data:Preview=Preview(),user=Depends(auth)):return c.preview(user[0],data.high_value_ack)
@app.post('/api/orders/place')
def place(data:Place,user=Depends(auth)):return c.place(user[0],data.confirmation_id)
@app.get('/api/orders')
def orders(user=Depends(auth)):return c.history(user[0])
@app.get('/api/orders/{order_id}')
def track(order_id:str,user=Depends(auth)):return c.track(user[0],order_id)
@app.post('/api/orders/{order_id}/cancel')
def cancel(order_id:str,user=Depends(auth)):return c.cancel(user[0],order_id)
def sse(data):return 'data: '+json.dumps(data,ensure_ascii=False)+'\n\n'
@app.get('/api/tracking/{order_id}')
async def tracking(order_id:str,user=Depends(auth)):
    c.track(user[0],order_id)
    async def stream():
        last=None
        for _ in range(120):
            order=c.track(user[0],order_id)
            if order['status']!=last:
                last=order['status'];yield sse({'type':'order','order':order})
            if last in ('DELIVERED','CANCELLED'):break
            await asyncio.sleep(2)
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
locks={}
@app.post('/api/chat')
async def chat(data:Message,user=Depends(auth)):
    async def stream():
        queue=asyncio.Queue()
        async def emit(event):await queue.put(event)
        async def run():
            try:
                async with locks.setdefault(user[0],asyncio.Lock()):await respond(*user,data.message,emit)
            except Exception as e:
                print('Chat error:',repr(e),flush=True)
                await emit({'type':'reply','text':'Genie could not reach the ordering service. No unconfirmed order will be placed. Please retry.','outcome':'error'})
            finally:await queue.put(None)
        task=asyncio.create_task(run())
        try:
            while True:
                event=await queue.get()
                if event is None:break
                yield sse(event)
        finally:
            if not task.done():task.cancel()
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
@app.get('/')
def index():return FileResponse(Path(__file__).parent/'static'/'index.html')
app.mount('/static',StaticFiles(directory=Path(__file__).parent/'static'),name='static')
app.mount('/',mcp_app)
