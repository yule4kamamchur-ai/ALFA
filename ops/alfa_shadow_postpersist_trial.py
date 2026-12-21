"""Proposed ALFA postpersist integration boundary; no hosted transport."""
from dataclasses import dataclass
import os

@dataclass(frozen=True)
class Result:
    paper_exit:int
    shadow_status:str

def after_persist(*,mode,hosted,ordinary_exit,persist_requested,persist_step_outcome,deliver):
    """No callback before a real persisted status; fixture transport only."""
    if mode!="DETACHED_FIXTURE_ONLY" or hosted is not False:
        return Result(ordinary_exit,"PAPER_ONLY_SHADOW_OFF")
    if (type(ordinary_exit) is not int or ordinary_exit!=0 or
        persist_requested is not True or persist_step_outcome!="success"):
        return Result(ordinary_exit,"PAPER_ONLY_PERSIST_UNVERIFIED")
    try:
        out=deliver()
        status=out.public_status
        if out.paper_exit!=ordinary_exit or status not in {
            "CREATED_FIXTURE_ONLY","DEDUP_PRIOR_FIXTURE_ONLY",
            "PAPER_ONLY_PRIVATE_COVERAGE_GAP","PAPER_ONLY_GENERATION_CONFLICT",
            "PAPER_ONLY_NO_PRIVATE_AUTHORITY","PAPER_ONLY_SOURCE_OR_SCOPE_UNVERIFIED",
        }:return Result(ordinary_exit,"PAPER_ONLY_SHADOW_UNCONFIRMED")
        return Result(ordinary_exit,status)
    except Exception:
        return Result(ordinary_exit,"PAPER_ONLY_SHADOW_UNCONFIRMED")

if __name__=="__main__":
    # Reviewed no-provider executable: even a mistakenly changed flag cannot
    # enable a hosted send, read a secret, recapture, or expose the packet.
    x=after_persist(mode=os.environ.get("ALFA_PASSIVE_SHADOW_MODE","OFF"),
        hosted=os.environ.get("GITHUB_ACTIONS","").lower()=="true",
        ordinary_exit=0,persist_requested=os.environ.get("ALFA_PASSIVE_PERSIST_REQUESTED")=="true",
        persist_step_outcome=os.environ.get("ALFA_PASSIVE_PERSIST_OUTCOME"),
        deliver=lambda:None)
    print(x.shadow_status)
