"""Import/export one verified ALFA generation to a private Git branch tree."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.alfa_ledger_guard import validate_existing_archive, validate_pair, validate_transition
from mexc_dashboard_events_v1717 import event_index

IDENTITY = ('ALFA', 'PAPER', 1)
NAMES = ('multi_scanner_state.json', 'multi_scanner_memory.json', 'multi_scanner_events.json')
STAMP = re.compile(r'[0-9]{13}-[0-9a-f]{12}', re.ASCII)
INSTANCE = re.compile(r'[0-9a-f]{32}', re.ASCII)
CHUNK = re.compile(r'[A-Za-z0-9_-]+-[0-9]{12}-[0-9a-f]{16}\.json\.gz', re.ASCII)
CLOSE = re.compile(r'[0-9a-f]{64}\.json', re.ASCII)
FILE_LIMIT = 80 * (1024 ** 2)
TOTAL_LIMIT = 512 * (1024 ** 2)


def allowed(name: str) -> bool:
    if name == 'identity.json' or name in {'state/' + n for n in NAMES}:
        return True
    if name.startswith('state/research_archive/'):
        return CHUNK.fullmatch(name.removeprefix('state/research_archive/')) is not None
    if name.startswith('closure_events/'):
        return CLOSE.fullmatch(name.removeprefix('closure_events/')) is not None
    return False


def verify_tree(repo: Path, ref: str) -> None:
    # Before any checkout: reject unexpected names, symlinks and gitlinks.
    result = subprocess.run(['git', '-C', str(repo), 'ls-tree', '-r', '-z', '-l', ref],
                            check=True, stdout=subprocess.PIPE).stdout
    names = set()
    total = 0
    for item in result.split(b'\0'):
        if not item:
            continue
        blob, name = item.split(b'\t', 1)
        mode, typ, _, raw_size = blob.split()
        path = name.decode('ascii')
        if mode != b'100644' or typ != b'blob' or not allowed(path):
            raise ValueError('Unexpected entry in private ALFA state branch')
        size = int(raw_size)
        if size <= 0 or size > FILE_LIMIT:
            raise ValueError('ALFA state branch contains an invalid-sized file')
        total += size
        if total > TOTAL_LIMIT:
            raise ValueError('ALFA branch exceeds its 512 MiB working-state bound')
        names.add(path)
    if not {'identity.json', *('state/' + n for n in NAMES)} <= names:
        raise ValueError('Incomplete ALFA state branch; restore rather than reset')


def data(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= FILE_LIMIT:
        raise ValueError(f'Not an allowed state file: {path.name}')
    obj = json.loads(path.read_bytes())
    if not isinstance(obj, dict):
        raise ValueError('ALFA data root is not an object')
    return obj


def inspect(identity_path: Path, snap: Path, closure_dir=None) -> tuple[dict, int]:
    owner = data(identity_path)
    if ((owner.get('project'), owner.get('mode'), owner.get('schema')) != IDENTITY
            or not INSTANCE.fullmatch(str(owner.get('instance')))):
        raise ValueError('Wrong ALFA instance marker')
    state = data(snap / NAMES[0])
    event = data(snap / NAMES[2])
    summary = state.get('main_summary') or {}
    asof = state.get('updated_ts')
    if (state.get('alfa_runtime') != owner or state.get('main_status') != 'OK'
            or summary.get('mode') != 'PAPER_SEPARATE_ACCOUNT'
            or type(asof) is not int or not 10**12 <= asof < 10**13
            or summary.get('asof_ts') != asof or event.get('updated_ts') != asof):
        raise ValueError('The ALFA snapshot does not identify the same committed PAPER generation')
    memory = data(snap / NAMES[1])
    book, _, _, _ = validate_pair(state, memory)
    from ops.alfa_clean_cutover_guard import inspect_generation
    inspect_generation(state,book,closure_dir)
    validate_existing_archive(memory, book, snap/'research_archive')
    from mexc_paper_session_reset import ARCHIVE_V2
    if ARCHIVE_V2 in book:
        from ops.alfa_capital500_guard import verify_archive_registry
        verify_archive_registry(book[ARCHIVE_V2],closure_dir)
    if event != event_index(state):
        raise ValueError('ALFA dashboard event index does not match its generation')
    return owner, asof


def copy_group(src: Path, dst: Path, pattern: re.Pattern[str], *, merge=False) -> None:
    if src.is_symlink():
        raise ValueError('Unexpected symlink in ALFA transport')
    if not src.exists():
        return
    if not src.is_dir() or dst.is_symlink():
        raise ValueError('Expected owned ALFA state directory')
    dst.mkdir(mode=0o700, parents=True, exist_ok=merge)
    for file in sorted(src.iterdir()):
        if file.is_symlink() or not file.is_file() or not pattern.fullmatch(file.name):
            raise ValueError('Unexpected directory member in ALFA transport')
        if not 0 < file.stat().st_size <= FILE_LIMIT:
            raise ValueError('Unexpected file size in ALFA transport')
        target = dst / file.name
        if target.exists():
            if target.is_symlink() or not target.is_file() or target.read_bytes() != file.read_bytes():
                raise ValueError('An immutable ALFA event was changed')
            continue
        shutil.copyfile(file, target)


def restore(transport: Path, root: Path) -> None:
    _, asof = inspect(transport / 'identity.json', transport / 'state', transport/'closure_events')
    if root.name != '.alfa-state' or root.exists() or root.is_symlink():
        raise ValueError('ALFA import requires a new isolated .alfa-state directory')
    current = root / 'snapshots' / (str(asof) + '-000000000000')
    current.mkdir(mode=0o700, parents=True)
    shutil.copyfile(transport / 'identity.json', root / 'identity.json')
    for name in NAMES:
        shutil.copyfile(transport / 'state' / name, current / name)
    copy_group(transport / 'state' / 'research_archive', current / 'research_archive', CHUNK)
    copy_group(transport / 'closure_events', root / 'closure_events', CLOSE)
    (root / 'current').symlink_to(Path('snapshots') / current.name, target_is_directory=True)


def export(root: Path, transport: Path) -> int:
    pointer = root / 'current'
    if root.is_symlink() or root.name != '.alfa-state' or not pointer.is_symlink():
        raise ValueError('No committed ALFA state')
    rel = os.readlink(pointer)
    if not rel.startswith('snapshots/') or not STAMP.fullmatch(rel.removeprefix('snapshots/')):
        raise ValueError('Unexpected ALFA snapshot pointer')
    current = root / rel
    if current.is_symlink() or not current.is_dir():
        raise ValueError('Unexpected ALFA snapshot target')
    owner, asof = inspect(root / 'identity.json', current, root/'closure_events')
    previous = transport / 'state'
    if previous.exists():
        last_owner, prior_asof = inspect(transport / 'identity.json', previous, transport/'closure_events')
        if last_owner != owner or asof <= prior_asof:
            raise ValueError('ALFA state is not a monotonic advance of the same ledger')
        previous_state=data(previous / NAMES[0]);current_state=data(current / NAMES[0])
        parent=subprocess.check_output(['git','-C',str(transport),'rev-parse','HEAD'],text=True).strip() if (transport/'.git').exists() else None
        from mexc_paper_session_reset import RESET_ID_V2,RESET_ID_V3
        session=lambda x:x.get('main_summary',{}).get('financial_session',{}).get('id')
        v3_cut=session(previous_state)==RESET_ID_V2 and session(current_state)==RESET_ID_V3
        if v3_cut:
            from ops.alfa_capital500_guard import authorize
            if authorize(os.environ,root)!=parent:
                raise ValueError('ALFA V3 export parent mismatch')
        prior_memory=data(previous / NAMES[1]);next_memory=data(current / NAMES[1])
        validate_transition(previous_state, prior_memory,
                            current_state, next_memory, consecutive=False,
                            archive_dir=current/'research_archive',prior_runtime_sha=parent,
                            closure_dir=transport/'closure_events',allow_v3=v3_cut)
        from ops.alfa_clean_cutover_guard import guard_epoch_transition
        prior_book,_,_,_=validate_pair(previous_state,prior_memory)
        next_book,_,_,_=validate_pair(current_state,next_memory)
        guard_epoch_transition(root,previous_state,prior_book,current_state,next_book,parent)
        shutil.rmtree(previous)
    else:
        from alfa_evaluation_epoch import KEY
        current_state=data(current / NAMES[0]);current_memory=data(current / NAMES[1])
        current_book,_,_,_=validate_pair(current_state,current_memory)
        if KEY in current_book or os.getenv('ALFA_CLEAN_PROFILE_CUTOVER'):
            raise ValueError('ALFA clean cutover cannot bootstrap transport')
        shutil.copyfile(root / 'identity.json', transport / 'identity.json')
    previous.mkdir(mode=0o700)
    for name in NAMES:
        shutil.copyfile(current / name, previous / name)
    copy_group(current / 'research_archive', previous / 'research_archive', CHUNK)
    copy_group(root / 'closure_events', transport / 'closure_events', CLOSE, merge=True)
    return asof


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['verify-tree','restore','export'])
    p.add_argument('transport', type=Path)
    p.add_argument('other')
    arg = p.parse_args()
    try:
        if arg.mode == 'verify-tree':
            verify_tree(arg.transport, arg.other)
        elif arg.mode == 'restore':
            restore(arg.transport, Path(arg.other))
        else:
            print(export(Path(arg.other), arg.transport))
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        print(f'ALFA state transport stopped: {e}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    os.umask(0o077)
    raise SystemExit(main())
