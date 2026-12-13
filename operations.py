from hrms import *
from datetime import timedelta
states=['Registered','Waiting for Vitals','Vitals Completed','Waiting for Doctor','Called','Temporarily Away','Missed','In Consultation','Completed']
def slot(ts,c):
 dt=datetime.fromtimestamp(ts,ZoneInfo(c['zone']))
 a,b,r,z=[dt.replace(hour=int(c[k][:2]),minute=int(c[k][3:]),second=0,microsecond=0) for k in ['opening','lunch','resume','closing']]
 if dt<a:return int(a.timestamp())
 if b<=dt<r:return int(r.timestamp())
 if dt>=z:return int((a+timedelta(days=1)).timestamp())
 return ts

def schedule(visits,docs,t,c):
 free={}
 for d in docs:
  i=d['id']
  d.update(load=0,next=None)
  if d['available']:free[i]=slot(max(t,d.get('started',0)+d['duration']),c)
 for v in visits:
  v.update(eta=None,wait=None,position=None)
  if v['state'] in states[5:]:continue
  i=v['did'] or min(free,key=free.get,default=None)
  if not i:continue
  d=next(x for x in docs if x['id']==i)
  d['load']+=1
  v['position']=d['load']
  if i not in free:continue
  start=free[i]
  v.update(eta=start,wait=(start-t+59)//60,forecast=d['doctor'])
  free[i]=slot(start+d['duration'],c)
 for d in docs:d['next']=free.get(d['id'])

def board():
 visits=appointments.getAppointments(today())
 docs=doctors.getDoctors()
 c=cfg()
 for d in docs:
  times=rows('select finish-start seconds from consult where did=? and source="Recorded" and finish>start order by finish desc limit 15',d['id'])
  current=one('select name,start,c.id from consult c join visits using(id) join patients using(pid) where did=? and finish is null',d['id'])
  d.update(current=current,started=current.get('start',0),duration=round(sum(x['seconds'] for x in times)/len(times)) if len(times)>=3 else c['minutes']*60)
 schedule(visits,docs,now(),c)
 return visits,docs

def event(i,state):
 sql('update queue set state=? where id=?',state,i)
 sql('insert into events values(?,?,?,?)',i,now(),state,g.user['name'])
 audit(state,i)

def queue_action(v,f):
 if v['state'] in states[-2:]:raise ValueError
 state=f.get('state',v['state'])
 if state=='Reinsert':state=states[3 if v['taken'] else 1]
 if state not in [v['state'],*states[5:7],*([states[3],states[4]] if v['taken'] else [states[1]])]:raise ValueError
 if state=='Missed' and v['state']!=state:sql('update queue set misses=misses+1 where id=?',v['id'])
 did=int(f['did']) if f.get('did') else None
 if did and did!=v['did'] and not doctors.getDoctorAvailability(did):raise ValueError
 # allocation
 sql('update queue set hall=?,did=? where id=?',int(f['hall']),did,v['id'])
 event(v['id'],state)
