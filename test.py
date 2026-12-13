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
