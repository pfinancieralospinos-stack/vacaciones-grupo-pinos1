import os, tempfile, unittest, io, re
from datetime import date,timedelta
from urllib.parse import urlencode
os.environ['DB_PATH']=os.path.join(tempfile.mkdtemp(),'test.db')
os.environ['ADMIN_PASSWORD']='AdminTemporal123!'
import app
class Test(unittest.TestCase):
    def test_flow(self):
        app.init()
        def call(path='/', data=None, cookie=''):
            p,_,q=path.partition('?'); raw=urlencode(data or {}).encode(); result=[]
            env={'PATH_INFO':p,'QUERY_STRING':q,'REQUEST_METHOD':'POST' if data is not None else 'GET','CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw),'HTTP_COOKIE':cookie}
            b=b''.join(app.application(env,lambda s,h:result.extend([s,dict(h)]))).decode(); return result[0],result[1],b
        def login(user,pw):
            st,h,b=call('/entrar',{'username':user,'password':pw}); self.assertEqual(st,'303 See Other'); cookie=h['Set-Cookie'].split(';')[0]; st,h,b=call('/cuenta',cookie=cookie); cs=re.search(r'name="csrf" value="([^"]+)"',b).group(1); return cookie,cs
        def change(cookie,cs,pw,new): self.assertEqual(call('/cuenta/guardar',{'csrf':cs,'old':pw,'new':new,'confirm':new},cookie)[0],'303 See Other')
        a,ac=login('admin','AdminTemporal123!'); change(a,ac,'AdminTemporal123!','AdminDefinitiva123!')
        self.assertIn('Panel de Recursos Humanos',call(cookie=a)[2])
        t=app.today(); hire=t.replace(year=t.year-2) if not(t.month==2 and t.day==29) else date(t.year-2,2,28)
        def add(code,role,sup=''):
            f=dict(csrf=ac,code=code,name=code,company='Prueba SA',branch='Atasta',hire=hire.isoformat(),cutoff=t.isoformat(),opening='12',schedule='012345',role=role,username=code,password='Temporal12345!',active='1',supervisor=sup)
            self.assertEqual(call('/personal/guardar',f,a)[0],'303 See Other')
        add('jefe','supervisor')
        with app.db() as c: jid=c.execute("SELECT id FROM employees WHERE code='jefe'").fetchone()[0]
        add('empleado','employee',str(jid))
        j,jc=login('jefe','Temporal12345!'); change(j,jc,'Temporal12345!','JefeDefinitiva123!')
        e,ec=login('empleado','Temporal12345!'); change(e,ec,'Temporal12345!','EmpleadoDefinitiva123!')
        self.assertEqual(call('/personal',cookie=e)[0],'403 Forbidden')
        start=t+timedelta(days=14)
        while start.weekday()==6 or start in app.statutory_holidays(start.year): start+=timedelta(days=1)
        f=dict(csrf=ec,start=start.isoformat(),end=start.isoformat(),reason='Prueba')
        self.assertEqual(call('/solicitar',f,e)[0],'303 See Other')
        self.assertEqual(call('/solicitar',f,e)[0],'400 Bad Request')
        with app.db() as c:
            emp=c.execute("SELECT * FROM employees WHERE code='empleado'").fetchone(); s=app.stats(c,emp); self.assertEqual((s['available'],s['reserved'],s['balance']),(11,1,12)); rid=c.execute('SELECT id FROM requests').fetchone()[0]
        self.assertEqual(call('/solicitud/accion',dict(csrf=ec,id=rid,action='approve'),e)[0],'403 Forbidden')
        self.assertEqual(call('/solicitud/accion',dict(csrf=jc,id=rid,action='approve'),j)[0],'303 See Other')
        self.assertEqual(call('/solicitud/accion',dict(csrf=ac,id=rid,action='approve'),a)[0],'303 See Other')
        with app.db() as c:
            s=app.stats(c,emp); self.assertEqual((s['available'],s['reserved'],s['balance']),(11,0,11)); future=app.stats(c,emp,app.anniversary(hire,3)); self.assertEqual(future['available'],27)
        self.assertEqual(call('/solicitud/accion',dict(csrf=ac,id=rid,action='cancel'),a)[0],'303 See Other')
        with app.db() as c: self.assertEqual(app.stats(c,emp)['available'],12)
        for path in ['/personal','/personal/ficha?id='+str(emp['id']),'/personal/importar','/festivos','/auditoria','/exportar','/calendario','/solicitudes']:
            self.assertEqual(call(path,cookie=a)[0],'200 OK',path)
        self.assertEqual([app.entitlement(n) for n in (0,1,2,3,4,5,6,10,11,15,16,20,21,25,26,30,31,35)], [0,12,14,16,18,20,22,22,24,24,26,26,28,28,30,30,32,32])
        self.assertEqual(app.anniversary(date(2024,2,29),1),date(2025,2,28))
if __name__=='__main__': unittest.main()
