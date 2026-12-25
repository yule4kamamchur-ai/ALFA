"""Source-bound native copy equivalence; generated fixtures only."""
import json, os, unittest
from unittest.mock import patch
import test_alfa_runtime as stock_fixture

class RowSeedNativeParityTests(unittest.TestCase):
    def test_static_native_last_summary_access_inventory(self):
        # Exact current checkout, no external source. Enumerate local import
        # closure and literal read/write sites; independent review classifies
        # every non-store access before any model-cache projection is allowed.
        import ast,hashlib
        from pathlib import Path
        root=Path(__file__).resolve().parent
        modules={p.stem:p for p in root.glob('*.py') if not p.name.startswith('test_')}
        pending=['mexc_profit_v168','mexc_multi_scanner','mexc_storage_v1716'];seen=set();trees={}
        while pending:
            name=pending.pop()
            if name in seen or name not in modules:continue
            seen.add(name);tree=ast.parse(modules[name].read_text());trees[name]=tree
            for n in ast.walk(tree):
                if isinstance(n,ast.Import):pending.extend(a.name.split('.')[0] for a in n.names)
                elif isinstance(n,ast.ImportFrom) and n.module:pending.append(n.module.split('.')[0])
        refs=[]
        for name in sorted(seen):
            tree=trees[name];parents={child:n for n in ast.walk(tree) for child in ast.iter_child_nodes(n)}
            lines=modules[name].read_text().splitlines()
            for n in ast.walk(tree):
                if not isinstance(n,ast.Constant) or n.value!='last_summary':continue
                parent=parents.get(n);ancestor=parent;owner='<module>'
                while ancestor is not None:
                    if isinstance(ancestor,(ast.FunctionDef,ast.AsyncFunctionDef)):
                        owner=ancestor.name;break
                    ancestor=parents.get(ancestor)
                access='STORE' if isinstance(parent,ast.Subscript) and isinstance(parent.ctx,ast.Store) else 'OTHER'
                refs.append((modules[name].name,owner,n.lineno,access,lines[n.lineno-1].strip()[:220]))
        digest=hashlib.sha256()
        for name in sorted(seen):
            digest.update(name.encode()+b'\0'+hashlib.sha256(modules[name].read_bytes()).digest())
        print('CACHE_STATIC_CLOSURE count=%d sha256=%s'%(len(seen),digest.hexdigest()))
        for row in sorted(refs):print('CACHE_STATIC_REF',row)
        primary=[r for r in refs if r[0]=='mexc_profit_v168.py']
        self.assertEqual([(r[1],r[3]) for r in primary],[('_update_core','STORE')])
        self.assertTrue(any(r[3]=='OTHER' for r in refs),'Need inventory of actual fallback/export readers; do not claim closure without it')

    def test_row_aliases_and_order_exact_source_seam(self):
        import inspect,textwrap
        from copy import deepcopy
        import mexc_profit_v168 as p
        source=inspect.getsource(p._update_core)
        start=source.index('    row_keys=(')
        end=source.index('        data[sym]=',start)
        code=textwrap.dedent(source[start:end]+'        result.append((base,raw.get(\'_alpha_candidates\',[])))\n')
        token='row_seed={k:(None if k in row_keys else v) for k,v in row.items()}'
        self.assertEqual(code.count(token),1)
        shared={'q':[0]};raw_shared={'q':[1]};bar=[{'c':100.}]
        row={'symbol':'SOL_USDT','extra_a':shared,'contract_spec':shared,'liquidation_metadata':shared,
             'candles_1m':bar,'mirror':bar,'bid':99.99,'quote_valid':True,'extra_b':shared}
        inputs={'SOL_USDT':{'bid':999.,'extra_b':{'raw':True},'candles_1m':[],
                   'raw_a':raw_shared,'raw_b':raw_shared,'_alpha_candidates':[raw_shared],
                   '_v164_funding_fields':{'funding_events':[{'rate':.1}],'funding_history_incomplete':False},'_v164_hidden':True}}
        snap=json.dumps((row,inputs),ensure_ascii=False)
        outputs=[]
        for block in (code.replace(token,'row_seed=row',1),code):
            ns={'deepcopy':deepcopy,'state':{'instruments':[row]},'inputs':inputs,'result':[]}
            exec(compile(block,'<native row assembly seam>','exec'),ns)
            base,cands=ns['result'][0]
            self.assertEqual(base['bid'],99.99);self.assertIsNot(base['contract_spec'],base['liquidation_metadata'])
            self.assertIsNot(base['candles_1m'],base['mirror']);self.assertIs(base['raw_a'],base['raw_b']);self.assertIs(base['raw_a'],cands[0])
            self.assertIsNot(base['extra_a'],base['extra_b']);self.assertNotIn('_alpha_candidates',base);self.assertNotIn('_v164_hidden',base)
            base['contract_spec']['q'].append(2);self.assertEqual(base['liquidation_metadata']['q'],[0])
            base['candles_1m'][0]['c']=1.;self.assertEqual(base['mirror'][0]['c'],100.)
            outputs.append(json.dumps((base,cands),ensure_ascii=False))
        self.assertEqual(outputs[0],outputs[1]);self.assertEqual(snap,json.dumps((row,inputs),ensure_ascii=False))
    def test_frozen_full_native_parallel_copy_parity(self):
        from collections import Counter
        from copy import deepcopy
        from threading import Lock
        import inspect
        import mexc_multi_scanner as sc
        import mexc_parallel_v164 as par
        import mexc_profit_v168 as p
        from mexc_storage_v17181 import pack_memory

        now=stock_fixture.DepthLastScheduleTests.NOW
        # Exact, source-bound reference inversion: ONLY skip placeholders and
        # reproduce prior whole-row copy; everything else is today's main,
        # including admitted MARKET/LIMIT and all existing diagnostic hooks.
        source=inspect.getsource(p._update_core)
        old_token="row_seed={k:(None if k in row_keys else v) for k,v in row.items()}"
        self.assertEqual(source.count(old_token),1,
                         "Native optimization must have one exact reversible seam")
        baseline_namespace=dict(vars(p))
        exec(compile(source.replace(old_token,"row_seed=row",1),
                     inspect.getsourcefile(p._update_core), "exec"),baseline_namespace)
        baseline=baseline_namespace["_update_core"]
        optimized=p._update_core
        calls=[]; lock=Lock()
        def fetch(url):
            with lock: calls.append(url)
            return stock_fixture.fixture(url)

        with patch.dict(os.environ),patch("time.time",return_value=now/1000),\
                patch("time.time_ns",return_value=(now-1)*1000000):
            stock_fixture.a._paper_environment()
            os.environ.pop("GITHUB_RUN_ID", None)
            os.environ["ALFA_PRIMARY_DEPTH_LAST"]="true"
            # Exactly one run_scan from already approved offline fixture, no
            # network; both engines receive identical complete pre-PAPER input.
            state=sc.run_scan(fetcher=fetch,now_ms=now,memory={},
                              apply_locks=False,primary_profit=True)
            self.assertEqual(len(state["instruments"]),7)
            self.assertTrue(all(all(row.get(k) for k in (
                "candles_1m","candles_5m","candles_15m","_trend_h1","_trend_h4"))
                for row in state["instruments"]))
            frozen_calls=Counter(calls)
            src=deepcopy(state)
            # Reduce unrelated variation in scanner diagnostic timing only.
            src["health"]["timings"]={}
            stock=deepcopy(src)
            # Seed only synthetic native primary, not the parallel legacy engines.
            seed={}
            helper=stock_fixture.TwoRiskSlotsTests()
            helper.p=p;helper.NOW=now-60000
            helper.book={"_v168_asof":helper.NOW,"_v167_slots":[p.slot(s)
                        for s in p.universe.ACTIVE_SYMBOLS],"last_run_ts":helper.NOW}
            c=helper.candidate("SOL_USDT",side=1,order="LIMIT")
            c.update(entry=98.,stop=96.,tp=103.8,risk=2.,rr=2.9,
                     spread_cost_rate=0.,price=100.)
            helper.native_target(c)
            # Use existing fixture's real native risk/sizing and put path.
            pending=helper.put(c,"PENDING_LIMIT")
            pending["alpha_limit_strict"]=True
            self.assertEqual(pending["phase"],"PENDING_LIMIT")
            witness={"symbol":"LINK_USDT","side":1,
               "v167_route":"ST_M15_CONTROL","route":"LIMIT",
               "model_schema":"OLD_FROZEN_FIXTURE","signal_event_key":"LINK_USDT:1:EVENT:999991",
               "signal_id":"fixture-history","source":"SHADOW","quality":"OBSERVED_M1",
               "cost_status":p.GOOD_FUND,"placed_ts":now-300000,
               "opened_ts":now-240000,"closed_ts":now-180000,"net_r":.5,
               "entry":100.,"exit":101.,"risk":2.,"tp":106.,
               "alpha_exit_policy":"V168_STRUCTURAL"}
            self.assertTrue(p.old_evidence(witness))
            helper.book["v168_probe_history"]=[witness]
            seed=helper.book
            # Causal synthetic market fixture using a completed, confirmed H1 pivot
            # like the tested native MARKET variant. Zero forced fills.
            from test_market_diagnostics import _series
            row=next(r for r in src['instruments'] if r['symbol']=='LINK_USDT')
            self.assertTrue(row.get('contract_spec') and 0<float(row['bid'])<=float(row['ask']))
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,
                       bid=99.99,ask=100.,price=100.,tick=.01)
            series=_series(now,100.)
            for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1'),
                    ('Min1','Min5','Min15','Min60'),series):
                rows=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=1000.) for b in bars]
                row[key]=rows;row.setdefault('_potential_series',{})[tf]=rows
            raw=helper.candidate('LINK_USDT',side=1,order='MARKET')
            raw.update(setup='SUPERTREND_M15_M1_PULLBACK',family='TREND_PULLBACK',regime='TREND',
                       signal_id='FIXTURE_READY_MARKET',signal_event_key='LINK_USDT:1:EVENT:999992',
                       signal_known_ts=now-1000,trigger_tf='M1',status='READY',rejection_codes=[],
                       entry=100.,stop=99.,tp=105.,risk=1.,tick=.01,net_rr=4.8,
                       target_kind='DETECTOR',spread_cost_rate=.0004,rank_score=90.,score=90.,
                       bid=99.99,ask=100.,price=100.)
            variant,why=p.dna.market_variant_reason(raw,series,now)
            self.assertIsNotNone(variant,why);self.assertEqual(why,'OK')
            data=src['_v164_inputs']['LINK_USDT'];data['_alpha_candidates']=list(data.get('_alpha_candidates',[]))+[raw]
            reference_cache=p.dna.EvidenceCache
            reference_admission=p.dna.admission
            reference_ranked=p.admit_ranked
            class PoisonDisplay(dict):
                # A replaced cached summary must never be consulted in the
                # tested direct native decision path. Trial book deepcopy
                # preserves the trap but does not read its contents.
                def trap(self,*args,**kwargs):raise AssertionError('STALE_DISPLAY_CACHE_READ')
                __getitem__=get=__bool__=__len__=__contains__=__iter__=items=keys=values=trap
                def __deepcopy__(self,memo):return self
            results=[];ranked_outputs=[]
            for engine,cache in ((baseline,'reference'),(optimized,'absent'),(optimized,'placeholder'),(optimized,'poison')):
                x=deepcopy(src); root=deepcopy(seed); ev=[]; decisions=[];ranked=[]
                if cache=='absent':root.pop('last_summary',None)
                if cache=='placeholder':root['last_summary']=None
                if cache=='poison':root['last_summary']=PoisonDisplay({'balance_usdt':-1e9,'open_count':999,'invalid':'STALE_DISPLAY_ONLY'})
                def evidence_cache(history,asof):
                    ev.append(deepcopy((history,asof)))
                    return reference_cache(history,asof)
                def admission(*args,**kwargs):
                    result=reference_admission(*args,**kwargs)
                    # Capture exact candidate identity+route and verdict, not
                    # opaque mutable cache or nonserializable objects.
                    c=args[0]
                    decisions.append(deepcopy((c.get("signal_id"),
                        c.get("signal_event_key"),c.get("symbol"),c.get("v167_route"),result)))
                    return result
                def rank(*args,**kwargs):
                    fields=('signal_event_key','signal_id','symbol','order_type','entry','stop','tp','rank_score','sizing')
                    before=[{k:deepcopy(c.get(k)) for k in fields} for c in args[2]]
                    result=reference_ranked(*args,**kwargs)
                    after=[{k:deepcopy(c.get(k)) for k in fields} for c in result]
                    ranked.append((before,after));return result
                with patch.object(p,"_update_core",engine),\
                     patch.object(p.dna,"EvidenceCache",side_effect=evidence_cache),\
                     patch.object(p.dna,"admission",side_effect=admission),patch.object(p,"admit_ranked",side_effect=rank):
                    out=p.update(sc,root,x,x.pop("_v164_inputs"),
                        allow_new=True,flow=x.pop("_v164_flow"))
                self.assertEqual(out["mode"],"PAPER_SEPARATE_ACCOUNT")
                self.assertTrue(ev,"V171 evidence path must actually execute")
                self.assertTrue(any(h.get("signal_event_key")=="LINK_USDT:1:EVENT:999991"
                                    for history,asof in ev for h in history))
                self.assertEqual(Counter(calls),frozen_calls,"No new market GET")
                # Same serialization code actual PAPER uses. Preserve bytes of
                # book (including active, history/unfilled and native proof)
                # AND decision summary, not just a derived metric.
                mem={par.KEY:{'books':{p.PROFILE:deepcopy(root)}}}
                packed_bytes=sc._json_bytes(pack_memory(mem))
                out_bytes=sc._json_bytes(out)
                results.append((root,out,ev,decisions,packed_bytes,out_bytes,
                                sc._json_bytes(x)))
                ranked_outputs.append(ranked)
            self.assertEqual(results[0],results[1])
            # Existing display key must retain its exact insertion position:
            # placeholder None and poisoned contents both overwrite it.
            self.assertEqual(results[2],results[3])
            # Absent cache creates a key at the end, a real positional
            # difference, not a decision difference. Never claim full byte
            # equality across absence/position change. Compare every ordered
            # decision-state byte and regenerated summary separately.
            left,right=results[1],results[2]
            decision_left={k:v for k,v in left[0].items() if k!='last_summary'}
            decision_right={k:v for k,v in right[0].items() if k!='last_summary'}
            self.assertEqual(sc._json_bytes(decision_left),sc._json_bytes(decision_right))
            self.assertEqual(sc._json_bytes(pack_memory({par.KEY:{'books':{p.PROFILE:decision_left}}})),
                             sc._json_bytes(pack_memory({par.KEY:{'books':{p.PROFILE:decision_right}}})))
            self.assertEqual((left[1],left[2],left[3],left[5],left[6]),(right[1],right[2],right[3],right[5],right[6]))
            self.assertTrue(ranked_outputs[1],"Native rank/admission path not executed")
            self.assertEqual(ranked_outputs[1],ranked_outputs[2]);self.assertEqual(ranked_outputs[2],ranked_outputs[3])
            print("CACHE_NATIVE_PARITY exact_placeholder_poison_full_bytes=true absent_ordered_decision_bytes_and_summary=true active_LIMIT+V171_evidence+rank+financial=true fixture_only")
            # Healthy unseeded native parallel profiles also remain equivalent.
            parallel=[]
            for engine in (baseline,optimized):
                x=deepcopy(stock);root={}
                with patch.object(p,'_update_core',engine):
                    out=par.update(sc,root,x,x.pop('_v164_inputs'),x.pop('_v164_flow'),
                        allow_new=True,primary_profit=True,allow_new_primary=True)
                self.assertFalse(any(r.get('mode')=='ERROR' for r in out['accounts'].values()))
                parallel.append((root,out))
            self.assertEqual(parallel[0],parallel[1])
            self.assertEqual(Counter(calls),frozen_calls)
            # Candidate coverage is separate from equality: if the stock
            # fixture produced zero DNA admission calls, don't report that
            # the test demonstrated V171 candidate-level coverage. Add a
            # distinct already-approved native nonempty-candidate fixture
            # before release rather than relaxing the assertion.
            self.assertTrue(any(r[0]=='FIXTURE_READY_MARKET' for r in results[0][3]),
                 "Fixture had no V171 candidate decisions: supply existing native nonempty fixture")

if __name__=='__main__':unittest.main()
