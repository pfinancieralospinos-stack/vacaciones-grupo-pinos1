import os, sqlite3, secrets, hashlib, hmac, html, csv, io, traceback
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlencode
from http.cookies import SimpleCookie
from wsgiref.simple_server import make_server
from contextlib import contextmanager
from calendar import monthrange
from zoneinfo import ZoneInfo

DB=os.environ.get('DB_PATH',os.path.join(os.path.dirname(__file__),'data','vacaciones.db'))
SECURE=os.environ.get('COOKIE_SECURE','0')=='1'
TZ=ZoneInfo('America/Merida')
def today(): return datetime.now(TZ).date()
def now(): return datetime.now(TZ).isoformat(timespec='seconds')
def esc(s): return html.escape(str(s if s is not None else ''),quote=True)
def d(s): return date.fromisoformat(s)
def anniversary(start,n):
    y=start.year+n; return date(y,start.month,min(start.day,monthrange(y,start.month)[1]))
def years(start,at): return max(0,at.year-start.year-int(anniversary(start,at.year-start.year)>at))
def entitlement(n): return 0 if n<=0 else 10+2*n if n<=5 else 22+2*((n-6)//5)
def plusmonths(dt,n):
    y,m=divmod(dt.year*12+dt.month-1+n,12); m+=1; return date(y,m,min(dt.day,monthrange(y,m)[1]))
def password(p):
    salt=secrets.token_hex(16); return salt+'$'+hashlib.pbkdf2_hmac('sha256',p.encode(),salt.encode(),310000).hex()
def verify(p,stored):
    try:
        salt,digest=stored.split('$'); return hmac.compare_digest(digest,hashlib.pbkdf2_hmac('sha256',p.encode(),salt.encode(),310000).hex())
    except Exception: return False
@contextmanager
def db():
    os.makedirs(os.path.dirname(os.path.abspath(DB)),exist_ok=True)
    c=sqlite3.connect(DB,timeout=30); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA busy_timeout=30000')
    try:
        yield c; c.commit()
    except: c.rollback(); raise
    finally: c.close()
def init():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS employees(id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, name TEXT NOT NULL, company TEXT NOT NULL, branch TEXT NOT NULL, job TEXT DEFAULT '', hire TEXT NOT NULL, cutoff TEXT NOT NULL, opening INTEGER NOT NULL DEFAULT 0, schedule TEXT NOT NULL DEFAULT '012345', role TEXT NOT NULL DEFAULT 'employee', supervisor INTEGER REFERENCES employees(id), username TEXT UNIQUE NOT NULL COLLATE NOCASE, password TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, must_change INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, employee INTEGER NOT NULL REFERENCES employees(id), csrf TEXT NOT NULL, expires TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY, employee INTEGER NOT NULL REFERENCES employees(id), start TEXT NOT NULL, end TEXT NOT NULL, days INTEGER NOT NULL, reason TEXT DEFAULT '', status TEXT NOT NULL, created TEXT NOT NULL, supervisor_note TEXT DEFAULT '', admin_note TEXT DEFAULT '', updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS adjustments(id INTEGER PRIMARY KEY, employee INTEGER REFERENCES employees(id), amount INTEGER NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL, actor INTEGER REFERENCES employees(id));
        CREATE TABLE IF NOT EXISTS holidays(day TEXT NOT NULL, company TEXT NOT NULL DEFAULT '', description TEXT NOT NULL, PRIMARY KEY(day,company));
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, actor INTEGER REFERENCES employees(id), action TEXT NOT NULL, detail TEXT NOT NULL, created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS requests_emp ON requests(employee,status);
        CREATE TABLE IF NOT EXISTS login_attempts(key TEXT PRIMARY KEY, count INTEGER NOT NULL, until TEXT NOT NULL);
        ''')
        if not c.execute('SELECT 1 FROM employees').fetchone():
            p=os.environ.get('ADMIN_PASSWORD')
            if not p or len(p)<12: raise RuntimeError('Configura ADMIN_PASSWORD con al menos 12 caracteres antes del primer inicio.')
            t=today().isoformat(); c.execute('INSERT INTO employees(code,name,company,branch,hire,cutoff,role,username,password,must_change) VALUES(?,?,?,?,?,?,?,?,?,?)',('ADMIN','Administración RH','Grupo Pinos','Corporativo',t,t,'admin',os.environ.get('ADMIN_USER','admin'),password(p),1))
def audit(c,u,action,detail): c.execute('INSERT INTO audit(actor,action,detail,created) VALUES(?,?,?,?)',(u['id'],action,detail,now()))
def query(c,sql,args=()): return c.execute(sql,args).fetchall()
def getemp(c,i): return c.execute('SELECT * FROM employees WHERE id=?',(i,)).fetchone()
PENDING=('Pendiente jefe','Pendiente RH')
APPROVED=('Autorizada',)
def stats(c,e,at=None):
    at=at or today(); hire=d(e['hire']); cutoff=d(e['cutoff']); age=years(hire,at)
    accrual=[(anniversary(hire,n),entitlement(n)) for n in range(1,age+1) if cutoff<anniversary(hire,n)<=at]
    adj=c.execute('SELECT COALESCE(SUM(amount),0) FROM adjustments WHERE employee=?',(e['id'],)).fetchone()[0]
    rs=query(c,'SELECT status,days,start,end FROM requests WHERE employee=?',(e['id'],))
    approved=sum(r['days'] for r in rs if r['status']=='Autorizada'); reserved=sum(r['days'] for r in rs if r['status'] in PENDING)
    used=sum(r['days'] for r in rs if r['status']=='Autorizada' and d(r['end'])<at)
    total=e['opening']+sum(v for _,v in accrual)+adj
    nxt=anniversary(hire,age+1); last=anniversary(hire,age) if age else None
    return dict(age=age,annual=entitlement(age),next=nxt,nextdays=entitlement(age+1),total=total,approved=approved,reserved=reserved,used=used,balance=total-approved,available=total-approved-reserved,last=last,deadline=plusmonths(last,6) if last else None,accrual=accrual,adjustments=adj)
def statutory_holidays(y):
    def nth(m,w,n):
        a=date(y,m,1); return a+timedelta(days=(w-a.weekday())%7+7*(n-1))
    dates={date(y,1,1),nth(2,0,1),nth(3,0,3),date(y,5,1),date(y,9,16),nth(11,0,3),date(y,12,25)}
    if (y-2024)%6==0 and y>=2024: dates.add(date(y,10,1))
    return dates
def workdays(c,e,a,b):
    if b<a or (b-a).days>366: raise ValueError('El intervalo debe ser válido y no exceder 367 días naturales.')
    holidays={d(r['day']) for r in query(c,'SELECT day FROM holidays WHERE company IN (?,?) AND day BETWEEN ? AND ?',('',e['company'],a.isoformat(),b.isoformat()))}
    for y in range(a.year,b.year+1): holidays |= statutory_holidays(y)
    return sum(str((a+timedelta(days=i)).weekday()) in e['schedule'] and a+timedelta(days=i) not in holidays for i in range((b-a).days+1))
CSS='''*{box-sizing:border-box}body{margin:0;background:#f4f6f5;color:#182c27;font:15px system-ui,Segoe UI,sans-serif}a{color:#176b50;text-decoration:none}header{background:#153b31;color:white;padding:17px 5%;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}header a{color:white}header b{font-size:20px;letter-spacing:.4px}nav{background:white;padding:12px 5%;display:flex;gap:20px;flex-wrap:wrap;border-bottom:1px solid #e1e8e5}main{max-width:1350px;margin:auto;padding:28px 4% 60px}h1{font-size:29px;margin:0 0 7px}h2{font-size:19px;margin:0 0 15px}h3{font-size:15px}p{line-height:1.5}.muted,small{color:#60736b}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:14px;margin:20px 0}.card,section{background:white;border:1px solid #e0e8e4;border-radius:13px;padding:20px;margin-bottom:16px}.card{margin:0}.metric{font-size:31px;font-weight:750;color:#175e47;margin:8px 0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:16px}label{display:block;font-weight:600;font-size:13px;margin-bottom:5px}input,select,textarea{width:100%;padding:10px 11px;border:1px solid #c9d6d0;border-radius:7px;background:white;font:inherit;color:inherit;margin-bottom:12px}input[type=checkbox]{width:auto}button,.btn{display:inline-block;background:#176b50;color:white;border:0;border-radius:7px;padding:10px 15px;font:600 14px system-ui;cursor:pointer;text-decoration:none}button.secondary,.btn.secondary{background:#e5eee9;color:#174c3b}button.danger{background:#a33d36}form.inline{display:inline}form.inline button{margin:2px}.tablewrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px;white-space:nowrap}th{text-align:left;color:#52665d;background:#f2f6f4}th,td{padding:11px 10px;border-bottom:1px solid #e4ebe7}td.wrap{white-space:normal;min-width:180px}.pill{background:#e8eee9;color:#38594a;padding:5px 9px;border-radius:20px;font-size:12px;font-weight:600}.pill.ok{background:#d9f1e3;color:#14633e}.pill.wait{background:#fff1d6;color:#80510c}.pill.no{background:#fce3e0;color:#9d3429}.notice{background:#e5f2eb;border-left:4px solid #237454;padding:12px 15px;border-radius:6px;margin:12px 0}.error{background:#fce7e4;border-left-color:#ad3930}.login{max-width:440px;margin:9vh auto}.right{text-align:right}.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}.logo{display:flex;gap:10px;align-items:center}.logo span{background:#e8f0e8;color:#174c3b;border-radius:9px;padding:8px;font-weight:800}.actions{display:flex;gap:8px;flex-wrap:wrap}.warn{color:#9a5c13}footer{color:#718179;font-size:12px;margin-top:20px} @media(max-width:600px){main{padding:18px 3%}nav{gap:12px;font-size:13px}section{padding:14px}.metric{font-size:25px}}'''
def field(name,label,value='',typ='text',required=True,extra=''):
    return f'<div><label for="{name}">{esc(label)}</label><input id="{name}" name="{name}" type="{typ}" value="{esc(value)}" {"required" if required else ""} {extra}></div>'
def select(name,label,opts,value=''):
    return f'<div><label>{esc(label)}</label><select name="{name}">'+''.join(f'<option value="{esc(k)}" {"selected" if str(k)==str(value) else ""}>{esc(v)}</option>' for k,v in opts)+'</select></div>'
def form(cs,action,body,button='Guardar',cls=''):
    return f'<form method="post" action="{action}" class="{cls}"><input type="hidden" name="csrf" value="{esc(cs)}">{body}<button>{esc(button)}</button></form>'
def hidden(k,v): return f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">'
def pill(s): return f'<span class="pill {"ok" if s=="Autorizada" else "wait" if s in PENDING else "no"}">{esc(s)}</span>'
def metric(label,value,sub=''): return f'<div class="card"><small>{esc(label)}</small><div class="metric">{esc(value)}</div><small>{esc(sub)}</small></div>'
def table(headers,rows): return '<div class="tablewrap"><table><thead><tr>'+''.join(f'<th>{esc(x)}</th>' for x in headers)+'</tr></thead><tbody>'+(''.join('<tr>'+''.join(f'<td>{x}</td>' for x in r)+'</tr>' for r in rows) if rows else f'<tr><td colspan="{len(headers)}" class="muted">Sin registros</td></tr>')+'</tbody></table></div>'
def page(title,body,u=None,cs='',msg='',error=False):
    nav=''; head=''
    if u:
        links=[('/','Inicio'),('/solicitudes','Solicitudes'),('/calendario','Calendario'),('/cuenta','Mi cuenta')]
        if u['role']=='admin': links[1:1]=[('/personal','Personal'),('/festivos','Días inhábiles'),('/auditoria','Bitácora')]
        nav='<nav>'+''.join(f'<a href="{a}">{b}</a>' for a,b in links)+'</nav>'
        head=f'<div class="actions"><span>{esc(u["name"])} · {esc({"admin":"RH / Administración","supervisor":"Jefatura","employee":"Colaborador"}[u["role"]])}</span>{form(cs,"/salir","","Salir","inline")}</div>'
    return f'<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)} | Vacaciones Grupo Pinos</title><style>{CSS}</style></head><body><header><div class="logo"><span>GP</span><b>Grupo Pinos · Vacaciones</b></div>{head}</header>{nav}<main>{("<div class=\"notice "+("error" if error else "")+"\">"+esc(msg)+"</div>") if msg else ""}{body}<footer>Portal de vacaciones · México · Control interno</footer></main></body></html>'
def redirect(url,msg=''): return ('303 See Other',[('Location',url+('?' if '?' not in url else '&')+urlencode({'msg':msg}) if msg else url)],b'')
def response(body,status='200 OK',headers=None): return (status,[('Content-Type','text/html; charset=utf-8')]+(headers or []),body.encode() if isinstance(body,str) else body)
def csv_response(name,headers,rows):
    out=io.StringIO(); w=csv.writer(out); w.writerow(headers)
    def safe(v):
        s=str(v if v is not None else ''); return "'"+s if s[:1] in ('=','+','-','@','\t','\r') and not isinstance(v,(int,float)) else s
    for r in rows: w.writerow([safe(v) for v in r])
    return ('200 OK',[('Content-Type','text/csv; charset=utf-8'),('Content-Disposition',f'attachment; filename="{name}"')],('\ufeff'+out.getvalue()).encode())
def emp_form(c,cs,e=None):
    v=lambda k,default='': e[k] if e else default
    supervisors=[('','Sin jefe asignado')]+[(r['id'],r['name']) for r in query(c,"SELECT id,name FROM employees WHERE role IN ('supervisor','admin') AND active=1 ORDER BY name") if not e or r['id']!=e['id']]
    body='<div class="grid">'+field('code','Número de empleado',v('code'))+field('name','Nombre completo',v('name'))+field('company','Razón social',v('company'))+field('branch','Sucursal',v('branch'))+field('job','Puesto',v('job'),required=False)+field('hire','Fecha de ingreso / antigüedad reconocida',v('hire'),'date')+field('cutoff','Fecha de corte del saldo inicial',v('cutoff',today().isoformat()),'date',extra=('readonly' if e else ''))+field('opening','Saldo inicial pendiente (días)',v('opening',0),'number',extra='min="0" '+('readonly' if e else ''))+select('schedule','Jornada habitual',[('01234','Lunes a viernes'),('012345','Lunes a sábado'),('123456','Martes a domingo'),('012346','Domingo a viernes'),('0123456','Todos los días (revisar descansos)')],v('schedule','012345'))+select('role','Perfil',[('employee','Colaborador'),('supervisor','Jefatura'),('admin','RH / Administración')],v('role','employee'))+select('supervisor','Jefe directo',supervisors,v('supervisor') or '')+field('username','Usuario',v('username'))+field('password','Contraseña temporal (mín. 12 caracteres)','',typ='password',required=not e,extra='minlength="12" autocomplete="new-password"')+select('active','Estado',[(1,'Activo'),(0,'Inactivo')],v('active',1))+'</div>'
    if e: body+=hidden('id',e['id'])+'<p class="muted">Para corregir saldos usa Ajustes. La fecha de corte y el saldo inicial quedan protegidos.</p>'
    else: body+='<p class="muted">Captura los días que realmente quedaban disponibles a la fecha de corte, incluyendo los periodos anteriores. Los aniversarios posteriores se acreditan automáticamente.</p>'
    return form(cs,'/personal/guardar',body,'Guardar colaborador')
def save_emp(c,u,f):
    eid=int(f.get('id') or 0); e=getemp(c,eid) if eid else None
    if eid and not e: raise ValueError('Colaborador no encontrado.')
    code,name,company,branch,job,hire,username=[f.get(k,'').strip() for k in ('code','name','company','branch','job','hire','username')]
    if not all((code,name,company,branch,hire,username)): raise ValueError('Completa los datos obligatorios.')
    cutoff=e['cutoff'] if e else f.get('cutoff',''); opening=e['opening'] if e else int(f.get('opening','0'))
    if d(hire)>d(cutoff) or d(cutoff)>today() or opening<0: raise ValueError('Verifica las fechas y el saldo inicial; el corte no puede ser futuro ni anterior al ingreso.')
    if e and hire!=e['hire'] and c.execute('SELECT 1 FROM requests WHERE employee=?',(eid,)).fetchone(): raise ValueError('No se permite modificar la antigüedad cuando existen solicitudes; requiere revisión de migración.')
    role=f.get('role','employee'); schedule=f.get('schedule','012345'); sup=int(f['supervisor']) if f.get('supervisor') else None; active=int(f.get('active','1')); pw=f.get('password','')
    if role not in ('employee','supervisor','admin') or schedule not in ('01234','012345','123456','012346','0123456') or active not in (0,1): raise ValueError('Configuración inválida.')
    if sup:
        s=getemp(c,sup)
        if not s or s['role'] not in ('supervisor','admin') or not s['active'] or sup==eid: raise ValueError('Jefe inválido.')
    if eid==u['id'] and (role!='admin' or not active): raise ValueError('No puedes retirar tu propio acceso administrativo.')
    if (not e or pw) and len(pw)<12: raise ValueError('La contraseña debe tener al menos 12 caracteres.')
    args=(code,name,company,branch,job,hire,cutoff,opening,schedule,role,sup,username,active)
    if e:
        c.execute('UPDATE employees SET code=?,name=?,company=?,branch=?,job=?,hire=?,cutoff=?,opening=?,schedule=?,role=?,supervisor=?,username=?,active=? WHERE id=?',args+(eid,))
        if pw: c.execute('UPDATE employees SET password=?,must_change=1 WHERE id=?',(password(pw),eid)); c.execute('DELETE FROM sessions WHERE employee=?',(eid,))
        if not active: c.execute('DELETE FROM sessions WHERE employee=?',(eid,))
    else: c.execute('INSERT INTO employees(code,name,company,branch,job,hire,cutoff,opening,schedule,role,supervisor,username,active,password) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',args+(password(pw),))
    audit(c,u,'Personal actualizado' if e else 'Alta de personal',code+' · '+name)

def request_rows(c,u,cs,only=None):
    sql='SELECT r.*,e.name,e.company,e.branch,e.supervisor FROM requests r JOIN employees e ON e.id=r.employee'; params=[]; cond=[]
    if u['role']=='employee': cond.append('r.employee=?'); params.append(u['id'])
    elif u['role']=='supervisor': cond.append('(r.employee=? OR e.supervisor=?)'); params.extend([u['id'],u['id']])
    if only: cond.append('r.employee=?'); params.append(only)
    rows=query(c,sql+(' WHERE '+' AND '.join(cond) if cond else '')+' ORDER BY r.id DESC',params)
    out=[]
    for r in rows:
        acts=''; can=(u['role']=='admin' and r['status'] in PENDING) or (u['role']=='supervisor' and r['supervisor']==u['id'] and r['status']=='Pendiente jefe' and r['employee']!=u['id'])
        if can:
            acts+=f'<a class="btn secondary" href="/solicitud?id={r["id"]}">Revisar</a> '
        if r['status'] in PENDING and r['employee']==u['id'] or u['role']=='admin' and r['status']=='Autorizada' and d(r['start'])>today():
            acts+=form(cs,'/solicitud/accion',hidden('id',r['id'])+hidden('action','cancel'),'Cancelar','inline')
        out.append([f'#{r["id"]}',esc(r['name']),esc(r['company']),esc(r['branch']),esc(r['start']),esc(r['end']),str(r['days']),pill(r['status']),esc(r['reason'])+('<br><small>Jefatura: '+esc(r['supervisor_note'])+'</small>' if r['supervisor_note'] else '')+('<br><small>RH: '+esc(r['admin_note'])+'</small>' if r['admin_note'] else ''),acts or '—'])
    return table(['Folio','Colaborador','Empresa','Sucursal','Inicio','Fin','Días','Estado','Comentario','Acciones'],out)
def employee_cards(s): return '<div class="cards">'+metric('Saldo disponible',s['available'],'Días para nuevas solicitudes')+metric('En trámite',s['reserved'],'Días reservados')+metric('Autorizados',s['approved'],'Desde la carga inicial')+metric('Próximo aniversario',s['next'].strftime('%d/%m/%Y'),f'+{s["nextdays"]} días')+'</div>'
def employee_view(c,e,cs):
    s=stats(c,e); return employee_cards(s)+f'<section><h2>Mi antigüedad</h2><div class="grid"><div><small>Fecha de ingreso</small><p>{esc(e["hire"])}</p></div><div><small>Años cumplidos</small><p>{s["age"]}</p></div><div><small>Días anuales según LFT</small><p>{s["annual"]}</p></div><div><small>Fecha límite de concesión del último aniversario</small><p>{esc(s["deadline"] or "—")}</p></div></div><p class="muted">Saldo contable: {s["balance"]} días; el saldo disponible descuenta también solicitudes pendientes. Los saldos no se eliminan automáticamente.</p></section>'
def login_page(msg=''):
    return page('Iniciar sesión','<section class="login"><h1>Bienvenido</h1><p class="muted">Consulta tu saldo y solicita vacaciones desde cualquier dispositivo.</p><form method="post" action="/entrar">'+field('username','Usuario',extra='autocomplete="username"')+field('password','Contraseña',typ='password',extra='autocomplete="current-password"')+'<button>Iniciar sesión</button></form></section>',msg=msg,error=bool(msg))
def handle(c,env):
    path=env.get('PATH_INFO','/'); method=env.get('REQUEST_METHOD','GET'); q={k:v[-1] for k,v in parse_qs(env.get('QUERY_STRING','')).items()}; f={}
    if method=='POST':
        size=int(env.get('CONTENT_LENGTH') or 0)
        if size>2_000_000: return response('Solicitud demasiado grande','413 Payload Too Large')
        f={k:v[-1] for k,v in parse_qs(env['wsgi.input'].read(size).decode('utf-8'),keep_blank_values=True).items()}
    ck=SimpleCookie(); ck.load(env.get('HTTP_COOKIE','')); token=ck['gp_session'].value if 'gp_session' in ck else ''; session=c.execute('SELECT * FROM sessions WHERE token=? AND expires>?',(token,now())).fetchone(); u=getemp(c,session['employee']) if session else None; cs=session['csrf'] if session else ''
    if u and not u['active']: u=None
    if path=='/health' and method=='GET': return response('OK')
    if path=='/entrar' and method=='POST':
        c.execute('BEGIN IMMEDIATE')
        userkey='user:'+f.get('username','').strip().casefold()[:150]
        ipkey='ip:'+env.get('REMOTE_ADDR','unknown')[:100]
        c.execute('DELETE FROM login_attempts WHERE until<=?',(now(),))
        for key,limit in ((userkey,8),(ipkey,40)):
            attempt=c.execute('SELECT count FROM login_attempts WHERE key=?',(key,)).fetchone()
            if attempt and attempt['count']>=limit: return response(login_page('Demasiados intentos. Intenta nuevamente en 15 minutos.'),'429 Too Many Requests')
        e=c.execute('SELECT * FROM employees WHERE username=? AND active=1',(f.get('username','').strip(),)).fetchone()
        if not e or not verify(f.get('password',''),e['password']):
            for key in (userkey,ipkey): c.execute('INSERT INTO login_attempts VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET count=count+1',(key,1,(datetime.now(TZ)+timedelta(minutes=15)).isoformat(timespec='seconds')))
            return response(login_page('Usuario o contraseña incorrectos.'),'401 Unauthorized')
        c.execute('DELETE FROM login_attempts WHERE key=?',(userkey,))
        token=secrets.token_urlsafe(32); cs=secrets.token_urlsafe(32); c.execute('DELETE FROM sessions WHERE expires<=?',(now(),)); c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(token,e['id'],cs,(datetime.now(TZ)+timedelta(hours=12)).isoformat(timespec='seconds')))
        s,h,b=redirect('/cuenta' if e['must_change'] else '/'); h.append(('Set-Cookie',f'gp_session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200'+('; Secure' if SECURE else ''))); return s,h,b
    if not u: return response(login_page())
    if method=='POST':
        if not hmac.compare_digest(f.get('csrf',''),cs): return response(page('Error','<p>Sesión inválida. Recarga la página.</p>',u,cs),'403 Forbidden')
        c.execute('BEGIN IMMEDIATE')
    if path=='/salir' and method=='POST':
        c.execute('DELETE FROM sessions WHERE token=?',(token,)); s,h,b=redirect('/'); h.append(('Set-Cookie','gp_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0'+('; Secure' if SECURE else ''))); return s,h,b
    if u['must_change'] and path not in ('/cuenta','/cuenta/guardar'): return redirect('/cuenta','Cambia tu contraseña temporal antes de continuar.')
    if path=='/cuenta/guardar' and method=='POST':
        if not verify(f.get('old',''),u['password']): raise ValueError('Contraseña actual incorrecta.')
        p=f.get('new','')
        if len(p)<12 or p!=f.get('confirm') or verify(p,u['password']): raise ValueError('Usa una contraseña nueva de al menos 12 caracteres y confírmala.')
        c.execute('UPDATE employees SET password=?,must_change=0 WHERE id=?',(password(p),u['id'])); c.execute('DELETE FROM sessions WHERE employee=? AND token<>?',(u['id'],token)); audit(c,u,'Cambio de contraseña',u['code']); return redirect('/','Contraseña actualizada.')
    if path=='/cuenta':
        body='<h1>Mi cuenta</h1><section><h2>Cambiar contraseña</h2>'+form(cs,'/cuenta/guardar',field('old','Contraseña actual',typ='password')+field('new','Nueva contraseña',typ='password',extra='minlength="12"')+field('confirm','Confirmar contraseña',typ='password'), 'Actualizar contraseña')+'</section>'
    elif path=='/':
        if u['role']=='admin':
            es=query(c,"SELECT * FROM employees WHERE active=1 AND code<>'ADMIN' ORDER BY name"); ss=[(e,stats(c,e)) for e in es]; pend=c.execute("SELECT COUNT(*) FROM requests WHERE status IN ('Pendiente jefe','Pendiente RH')").fetchone()[0]
            body='<h1>Panel de Recursos Humanos</h1><p class="muted">Control consolidado por razón social y sucursal.</p><div class="cards">'+metric('Personal activo',len(es))+metric('Días disponibles',sum(s['available'] for e,s in ss))+metric('Solicitudes pendientes',pend)+metric('Aniversarios próximos',sum(0<=(s['next']-today()).days<=30 for e,s in ss),'Próximos 30 días')+'</div>'
            body+='<div class="grid2"><section><h2>Próximos aniversarios</h2>'+table(['Nombre','Sucursal','Fecha','Días nuevos'],[[esc(e['name']),esc(e['branch']),esc(s['next']),str(s['nextdays'])] for e,s in sorted(ss,key=lambda x:x[1]['next']) if (s['next']-today()).days<=60])+'</section><section><h2>Revisión de concesión</h2><p class="muted">Alerta orientativa: verifica los días pendientes por periodo antes del plazo de seis meses.</p>'+table(['Nombre','Saldo','Fecha de referencia'],[[esc(e['name']),str(s['balance']),esc(s['deadline'])] for e,s in ss if s['deadline'] and s['balance']>0 and (s['deadline']-today()).days<=30])+'</section></div><section><h2>Solicitudes recientes</h2>'+request_rows(c,u,cs)+'</section>'
        else:
            body=f'<h1>Hola, {esc(u["name"])}</h1><p class="muted">{esc(u["company"])} · {esc(u["branch"])}</p>'+employee_view(c,u,cs)+'<section><h2>Solicitar vacaciones</h2>'+form(cs,'/solicitar','<div class="grid">'+field('start','Primer día',typ='date',extra=f'min="{today()}"')+field('end','Último día',typ='date',extra=f'min="{today()}"')+'</div><label>Comentario (opcional)</label><textarea name="reason" maxlength="500"></textarea><p class="muted">Se cuentan únicamente los días de tu jornada, excluyendo descansos y festivos configurados. El servidor confirma el total.</p>','Enviar solicitud')+'</section><section><h2>Historial</h2>'+request_rows(c,u,cs)+'</section>'
    elif path=='/solicitar' and method=='POST':
        if u['role']=='admin': raise ValueError('Usa una cuenta de colaborador para solicitar vacaciones.')
        a,b=d(f.get('start','')),d(f.get('end','')); n=workdays(c,u,a,b); s=stats(c,u)
        if a<today() or n<=0: raise ValueError('Selecciona fechas futuras o de hoy con al menos un día laborable.')
        if n>s['available']: raise ValueError(f'Saldo insuficiente. Disponibles: {s["available"]}; solicitados: {n}.')
        if c.execute("SELECT 1 FROM requests WHERE employee=? AND status IN ('Pendiente jefe','Pendiente RH','Autorizada') AND start<=? AND end>=?",(u['id'],b.isoformat(),a.isoformat())).fetchone(): raise ValueError('Las fechas se cruzan con otra solicitud vigente.')
        sup=getemp(c,u['supervisor']) if u['supervisor'] else None; status='Pendiente jefe' if sup and sup['active'] and sup['role']=='supervisor' else 'Pendiente RH'
        cur=c.execute('INSERT INTO requests(employee,start,end,days,reason,status,created,updated) VALUES(?,?,?,?,?,?,?,?)',(u['id'],a.isoformat(),b.isoformat(),n,f.get('reason','')[:500],status,now(),now())); audit(c,u,'Solicitud creada',f'Folio {cur.lastrowid}, {n} días'); return redirect('/','Solicitud registrada. Los días quedaron reservados.')
    elif path=='/solicitudes': body='<h1>Solicitudes de vacaciones</h1><p class="muted">Seguimiento y autorizaciones según tu perfil.</p><section>'+request_rows(c,u,cs)+'</section>'
    elif path=='/solicitud' or path=='/solicitud/accion':
        r=c.execute('SELECT r.*,e.supervisor,e.name FROM requests r JOIN employees e ON e.id=r.employee WHERE r.id=?',(int((f if method=='POST' else q).get('id','0')),)).fetchone()
        if not r: raise ValueError('Solicitud no encontrada.')
        review=(u['role']=='admin' and r['status'] in PENDING) or (u['role']=='supervisor' and r['supervisor']==u['id'] and r['status']=='Pendiente jefe' and r['employee']!=u['id'])
        if method=='POST':
            action=f.get('action'); note=f.get('note','').strip()[:500]
            if action=='cancel' and ((r['employee']==u['id'] and r['status'] in PENDING) or (u['role']=='admin' and r['status']=='Autorizada' and d(r['start'])>today())): new='Cancelada'; col='admin_note' if u['role']=='admin' else 'supervisor_note'
            elif review and action in ('approve','reject'):
                if action=='reject' and not note: raise ValueError('Captura el motivo del rechazo.')
                new='Rechazada' if action=='reject' else ('Pendiente RH' if u['role']=='supervisor' else 'Autorizada'); col='supervisor_note' if u['role']=='supervisor' else 'admin_note'
                if new=='Autorizada' and stats(c,getemp(c,r['employee']))['available']<0: raise ValueError('El saldo ya no es suficiente; revisa los ajustes.')
            else: return response(page('Acceso denegado','<p>No tienes permiso para esta acción.</p>',u,cs),'403 Forbidden')
            c.execute(f'UPDATE requests SET status=?,{col}=?,updated=? WHERE id=?',(new,note,now(),r['id'])); audit(c,u,'Solicitud '+new,f'Folio {r["id"]} · {note}'); return redirect('/solicitudes','Solicitud actualizada: '+new)
        if not review: return response(page('Acceso denegado','<p>No tienes permiso.</p>',u,cs),'403 Forbidden')
        body=f'<h1>Revisar solicitud #{r["id"]}</h1><section><h2>{esc(r["name"])}</h2><p>{esc(r["start"])} a {esc(r["end"])} · {r["days"]} días · {pill(r["status"])}</p><p>Comentario: {esc(r["reason"])}</p><p>Jefatura: {esc(r["supervisor_note"])}</p>'+form(cs,'/solicitud/accion',hidden('id',r['id'])+'<label>Comentario / motivo</label><textarea name="note" maxlength="500"></textarea>'+select('action','Resolución',[('approve','Autorizar'),('reject','Rechazar')]),'Confirmar resolución')+'</section>'
    elif path=='/calendario':
        sql="SELECT r.*, e.name,e.branch FROM requests r JOIN employees e ON e.id=r.employee WHERE r.status='Autorizada' AND r.end>=?"; args=[today().isoformat()]
        if u['role']=='employee': sql+=' AND r.employee=?'; args.append(u['id'])
        elif u['role']=='supervisor': sql+=' AND (r.employee=? OR e.supervisor=?)'; args.extend([u['id'],u['id']])
        body='<h1>Calendario de ausencias</h1><p class="muted">Próximas vacaciones autorizadas.</p><section>'+table(['Colaborador','Sucursal','Inicio','Fin','Días'],[[esc(r['name']),esc(r['branch']),esc(r['start']),esc(r['end']),str(r['days'])] for r in query(c,sql+' ORDER BY r.start',args)])+'</section>'
    elif u['role']!='admin': return response(page('Acceso denegado','<p>No tienes permiso.</p>',u,cs),'403 Forbidden')
    elif path=='/personal':
        search=q.get('q','').strip(); es=query(c,"SELECT * FROM employees WHERE code<>'ADMIN' ORDER BY name"); es=[e for e in es if not search or search.casefold() in ' '.join(str(e[k]) for k in ('name','company','branch','code')).casefold()]
        out=[]
        for e in es:
            s=stats(c,e); out.append([esc(e['code']),f'<a href="/personal/ficha?id={e["id"]}">{esc(e["name"])}</a>',esc(e['company']),esc(e['branch']),esc(e['hire']),str(s['age']),str(s['annual']),str(s['balance']),str(s['reserved']),str(s['available']),esc(s['next']),str(s['nextdays']),'Activo' if e['active'] else 'Inactivo'])
        body='<div class="top"><h1>Base de personal</h1><div class="actions"><a class="btn" href="/personal/nuevo">+ Alta de personal</a><a class="btn secondary" href="/personal/importar">Importar CSV</a><a class="btn secondary" href="/exportar">Exportar saldos</a></div></div><section><form method="get"><div class="actions"><input name="q" placeholder="Buscar empleado, empresa o sucursal" value="'+esc(search)+'" style="max-width:420px"><button>Buscar</button></div></form>'+table(['No.','Nombre','Razón social','Sucursal','Ingreso','Antig.','LFT anual','Saldo','Reservados','Disponible','Próx. aniversario','Nuevos días','Estado'],out)+'</section>'
    elif path=='/personal/nuevo': body='<h1>Alta de colaborador</h1><section>'+emp_form(c,cs)+'</section>'
    elif path=='/personal/guardar' and method=='POST': save_emp(c,u,f); return redirect('/personal','Datos guardados.')
    elif path=='/personal/ficha':
        e=getemp(c,int(q.get('id','0')))
        if not e: raise ValueError('Colaborador no encontrado.')
        s=stats(c,e); body=f'<h1>{esc(e["name"])}</h1><p class="muted">{esc(e["company"])} · {esc(e["branch"])}</p>'+employee_view(c,e,cs)+'<div class="grid2"><section><h2>Movimientos de saldo</h2>'+table(['Concepto','Fecha','Días'],[['Saldo inicial',esc(e['cutoff']),str(e['opening'])]]+[['Aniversario',esc(a),str(v)] for a,v in s['accrual']]+[[esc(r['reason']),esc(r['created'][:10]),str(r['amount'])] for r in query(c,'SELECT * FROM adjustments WHERE employee=? ORDER BY id',(e['id'],))]+[['Vacaciones autorizadas','',str(-s['approved'])]])+'</section><section><h2>Ajuste de saldo</h2>'+form(cs,'/personal/ajuste',hidden('id',e['id'])+field('amount','Días (+ o −)',typ='number')+field('reason','Justificación'),'Registrar ajuste')+'</section></div><section><h2>Datos del colaborador</h2>'+emp_form(c,cs,e)+'</section><section><h2>Historial de solicitudes</h2>'+request_rows(c,u,cs,e['id'])+'</section>'
    elif path=='/personal/ajuste' and method=='POST':
        e=getemp(c,int(f.get('id','0'))); n=int(f.get('amount','0')); reason=f.get('reason','').strip()
        if not e or not n or not reason or stats(c,e)['available']+n<0: raise ValueError('Ajuste inválido o deja saldo disponible negativo.')
        c.execute('INSERT INTO adjustments(employee,amount,reason,created,actor) VALUES(?,?,?,?,?)',(e['id'],n,reason[:500],now(),u['id'])); audit(c,u,'Ajuste de saldo',f'{e["code"]}: {n} · {reason}'); return redirect('/personal/ficha?id='+str(e['id']),'Ajuste registrado.')
    elif path=='/personal/importar':
        body='<h1>Importación masiva</h1><section><p>Descarga la plantilla, llénala en Excel, guárdala como CSV UTF-8 y selecciona el archivo. Se crean usuarios nuevos; las contraseñas se deben cambiar al ingresar. La operación es atómica.</p><a class="btn secondary" href="/plantilla">Descargar plantilla CSV</a><p><label>Archivo CSV</label><input type="file" accept=".csv,text/csv" id="filecsv"></p>'+form(cs,'/personal/importar/guardar','<label>Contenido CSV (también puedes pegarlo directamente)</label><textarea id="csvdata" name="csv" required rows="12"></textarea>','Importar personal')+'''<script>document.getElementById('filecsv').addEventListener('change',async e=>{const f=e.target.files[0];if(f)document.getElementById('csvdata').value=await f.text()});</script></section>'''
    elif path=='/plantilla': return csv_response('plantilla_personal.csv',['code','name','company','branch','job','hire','cutoff','opening','schedule','role','username','password'],[])
    elif path=='/personal/importar/guardar' and method=='POST':
        raw=f.get('csv','').lstrip('\ufeff'); dialect=csv.Sniffer().sniff(raw[:4096],delimiters=',;\t'); reader=csv.DictReader(io.StringIO(raw),dialect=dialect); count=0
        for line,r in enumerate(reader,2):
            if not any(r.values()): continue
            try: save_emp(c,u,{k:(v or '').strip() for k,v in r.items() if k}); count+=1
            except (ValueError,sqlite3.IntegrityError) as ex: raise ValueError(f'Fila {line}: {ex}')
        if not count: raise ValueError('No hay registros para importar.')
        return redirect('/personal',f'{count} colaboradores importados.')
    elif path=='/exportar':
        rows=[]
        for e in query(c,"SELECT * FROM employees WHERE code<>'ADMIN' ORDER BY company,branch,name"):
            s=stats(c,e); rows.append([e['code'],e['name'],e['company'],e['branch'],e['job'],e['hire'],e['cutoff'],e['opening'],s['age'],s['annual'],s['total'],s['approved'],s['reserved'],s['balance'],s['available'],s['next'],s['nextdays'],s['deadline'],e['active']])
        return csv_response('saldos_vacaciones.csv',['Numero','Nombre','Razon social','Sucursal','Puesto','Ingreso','Corte','Saldo inicial','Antiguedad','Dias LFT','Total acreditado','Autorizados','Reservados','Saldo contable','Disponible','Proximo aniversario','Dias nuevos','Limite referencia','Activo'],rows)
    elif path=='/festivos':
        body='<h1>Días inhábiles</h1><section><p>Los descansos obligatorios federales de fecha fija o recurrente se calculan automáticamente. Agrega días electorales aplicables y festivos adicionales de cada empresa. Los cambios no modifican solicitudes ya registradas.</p>'+form(cs,'/festivos/guardar','<div class="grid">'+field('day','Fecha',typ='date')+field('company','Razón social (vacío = todas)',required=False)+field('description','Descripción')+'</div>','Agregar día')+'</section><section>'+table(['Fecha','Razón social','Descripción','Acción'],[[esc(r['day']),esc(r['company'] or 'Todas'),esc(r['description']),form(cs,'/festivos/eliminar',hidden('day',r['day'])+hidden('company',r['company']),'Quitar','inline')] for r in query(c,'SELECT * FROM holidays ORDER BY day')])+'</section>'
    elif path=='/festivos/guardar' and method=='POST':
        day=d(f['day']).isoformat(); company=f.get('company','').strip(); desc=f.get('description','').strip()
        if not desc: raise ValueError('Captura la descripción.')
        c.execute('INSERT OR REPLACE INTO holidays VALUES(?,?,?)',(day,company,desc)); audit(c,u,'Día inhábil agregado',day+' '+company); return redirect('/festivos','Día guardado.')
    elif path=='/festivos/eliminar' and method=='POST':
        c.execute('DELETE FROM holidays WHERE day=? AND company=?',(f['day'],f.get('company',''))); audit(c,u,'Día inhábil eliminado',f['day']); return redirect('/festivos','Día eliminado.')
    elif path=='/auditoria':
        body='<h1>Bitácora de movimientos</h1><section>'+table(['Fecha','Usuario','Acción','Detalle'],[[esc(r['created']),esc(r['name']),esc(r['action']),esc(r['detail'])] for r in query(c,'SELECT a.*, e.name FROM audit a LEFT JOIN employees e ON e.id=a.actor ORDER BY a.id DESC LIMIT 1000')])+'</section>'
    else: return response(page('No encontrado','<p>Página no encontrada.</p>',u,cs),'404 Not Found')
    return response(page('Portal',body,u,cs,q.get('msg','')))
def application(env,start_response):
    try:
        with db() as c: result=handle(c,env)
    except (ValueError,sqlite3.IntegrityError,KeyError,csv.Error) as ex:
        result=response(page('Revisar datos','<h1>No se pudo completar la operación</h1><p>'+esc(str(ex))+'</p><p><a href="/">Volver al inicio</a></p>'), '400 Bad Request')
    except Exception:
        traceback.print_exc(); result=response(page('Error','<h1>Error interno</h1><p>Contacta a Administración.</p>'),'500 Internal Server Error')
    status,headers,body=result; headers += [('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('X-Frame-Options','DENY'),('Referrer-Policy','same-origin'),('Content-Length',str(len(body)))]; start_response(status,headers); return [body]
if __name__=='__main__':
    init(); port=int(os.environ.get('PORT','8000')); print(f'Portal listo en http://127.0.0.1:{port}',flush=True)
    with make_server('0.0.0.0',port,application) as server: server.serve_forever()
