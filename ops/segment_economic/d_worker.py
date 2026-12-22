"""Private deterministic replay of ALREADY captured inputs; never fetch, scan, trade or print diagnostics."""
import contextlib,io,json,os,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
if __name__=='__main__':
    def guard(event,args):
        if event.startswith(('socket.','subprocess.','ctypes.dlopen')) or event in ('os.system','os.posix_spawn','os.exec','os.fork','os.remove','os.rename','os.mkdir','os.rmdir'):
            # ctypes.dlopen may be issued by stdlib during import. Only stdlib loaded before freezing below.
            raise PermissionError('NO_MODEL_SIDE_EFFECT')
        if event=='open':
            path,mode,flags=args
            if isinstance(flags,int) and flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC) and path!=os.devnull:
                raise PermissionError('NO_MODEL_FILE_WRITE')
    try:
        sys.path[:0]=[str(HERE/'d_model_only'),str(HERE),str(ROOT)]
        import economic_source as e, economic_d_bridge as d
        from ops.segment_checkpoint.private_fence import Scope
        from types import SimpleNamespace
        # All four policy modules must come from the distinct scoped directory, never mutate the parent's importer.
        for name in ('alfa_target10','alfa_target10_adaptive','alfa_target10_shadow','mexc_profit_v168'):
            mod=__import__(name);e.ok(Path(mod.__file__).resolve().parent==HERE/'d_model_only','HOLD_D_MODULE_SCOPE')
        sys.addaudithook(guard)
        x=e.only_safely(sys.stdin.buffer.read(e.LIMIT+1))
        e.ok(set(x)-{'epoch'}=={'scope','gen','material','ct','full','stage','source','gap'},'HOLD_D_REQUEST')
        sc=Scope(*x['scope']);sc.validate()
        g=SimpleNamespace(genesis=x['gen'],s=sc,seed_material=x['material'])
        if 'epoch' in x:g.boundary,g.boundary_digest=x['epoch']
        v=SimpleNamespace(sealed_bytes=e.encoded(x['stage']))
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            out=d._offline_adapt(g,x['ct'],x['full'],v,x['source'],x['gap'])
        sys.stdout.buffer.write(e.encoded(out))
    except Exception:
        sys.exit(2)
