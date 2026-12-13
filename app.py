from metrics import *
from operations import *
from hrms import *
import secrets
from flask import Flask,request,session,redirect,render_template,abort,flash
from werkzeug.security import check_password_hash
from db import *
app=Flask(__name__)
app.config.update(SECRET_KEY=os.getenv('SECRET_KEY') or secrets.token_hex(32),SESSION_COOKIE_SAMESITE='Lax',SESSION_COOKIE_SECURE=os.getenv('HTTPS')=='1',PERMANENT_SESSION_LIFETIME=28800,MAX_CONTENT_LENGTH=32768)
pages={'home':'OP Dashboard','add':'OP Addition','journey':'Patient Journey','follow':'Follow-up Management','nurse':'Nurse Dashboard','doctor':'Doctor Dashboard','analytics':'Analytics','settings':'Settings'}
rights={'admin':list(pages),'receptionist':'home add journey follow'.split(),'doctor':'home journey follow doctor'.split(),'nurse':'home journey follow nurse'.split()}
@app.teardown_request
def close(error):
 if 'db' in g:g.db.close()
@app.after_request
def secure(response):
 response.headers.update({'Cache-Control':'no-store','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'self'; base-uri 'none'"})
 return response
@app.template_filter()
def clock(t):return local(t).strftime('%H:%M:%S') if t else '—'
def field(k):
 v=request.form.get(k,'').strip()
 if not v or len(v)>300:raise ValueError
 return v
@app.route('/',defaults={'page':'home'},methods=['GET','POST'])
@app.route('/<page>',methods=['GET','POST'])
def view(page):
 g.db=connect()
 session.setdefault('csrf',secrets.token_urlsafe())
 f=request.form
 post=request.method=='POST'
 if post and f.get('csrf')!=session['csrf']:abort(403)
 if page=='login':
  if post:
   user=one('select * from users where name=? and active=1',f.get('name'))
   if user and check_password_hash(user['password'],f.get('password','')):
    session.clear()
    session.permanent=True
    session['name']=user['name']
    g.user=user
    audit('Login')
    g.db.commit()
    return redirect('/')
   flash('Invalid login')
  return render_template('base.html')
 if post:g.db.execute('BEGIN IMMEDIATE')
 g.user=one('select name,role from users where name=? and active=1',session.get('name'))
 if not g.user:return redirect('/login')
 if post and page=='logout':
  session.clear()
  return redirect('/login')
 nav=rights[g.user['role']]
 if page not in nav:abort(403)
 data=dict(total=one("select count(*) n from visits where day=?",today())["n"])
 try:
  # modules
  if page=='add':
   if post and 'search' in f:
    session['mobile']=field('mobile')
    return redirect('/add')
   if post:
    pid=int(field('pid')) if 'pid' in f else patients.createPatient(*(field(k) for k in ['name','age','sex','mobile','address']))['pid']
    i,token=appointments.createAppointment(pid)
    audit('Register',i)
    g.db.commit()
    flash(f'Registered · Token #{token}')
    session.pop('mobile',None)
    return redirect('/journey')
   data.update(matches=patients.searchByMobile(session.get('mobile')),history=patients.getPatientHistory)
  visits,docs=board()
  data.update(visits=visits,docs=docs,states=states)
  data.update(recommend=recommend,clinicalAccess=g.user["role"] in ["admin","doctor"],patients=patients)
  for v in visits:
   past=next((h for h in patients.getPatientHistory(v["pid"]) if h["id"]!=v["id"]),{})
   v.update(past=past,rec=recommend(past,docs))
   if page=="doctor":v["measure"]=one("select * from vitals where id=?",v["id"])
   if page=="doctor":v["notes"]=one("select summary,report from consult where id=?",v["id"])
  if post and page in ["doctor","nurse"]:
   clinical(page,next((v for v in visits if str(v["id"])==field("id")),{}),f,docs)
  if post and page=="journey":
   if "category" in f:
    minutes=float(f["minutes"]) if f.get("minutes") else None
    if field("category") not in categories or (minutes!=None and not 0<=minutes<=1440):raise ValueError
    sql("insert into issues values(?,?,?,?,?,?)",v["id"],now(),g.user["name"],f["category"],minutes,f.get("notes","")[:300])
   else:queue_action(v,f)
   v=next((v for v in visits if str(v["id"])==field("id")),{})
  data.update(categories=categories,counts=stats(visits)[0])
  if page=="analytics":data.update(report(request.args.get("date") or today()))
  if page=="settings" and post:
   sql("update doctors set available=1-available where id=?",int(field("toggle")))
  if post:
   audit(page,f.get('id','')[:10])
   g.db.commit()
   flash('Saved successfully')
   return redirect('/'+page)
 except (ValueError,sqlite3.IntegrityError,KeyError,OverflowError) as e:
  g.db.rollback()
  flash(str(e) if type(e)==WarningInput else 'Check the values or duplicate records.')
  return redirect('/'+page)
 return render_template('base.html',nav=nav,pages=pages,page=page,day=today(),configRow=cfg(),**data)
