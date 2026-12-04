"""CuPy distance/sort backend for the existing frozen development experiment.

This is an optional reproducibility experiment. It cannot overwrite frozen files.
GPU parity must pass before using GPU output in any report.
"""
import json
from pathlib import Path
import numpy as np

def run_gpu(inputs,protocol,out,cpu_reference):
    import cupy as cp
    import train_knn_v2 as trainer
    if cp.cuda.runtime.getDeviceCount()<1:raise RuntimeError('GPU_REQUIRED: enable a Kaggle GPU accelerator')
    original=trainer.neighbour_order;calls=0
    def gpu_order(model,x,maximum_k):
        nonlocal calls
        calls+=1
        # Keep float64 scaling on CPU to preserve the frozen numerical contract.
        scaled=((x-np.asarray(model['mean']))/np.asarray(model['scale'])).astype(np.float32)
        refs=cp.asarray(model['train_scaled'],dtype=cp.float32)
        delta=refs[None,:,:]-cp.asarray(scaled)[:,None,:]
        square=delta*delta
        distances=(square[:,:,0]+square[:,:,1])+square[:,:,2]
        # CuPy argsort is stable; input columns are already in training-row UID order.
        # Do not use numpy's axis argument with cupy.lexsort (unsupported in CuPy).
        ordered=cp.argsort(distances,axis=1)[:,:maximum_k]
        return cp.asnumpy(ordered)
    try:
        trainer.neighbour_order=gpu_order
        trainer.fit_and_compare(Path(inputs),Path(out),Path(protocol))
    finally:trainer.neighbour_order=original
    exact=['model_v2.json','model_v2_cpp.csv','DEV_du_doan_ngoai_ngay.csv','DEV_so_sanh.csv','DEV_duong_chon_k.csv','DEV_k_theo_ngay.csv']
    same={name:(Path(out)/name).read_bytes()==(Path(cpu_reference)/name).read_bytes() for name in exact}
    props=cp.cuda.runtime.getDeviceProperties(0);name=props['name']
    if isinstance(name,bytes):name=name.decode()
    report={'status':'PASS' if all(same.values()) else 'DIFFERENCE_REVIEW','gpu':name,'cupy':cp.__version__,
            'gpu_neighbour_search_calls':calls,'byte_equal_to_cpu':same,
            'scope':'GPU distance and neighbour ranking; CPU float64 scaler and voting retained. No frozen file changed.'}
    (Path(out)/'GPU_PARITY.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))
    if not all(same.values()):raise RuntimeError('GPU parity differs; keep frozen CPU model and send GPU_PARITY.json for review')
    return report
