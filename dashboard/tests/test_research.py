import copy,json,os,sys,zipfile
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import BASE,FEATURES
from research import Archive,PRIMARY_ROLES,frame,load_model,predict_batch,import_zip,read_v2_zip
from research_ui import PAGES
from monitor_ui import read_live

def test_catalog_counts_no_train_test_overlap(tmp_path):
    a=Archive(tmp_path/'db');a.seed();a.seed();calls=a.calls()
    assert len(calls)==155==len({x['run_id'] for x in calls})
    assert sum(c['valid_for_archive'] for c in calls)==128
    assert sum(c['role'] in PRIMARY_ROLES for c in calls)==125
    df=frame(calls);assert len(df)==2811 and df.feature_valid.sum()==2809
    train=set(load_model()['training_run_ids']);final={c['run_id'] for c in calls if c['role']=='FINAL_V1'}
    assert len(train)==42 and len(final)==24 and not train&final
    assert sum(c['role']=='DEV_CORE' for c in calls)==12

def test_batch_predictions_match_recorded_final_and_kaggle(tmp_path):
    a=Archive(tmp_path/'db');a.seed();calls=a.calls()
    final=[c for c in calls if c['role']=='FINAL_V1'];df=frame(final);pred=predict_batch(load_model('v1'),df.to_dict('records'))
    assert pred.count('UNKNOWN')==2
    assert sum(p==t for p,t in zip(pred,df.grade))==503
    from knn_common import predict_portable
    rows=frame(calls).iloc[::31].to_dict('records')
    expected=[predict_portable(load_model(),[r[k] for k in FEATURES]) for r in rows]
    assert predict_batch(load_model(),rows)==expected
    bad=[dict(zip(FEATURES,x)) for x in [[0,None,150],[float('nan'),2,3],[-1,2,3]]]
    assert predict_batch(load_model(),bad)==['UNKNOWN']*3

def test_immutable_conflict_rollback(tmp_path):
    a=Archive(tmp_path/'db');a.seed();r=copy.deepcopy(a.calls()[0]);r['windows'][0][FEATURES[0]]=88
    with pytest.raises(ValueError,match='conflict'):a.add([r],'bad',{})
    assert len(a.calls())==155 and a.calls()[0]['windows'][0][FEATURES[0]]!=88

def test_identical_import_keeps_metrics_and_roles(tmp_path):
    path=os.getenv('V2_TEST_ZIP')
    if not path:pytest.skip('Real V2 archive not supplied in V2_TEST_ZIP')
    a=Archive(tmp_path/'db');a.seed();before=a.calls();r=import_zip(path,tmp_path/'db')
    assert r=={'added':0,'already_present':37,'total':155}
    assert a.calls()==before

def test_import_rejects_changed_capture(tmp_path):
    path=os.getenv('V2_TEST_ZIP')
    if not path:pytest.skip('Real V2 archive not supplied in V2_TEST_ZIP')
    with zipfile.ZipFile(path) as z:
        names=z.namelist();adname=next(n for n in names if n.endswith('/v2_admission.json'))
        prefix=adname.rsplit('/',1)[0]+'/'
        target=tmp_path/'missing_capture.zip'
        with zipfile.ZipFile(target,'w') as out:
            for n in names:
                if n.startswith(prefix) and n.endswith('.json'):out.writestr(n,z.read(n))
    with pytest.raises(ValueError,match='captures'):read_v2_zip(target)

def test_live_v2_fresh_stale_stopped_and_missing(tmp_path):
    now=10000;rid='SOFTWARE_TEST_ONLY';d=tmp_path/'collector/results'/rid;d.mkdir(parents=True)
    e=tmp_path/'collector/evidence';e.mkdir();(e/'current_run.json').write_text(json.dumps({'run_id':rid}))
    m={'run_id':rid,'phase':'RUNNING'};(d/'run.json').write_text(json.dumps(m))
    raw={'run_id':rid,'source':'LIVE_GNS3_API','is_live':True,'phase':'RUNNING','updated_epoch':now,
         'windows':[dict(run_id=rid,direction=x,window_start_epoch=now-7,window_end_epoch=now-2,grade='GOOD',mapping_verified=True,
            policy_id='QOS_PHONE_PATH_REFERENCE_V0_2',feature_contract='phone_path_source_capture_5s_grace2_pcmu20_v2',**dict(zip(FEATURES,[0,20,100]))) for x in ['1001_to_2002','2002_to_1001']]}
    p=d/'latest.json';p.write_text(json.dumps(raw));assert read_live(tmp_path,now)['status']=='LIVE'
    assert read_live(tmp_path,now+30)['status']=='STALE'
    raw['windows'][0][FEATURES[1]]=None;p.write_text(json.dumps(raw));assert read_live(tmp_path,now)['predictions'][0]=='UNKNOWN'
    raw['phase']='STOPPED';p.write_text(json.dumps(raw));assert read_live(tmp_path,now)['status']=='STOPPED'

@pytest.mark.parametrize('page',PAGES)
def test_new_pages(tmp_path,monkeypatch,page):
    monkeypatch.setenv('VOIP_DB',str(tmp_path/'ui.db'))
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_file(str(BASE/'app.py'),default_timeout=45).run()
    app.sidebar.radio[0].set_value(page).run()
    assert not app.exception,[e.message for e in app.exception]
