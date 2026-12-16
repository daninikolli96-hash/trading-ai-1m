"""Portable read-only evaluator for the selected binary classifier. No downloads."""
import numpy as np,json
from pathlib import Path
def save(m,path):
 def node(n):
  assert not n['is_categorical']
  if n['is_leaf']:return [float(n['value'])]
  v=float(n['num_threshold'])
  return [int(n['feature_idx']),v if np.isfinite(v) else 1e99,int(n['missing_go_to_left']),int(n['left']),int(n['right'])]
 d={'features':list(m.feature_names_in_),'intercept':float(m._baseline_prediction[0,0]),'trees':[[node(n) for n in group[0].nodes] for group in m._predictors]}
 Path(path).write_text(json.dumps(d,allow_nan=False))
def predict(df):
 model=json.loads(Path(__file__).with_name('modello.json').read_text())
 x=df[model['features']].to_numpy(dtype=np.float64)
 total=np.full(len(x),model['intercept'],dtype=np.float64)
 def branch(i,ix):
  if not len(ix):return
  node=tree[i]
  if len(node)==1:total[ix]+=node[0];return
  col,t,default,a,b=node
  v=x[ix,col]
  left=np.where(np.isnan(v),bool(default),v<=t)
  branch(a,ix[left]);branch(b,ix[~left])
 for tree in model['trees']:branch(0,np.arange(len(x)))
 return 1/(1+np.exp(-total))
