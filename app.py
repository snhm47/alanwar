import os, sqlite3, secrets, hashlib, hmac, time, io, warnings
from pathlib import Path
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from contextlib import contextmanager
from fastapi import FastAPI, Request, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from PIL import Image, ImageOps
ROOT=Path(__file__).parent; DATA=Path(os.getenv('DATA_DIR',ROOT/'data')); DATA.mkdir(parents=True,exist_ok=True); (DATA/'media').mkdir(exist_ok=True)
@contextmanager
def db():
 c=sqlite3.connect(DATA/'restaurant.sqlite',timeout=15); c.row_factory=sqlite3.Row
 try:
  yield c; c.commit()
 except: c.rollback(); raise
 finally: c.close()
with db() as c:
 c.executescript('''CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY, ref TEXT UNIQUE, name TEXT, phone TEXT, day TEXT, slot TEXT, guests INTEGER, notes TEXT, status TEXT DEFAULT 'pending', created TEXT); CREATE TABLE IF NOT EXISTS photos(id INTEGER PRIMARY KEY, target TEXT UNIQUE, file TEXT); CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, expires INTEGER); CREATE TABLE IF NOT EXISTS limits(k TEXT PRIMARY KEY, n INTEGER, until INTEGER);''')
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
PASS=os.getenv('ADMIN_PASSWORD',''); SECURE=os.getenv('COOKIE_SECURE','1')=='1'; TZ=ZoneInfo('Asia/Jerusalem')
import json, smtplib, ssl, re
from email.message import EmailMessage
CATALOG=json.loads((ROOT/'catalog.json').read_text(encoding='utf-8')); TARGETS={x['id'] for x in CATALOG}
with db() as c:
 cols={x['name'] for x in c.execute('PRAGMA table_info(bookings)')}
 for name,definition in [('email',"TEXT DEFAULT ''"),('lang',"TEXT DEFAULT 'he'"),('notification',"TEXT DEFAULT 'not_sent'")]:
  if name not in cols:c.execute(f'ALTER TABLE bookings ADD COLUMN {name} {definition}')
 c.execute('CREATE TABLE IF NOT EXISTS gallery(id INTEGER PRIMARY KEY, category TEXT NOT NULL, caption TEXT NOT NULL, file TEXT NOT NULL UNIQUE, created TEXT NOT NULL)')

def notify(row):
 if not row['email']:return 'no_email'
 host=os.getenv('SMTP_HOST'); sender=os.getenv('SMTP_FROM')
 if not host or not sender:return 'not_configured'
 messages={'he':{'confirmed':'הזמנתכם אושרה','declined':'לא ניתן לאשר את הזמנתכם','cancelled':'הזמנתכם בוטלה'},'ar':{'confirmed':'تم تأكيد حجزكم','declined':'نعتذر، لم يتم قبول حجزكم','cancelled':'تم إلغاء حجزكم'},'en':{'confirmed':'Your reservation is confirmed','declined':'Your reservation could not be accepted','cancelled':'Your reservation was cancelled'}}
 title=messages.get(row['lang'],messages['he'])[row['status']]
 try:
  m=EmailMessage();m['From']=sender;m['To']=row['email'];m['Subject']='ALANWAR | '+title;m.set_content(f"{title}\n{row['name']}\n{row['day']} | {row['slot']} | {row['guests']}\nRef: {row['ref']}\nALANWAR: 050-444-1756")
  port=int(os.getenv('SMTP_PORT','587'));ctx=ssl.create_default_context()
  client=smtplib.SMTP_SSL(host,port,timeout=12,context=ctx) if port==465 else smtplib.SMTP(host,port,timeout=12)
  with client as smtp:
   if port!=465:smtp.starttls(context=ctx)
   if os.getenv('SMTP_USER'):smtp.login(os.environ['SMTP_USER'],os.getenv('SMTP_PASSWORD',''))
   smtp.send_message(m)
  return 'sent'
 except Exception:return 'failed'

def throttle(request, kind, limit, seconds):
 key=kind+':'+(request.client.host if request.client else 'unknown'); now=int(time.time())
 with db() as c:
  c.execute('BEGIN IMMEDIATE'); c.execute('DELETE FROM limits WHERE until<=?',(now,)); r=c.execute('SELECT * FROM limits WHERE k=?',(key,)).fetchone()
  if r and r['n']>=limit: raise HTTPException(429,'Too many attempts. Try again later.')
  if r: c.execute('UPDATE limits SET n=n+1 WHERE k=?',(key,))
  else: c.execute('INSERT INTO limits VALUES(?,?,?)',(key,1,now+seconds))
def auth(r):
 t=hashlib.sha256(r.cookies.get('alanwar_session','').encode()).hexdigest()
 with db() as c: s=c.execute('SELECT * FROM sessions WHERE token=? AND expires>?',(t,int(time.time()))).fetchone()
 if not s: raise HTTPException(401,'Login required')
 if r.method not in ('GET','HEAD') and r.headers.get('x-alanwar-action')!='1': raise HTTPException(403,'Invalid request')
 return t
@app.middleware('http')
async def headers(r,call_next):
 response=await call_next(r); response.headers['X-Content-Type-Options']='nosniff'; response.headers['X-Frame-Options']='DENY'; response.headers['Referrer-Policy']='same-origin'
 if r.url.path.startswith('/api/admin') or r.url.path=='/admin': response.headers['Cache-Control']='no-store'
 return response
class Login(BaseModel): password:str=Field(max_length=512)
@app.post('/api/admin/login')
def login(body:Login,r:Request):
 throttle(r,'login',8,900)
 if len(PASS)<12: raise HTTPException(503,'Set ADMIN_PASSWORD (minimum 12 characters)')
 if r.headers.get('x-alanwar-action')!='1' or not hmac.compare_digest(body.password.encode(),PASS.encode()): raise HTTPException(401,'Invalid password')
 raw=secrets.token_urlsafe(32)
 with db() as c:
  c.execute('DELETE FROM sessions WHERE expires<=?',(int(time.time()),)); c.execute('INSERT INTO sessions VALUES(?,?)',(hashlib.sha256(raw.encode()).hexdigest(),int(time.time())+43200))
 res=JSONResponse({'ok':True}); res.set_cookie('alanwar_session',raw,httponly=True,secure=SECURE,samesite='strict',max_age=43200); return res
@app.post('/api/admin/logout')
def logout(r:Request):
 t=auth(r)
 with db() as c:c.execute('DELETE FROM sessions WHERE token=?',(t,))
 res=JSONResponse({'ok':True});res.delete_cookie('alanwar_session');return res
class Booking(BaseModel):
 name:str=Field(min_length=2,max_length=80); phone:str=Field(min_length=7,max_length=25); day:date; slot:str; guests:int=Field(ge=1,le=20); notes:str=Field(default='',max_length=500); email:str=Field(default='',max_length=254); lang:str=Field(default='he',max_length=2)
@app.post('/api/bookings',status_code=201)
def booking(b:Booking,r:Request):
 throttle(r,'booking',10,3600); now=datetime.now(TZ)
 try: dt=datetime.combine(b.day,datetime.strptime(b.slot,'%H:%M').time(),TZ)
 except ValueError: raise HTTPException(400,'Invalid time')
 if dt<=now or b.day>now.date()+timedelta(days=90) or not (12<=dt.hour<22) or dt.minute not in (0,30): raise HTTPException(400,'Choose a future time between 12:00 and 21:30, within 90 days')
 if len(b.name.strip())<2 or sum(x.isdigit() for x in b.phone)<7 or any(x not in '0123456789+ ()-' for x in b.phone): raise HTTPException(400,'Invalid name or phone')
 if b.email and not re.fullmatch(r'[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+',b.email):raise HTTPException(400,'Invalid email')
 ref=secrets.token_hex(6).upper()
 with db() as c:c.execute('INSERT INTO bookings(ref,name,phone,day,slot,guests,notes,status,created,email,lang) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(ref,b.name.strip(),b.phone,b.day.isoformat(),b.slot,b.guests,b.notes,'pending',now.isoformat(),b.email,b.lang if b.lang in ('he','ar','en') else 'he'))
 return {'ref':ref,'status':'pending'}
@app.get('/api/admin/bookings')
def bookings(r:Request):
 auth(r)
 with db() as c:return [dict(x) for x in c.execute('SELECT * FROM bookings ORDER BY day,slot,id DESC')]
class Status(BaseModel): status:str
@app.patch('/api/admin/bookings/{id}')
def status(id:int,b:Status,r:Request):
 auth(r)
 if b.status not in ('pending','confirmed','declined','cancelled','completed','no_show'):raise HTTPException(400,'Invalid status')
 with db() as c:
  c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT * FROM bookings WHERE id=?',(id,)).fetchone()
  if not old:raise HTTPException(404)
  if old['status']==b.status:return {'ok':True,'notification':old['notification']}
  c.execute('UPDATE bookings SET status=?,notification=? WHERE id=?',(b.status,'not_sent',id))
  row=dict(old);row['status']=b.status
 result=notify(row) if b.status in ('confirmed','declined','cancelled') else 'not_sent'
 with db() as c:c.execute('UPDATE bookings SET notification=? WHERE id=? AND status=?',(result,id,b.status))
 return {'ok':True,'notification':result}
@app.post('/api/admin/bookings/{id}/notify')
def retry_notice(id:int,r:Request):
 auth(r)
 with db() as c:row=c.execute('SELECT * FROM bookings WHERE id=?',(id,)).fetchone()
 if not row:raise HTTPException(404)
 if row['status'] not in ('confirmed','declined','cancelled'):raise HTTPException(400)
 if row['notification']=='sent':return {'notification':'sent'}
 result=notify(row)
 with db() as c:c.execute('UPDATE bookings SET notification=? WHERE id=? AND status=?',(result,id,row['status']))
 return {'notification':result}
@app.get('/api/photos')
def photos():
 with db() as c:return {x['target']:'/media/'+x['file'] for x in c.execute('SELECT * FROM photos')}
@app.get('/api/admin/catalog')
def catalog(r:Request):auth(r);return CATALOG
@app.post('/api/admin/photos')
async def upload(r:Request,target:str=Form(...),file:UploadFile=File(...)):
 auth(r)
 if target not in TARGETS:raise HTTPException(400,'Unknown target')
 raw=await file.read(10*1024*1024+1)
 if len(raw)>10*1024*1024:raise HTTPException(413,'Maximum 10 MB')
 try:
  with warnings.catch_warnings():
   warnings.simplefilter('error',Image.DecompressionBombWarning); im=Image.open(io.BytesIO(raw));
   if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>30000000:raise ValueError()
   im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((1800,1800)); name=secrets.token_hex(16)+'.webp';im.save(DATA/'media'/name,'WEBP',quality=85)
 except Exception:raise HTTPException(400,'Invalid image (JPEG, PNG or WebP)')
 with db() as c:
  c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT file FROM photos WHERE target=?',(target,)).fetchone();c.execute('INSERT INTO photos(target,file) VALUES(?,?) ON CONFLICT(target) DO UPDATE SET file=excluded.file',(target,name))
 if old:(DATA/'media'/old['file']).unlink(missing_ok=True)
 return {'url':'/media/'+name}
@app.delete('/api/admin/photos/{target}')
def remove(target:str,r:Request):
 auth(r)
 with db() as c:
  c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT file FROM photos WHERE target=?',(target,)).fetchone();c.execute('DELETE FROM photos WHERE target=?',(target,))
 if old:(DATA/'media'/old['file']).unlink(missing_ok=True)
 return {'ok':True}
@app.get('/api/gallery')
def gallery():
 with db() as c:return [dict(x) for x in c.execute("SELECT id,category,caption,created,'/media/'||file AS url FROM gallery ORDER BY id DESC")]
@app.post('/api/admin/gallery')
async def gallery_upload(r:Request,category:str=Form(...),caption:str=Form(''),file:UploadFile=File(...)):
 auth(r)
 if category not in ('weddings','parties','events') or len(caption)>160:raise HTTPException(400,'Invalid category or caption')
 raw=await file.read(10*1024*1024+1)
 if len(raw)>10*1024*1024:raise HTTPException(413)
 try:
  with warnings.catch_warnings():
   warnings.simplefilter('error',Image.DecompressionBombWarning);im=Image.open(io.BytesIO(raw))
   if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>30000000:raise ValueError()
   im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((1800,1800));name=secrets.token_hex(16)+'.webp';im.save(DATA/'media'/name,'WEBP',quality=85)
 except Exception:raise HTTPException(400,'Invalid image')
 with db() as c:c.execute('INSERT INTO gallery(category,caption,file,created) VALUES(?,?,?,?)',(category,caption.strip(),name,datetime.now(TZ).isoformat()))
 return {'ok':True}
@app.delete('/api/admin/gallery/{id}')
def gallery_delete(id:int,r:Request):
 auth(r)
 with db() as c:
  row=c.execute('SELECT file FROM gallery WHERE id=?',(id,)).fetchone()
  if not row:raise HTTPException(404)
  c.execute('DELETE FROM gallery WHERE id=?',(id,))
 (DATA/'media'/row['file']).unlink(missing_ok=True)
 return {'ok':True}
@app.get('/gallery')
def gallery_page():return FileResponse(ROOT/'public'/'gallery.html')
@app.get('/admin')
def admin():return FileResponse(ROOT/'admin.html')
app.mount('/media',StaticFiles(directory=DATA/'media'),name='media');app.mount('/',StaticFiles(directory=ROOT/'public',html=True),name='public')
