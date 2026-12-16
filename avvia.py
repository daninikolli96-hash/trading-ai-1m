"""Installazione locale isolata. Eseguire con Python 3.11–3.13."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import venv

def main():
    if not (3,11)<=sys.version_info[:2]<=(3,13):
        raise SystemExit("Usa Python 3.11, 3.12 o 3.13.")
    root=Path(__file__).resolve().parent
    os.chdir(root)
    env=root/'.venv68'
    py=env/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not py.is_file():
        venv.create(env,with_pip=True)
    tag=env/'deps68.txt'
    digest=hashlib.sha256((root/'requirements.txt').read_bytes()).hexdigest()
    if not tag.exists() or tag.read_text()!=digest:
        print("Prima installazione locale delle dipendenze in .venv68",flush=True)
        subprocess.run([str(py),'-m','pip','install','-r','requirements.txt'],check=True)
        tag.write_text(digest)
    subprocess.run([str(py),'-m','streamlit','run','app.py',
                    '--server.address=127.0.0.1','--browser.serverAddress=localhost',
                    '--browser.gatherUsageStats=false','--server.headless=false'],check=True)

if __name__=='__main__':
    main()
