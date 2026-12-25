"""One bounded offline read of the last GOOD immutable native A/B runtime.
No scanner invocation, market request, order, state write, artifact or replay
of the unavailable failed third frame. Output only aggregate proof counts/hashes.
"""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import alfa_dna_native_replay_receipts as d
import mexc_storage_v17181 as storage
import mexc_profit_v168 as p

RUNTIME='db2aedc8c1eaf7c1e3216c2c6d9002d9f08779d0'
BUILD='19cfaf3246336c3331efa8815762bbd456530b25'
ASOF=1798191365542
GOOD_DELTA='b6927d7a7eed4552231178a30daee102a32bdf5c03355130b213549df5c68a0c'
def main():
    if len(sys.argv)!=3:raise SystemExit('PRESERVED_PROOF_ARGUMENTS')
    def read(path):
        q=Path(path)
        if q.is_symlink() or not q.is_file() or q.stat().st_size>64*1024*1024:raise ValueError('PRESERVED_FILE')
        return json.loads(q.read_bytes())
    state=read(sys.argv[1]);memory=storage.unpack_memory(read(sys.argv[2]))
    j=state['native_dna_ab_replay'];old=j['model_delta']
    assert state['updated_ts']==ASOF and j['model_continuity_status']=='READY_EXACT_MODEL_DELTA'
    assert j['prospective_consecutive_ready']==2 and old['delta_sha256']==GOOD_DELTA and old['op_count']==145
    assert old['build_sha']==BUILD and j['model_source']['asof_ts']==ASOF
    assert j['previous_model_delta_sha256']=='c4a338eed4d3aac67393c168743c31e87619b999824ecba981c935625fec7e61'
    actual=memory['parallel_v164']['books'][p.PROFILE]
    opts=dict(source_frame_sha256=old['source_frame_sha256'],nominal_asof=ASOF)
    b=d.restore_model_book_delta(actual,old,BUILD,old['anchor_runtime_sha'],**opts)
    assert b is not None and d._ordered_hash(b)==old['model_book_sha256']
    old_measure={}
    regenerated=d.make_model_book_delta(actual,b,BUILD,old['anchor_runtime_sha'],operation_measure=old_measure,**opts)
    assert regenerated['status']=='READY_EXACT_MODEL_DELTA' and regenerated['delta_sha256']==GOOD_DELTA
    new_measure={}
    v2=d.make_model_book_delta(actual,b,BUILD,old['anchor_runtime_sha'],cache_contract=d.PROJECTED_CACHE_CONTRACT,
        operation_measure=new_measure,**opts)
    assert v2['status']==d.PROJECTED_READY
    projected=d.restore_model_book_delta(actual,v2,BUILD,old['anchor_runtime_sha'],
        cache_contract=d.PROJECTED_CACHE_CONTRACT,**opts)
    want,cache=d._project_regenerated_display(b,ASOF)
    assert projected is not None and d._json_bytes(projected)==d._json_bytes(want)
    assert cache==v2['model_cache']
    print('PRESERVED_CACHE_V2',json.dumps(dict(runtime_sha=RUNTIME,build_sha=BUILD,asof_ts=ASOF,
        source_frame_sha256=old['source_frame_sha256'],v1_delta_sha256=GOOD_DELTA,
        v1_ops=old['op_count'],v1_histogram=old_measure['histogram'],v1_bytes=len(d._json_bytes(old)),
        v2_ops=v2['op_count'],v2_histogram=new_measure['histogram'],v2_bytes=len(d._json_bytes(v2)),
        v2_delta_sha256=v2['delta_sha256'],exact_projected_state_sha256=v2['model_book_sha256'],
        actual_cache_sha256=v2['baseline_cache']['summary_sha256'],model_cache_sha256=v2['model_cache']['summary_sha256'],
        cache_key_index=v2['model_cache']['position'],saved_ops=old['op_count']-v2['op_count'],
        exact_noncache_state=True,failed_third_source_recovered=False,actual_market_request_count=0,model_activation=False),
        separators=(',',':')))
if __name__=='__main__':main()
