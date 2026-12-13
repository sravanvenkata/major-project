import os,tempfile,unittest
os.environ['DATABASE']=tempfile.mktemp()
from app import *
app.testing=True
migrate()
def client(role):
 c=app.test_client()
 c.get('/login')
 with c.session_transaction() as s:token=s['csrf']
 assert c.post('/login',data=dict(csrf=token,name=role,password=os.getenv('DEMO_PASSWORD','KhimsDemo!42'))).status_code==302
 assert c.get('/').status_code==200
 return c
def send(c,page,**kw):
 with c.session_transaction() as s:kw['csrf']=s['csrf']
 return c.post('/'+page,data=kw,follow_redirects=True)
class Test(unittest.TestCase):
 def test_access(self):
  assert app.test_client().get('/').status_code==302
  c=client('nurse')
  assert c.get('/settings').status_code==403
  assert c.post('/nurse').status_code==403
  assert b'OP Dashboard' in client('admin').get('/').data
 def test_registration(self):
  c=client('receptionist')
  fields=dict(name='Test Rao',mobile='9000000000',age=30,sex='Male',address='Demo')
  assert b'Test Rao' in send(c,'add',**fields).data
  assert b'duplicate' in send(c,'add',**fields).data
  with app.test_request_context():
   g.db=connect()
   pid=patients.createPatient('Family',23,'Other',fields['mobile'],'Demo')['pid']
   g.db.commit()
  html=send(c,'add',search='',mobile=fields['mobile']).data
  assert b'Family' in html and b'Test Rao' in html
  assert b'Family' in send(c,'add',pid=pid).data
  assert b'Already registered' in send(c,'add',pid=pid).data
 def test_schedule(self):
  with app.test_request_context():
   g.db=connect()
   docs=doctors.getDoctors()
   for d in docs:d['duration']=300
   t=int(local(now()).replace(hour=14,minute=25,second=0).timestamp())
   vs=[dict(state='Registered',did=None) for _ in range(9)]
   schedule(vs,docs,t,cfg())
   assert [v['wait'] for v in vs]==[0]*4+[45]*4+[50]
   docs[0]['available']=0
   vs[0]['did']=1
   vs[1]['state']='Missed'
   schedule(vs,docs,t,cfg())
   assert not vs[0]['eta'] and not vs[1]['eta'] and vs[5]['wait']==45
  c=client('admin')
  assert send(c,'journey',id=1,state='Missed',hall=2,did=3).data.count(b'Missed')>1
  assert b'Waiting for Vitals' in send(c,'journey',id=1,state='Reinsert',hall=2,did=3).data
 def test_workflow(self):
  c=client('receptionist')
  n=client('nurse')
  d=client('doctor')
  for name in ['Riya','Ravi']:
   send(c,'add',name=name,age=25,sex='Other',address='Demo',mobile='9111111111')
   with connect() as db:i=db.execute('select max(id) from visits').fetchone()[0]
   assert b'Saved successfully' in send(n,'nurse',id=i,bp='120/80',height=170,weight=65,temp=37,oxygen=98).data
   assert b'Saved successfully' in send(d,'doctor',id=i,start='',did=1).data
  with connect() as db:
   a,b=db.execute('select * from consult order by id desc limit 2').fetchall()
   assert a['finish']==None and b['source']=='Inferred' and b['finish']==a['start']
 def test_xfollow(self):
  with app.test_request_context():
   g.db=connect()
   g.user={'name':'admin'}
   p=patients.createPatient('Veena',35,'Female','9123456789','Demo')
   i,_=appointments.createAppointment(p['pid'],now()-86400)
   sql('insert into consult values(?,?,?,?,?,?,?)',i,2,now()-86000,now()-85700,'Recorded','private','test')
   sql("insert into investigations values(?,'CBC')",i)
   g.db.commit()
  c=client('receptionist')
  assert b'Meera' in send(c,'add',mobile=p['mobile'],search='').data
  resp=send(c,'add',pid=p['pid']);assert b'CBC' in resp.data
  assert b'CBC' in client('nurse').get('/nurse').data
  assert b'private' not in c.get('/follow').data
  assert b'private' in client('doctor').get('/follow').data
 def test_metrics(self):
  v=dict(registered=60,taken=180,start=480,finish=780,source='Recorded',kind='New')
  counts,stages=stats([v,dict(v,taken=None,finish=None,start=None),dict(v,source='Inferred')])
  assert counts['Avg wait · min']==7 and list(stages.values())==[(2,2),(5,2),(5,1),(5,1)]
  c=client('admin')
  assert c.get('/analytics').status_code==200
  send(c,'add',name='Incident',age=24,sex='Other',mobile='9888888888',address='Demo')
  for m in ['3','']:
   assert b'Saved successfully' in send(c,'journey',id=1,category=categories[0],minutes=m).data
  assert b'3.0 min mean (n=1)' in c.get('/analytics').data
