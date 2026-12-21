"""Start the loopback-only development API with the project's local settings."""
import os
from pathlib import Path
import uvicorn

def main():
    path=Path(__file__).resolve().parent.parent/'.env'
    if path.exists():
        for line in path.read_text().splitlines():
            line=line.strip()
            if not line or line.startswith('#') or '=' not in line:continue
            name,value=line.split('=',1)
            os.environ.setdefault(name.strip(),value.strip().strip('\"\''))
    uvicorn.run('main:app',host='127.0.0.1',port=8000)

if __name__=='__main__':main()
