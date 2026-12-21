"""Load local .env without additional dependency, then start one server worker."""
import os
from pathlib import Path
p=Path(__file__).parent/'.env'
if p.exists():
    for line in p.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith('#') and '=' in line:
            k,v=line.split('=',1);os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))
import uvicorn
if __name__=='__main__':uvicorn.run('main:app',host='0.0.0.0',port=int(os.getenv('PORT','8000')))
