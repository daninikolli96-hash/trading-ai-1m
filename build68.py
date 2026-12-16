"""Generate one readable Streamlit entry point without local imports or dynamic code execution."""
import ast, re, textwrap
from pathlib import Path
ROOT=Path(__file__).resolve().parent
MODULES='ledger66 core research models66 shadow67 worker stats66 audit68 review66 clock661 panel68'.split()
def render(name):
    lines=(ROOT/(name+'.py')).read_text(encoding='utf-8').splitlines(True)
    for node in ast.parse(''.join(lines)).body:
        if isinstance(node,ast.If) and '__name__' in ast.unparse(node.test):
            for ix in range(node.lineno-1,node.end_lineno):
                lines[ix]=''
    for i,line in enumerate(lines):
        match=re.fullmatch(r'( *)from (\w+) import (.*)',line.rstrip('\n'))
        if match and match[2] in MODULES:
            names=[a.strip() for a in match[3].split(',')]
            lines[i]=''.join(f'{match[1]}{v} = _fx_{match[2]}.{v}\n' for v in names)
        if line.startswith('import clock661 as clocks'):
            lines[i]='clocks = _fx_clock661\n'
    s=''.join(lines)
    if name=='app':
        return s
    return (f'\n# {name}\ndef _build_{name}():\n'+textwrap.indent(s,'    ')+
            f'\n    return _Namespace(**locals())\n_fx_{name} = _build_{name}()\n')
def build(out):
    body='''"""Nikolli FX 6.8 | EUR/USD in simulazione. File singolo per Streamlit.
Usare con le dipendenze 6.7. Nessun ordine. Nessuna chiave nel sorgente.
"""
from types import SimpleNamespace as _Namespace
import os
os.environ.setdefault("OMP_NUM_THREADS","1")
'''
    body+=''.join(render(name) for name in MODULES+['app'])
    compile(body,str(out),'exec')
    Path(out).write_text(body,encoding='utf-8')
if __name__=='__main__':
    import sys
    build(sys.argv[1])
