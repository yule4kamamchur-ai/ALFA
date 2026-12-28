"""Read-only feed artifact tests executing the exact workflow's inline script."""
from copy import deepcopy
import contextlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import textwrap
import unittest
from unittest.mock import patch

WORKFLOW = Path(__file__).resolve().parent / '.github/workflows/alfa-pages-feed.yml'
START = 1798443561982
ASOF = 1798448169857
SESSION = 'ALFA_PAPER_CLEAN_START_20261228_V3_500'
# Sanitized public V3 source fields, exact observed session and revision;
# generated payload only, not the full public snapshot/memory.
RAW = dict(alfa_runtime=dict(project='ALFA', mode='PAPER', schema=1), updated_ts=ASOF,
           main_status='OK', exchange='MEXC', main_profile='V168_PROFIT_5_7',
           main_summary=dict(mode='PAPER_SEPARATE_ACCOUNT', initial_deposit=500,
                asof_ts=ASOF, started_ts=START, balance_usdt=500, equity_usdt=500,
                financial_session=dict(id=SESSION, starting_balance_usdt=500,
                    started_ts=START, prior_history_preserved=True)),
           health=dict(status='OK', fresh_quotes=12, fresh_analysis_count=12),
           manual_control=dict(mode='DISABLED'))


class PagesFeedTests(unittest.TestCase):
    def run_script(self, d, *, now=ASOF+1000, ok=True):
        yaml = WORKFLOW.read_text()
        leading = "          python3 - <<'PY'\n"
        trailing = "\n          PY"
        self.assertEqual(yaml.count(leading), 1)
        code = compile(textwrap.dedent(yaml.split(leading, 1)[1].split(trailing, 1)[0]),
                       str(WORKFLOW), 'exec')
        payload = json.dumps(d).encode()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root/'published-runtime'/'state';state.mkdir(parents=True)
            (state/'multi_scanner_state.json').write_bytes(payload)
            cwd = Path.cwd()
            try:
                os.chdir(root)
                with patch('time.time', return_value=now/1000), contextlib.redirect_stdout(io.StringIO()):
                    if ok:
                        exec(code, {})
                    else:
                        with self.assertRaisesRegex(SystemExit, 'Unverified or stale'):
                            exec(code, {})
                feed=root/'pages-artifact'/'feed'
                if not ok:
                    self.assertFalse(feed.exists());return
                # Exact input bytes, schema and revision: no trading calculation,
                # reconstruction, payload modification, or new source.
                self.assertEqual((feed/'multi_scanner_state.json').read_bytes(),payload)
                self.assertEqual((feed/'snapshots'/f"{d['updated_ts']}.json").read_bytes(),payload)
                self.assertEqual(json.loads((feed/'latest.json').read_text()),
                    dict(project='ALFA',mode='PAPER',schema=1,revision=d['updated_ts'],
                         updated_ts=d['updated_ts'],snapshot=f"snapshots/{d['updated_ts']}.json"))
            finally:
                os.chdir(cwd)

    def test_actual_v3_session_and_legacy100_both_publish(self):
        self.run_script(RAW)
        old=deepcopy(RAW);old['main_summary']['initial_deposit']=100
        del old['main_summary']['financial_session']
        self.run_script(old)

    def test_reject_seed_and_wrong_v3_marker(self):
        cases = [
            ('initial_deposit',501),('initial_deposit','500'),('initial_deposit',100),
            ('financial_session',None),('financial_session',[]),
        ]
        for key,value in cases:
            with self.subTest(key=key,value=value):
                bad=deepcopy(RAW);bad['main_summary'][key]=value;self.run_script(bad,ok=False)
        for key,value in [('id','UNAPPROVED_500'),('starting_balance_usdt',100),
                          ('started_ts',START+1),('prior_history_preserved',False)]:
            with self.subTest(key=key,value=value):
                bad=deepcopy(RAW);bad['main_summary']['financial_session'][key]=value
                self.run_script(bad,ok=False)

    def test_preserve_existing_scope_health_and_freshness(self):
        for section,key,value in [('alfa_runtime','project','BZU'),('alfa_runtime','mode','LIVE'),
             ('main_summary','mode','LIVE'),('health','status','ERROR'),('health','fresh_quotes',0),
             ('manual_control','mode','ENABLED')]:
            with self.subTest(section=section,key=key):
                bad=deepcopy(RAW);bad[section][key]=value;self.run_script(bad,ok=False)
        self.run_script(RAW,now=ASOF+300001,ok=False)
        self.run_script(RAW,now=ASOF-120001,ok=False)
