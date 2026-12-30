import sqlite3, os, sys
from datetime import datetime
from app import DB
if not os.path.isfile(DB): raise SystemExit('No existe la base de datos en '+DB)
name=sys.argv[1] if len(sys.argv)>1 else 'vacaciones_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.db'
if os.path.exists(name): raise SystemExit('El archivo destino ya existe.')
with sqlite3.connect(DB) as source, sqlite3.connect(name) as target:
    source.backup(target)
print('Respaldo guardado:',name)
