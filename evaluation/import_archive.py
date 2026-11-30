"""Import frozen analysis snapshots and candle CSV; no network requests."""
import argparse
import csv
from datetime import datetime,timezone,timedelta
import hashlib
import json
from pathlib import Path
from evaluation.replay import instant,number,parse_bars


def archive_candidates(record,legacy_offset=None):
    if record.get("generated_at"):
        timestamp=instant(record["generated_at"])
    else:
        if legacy_offset is None:
            raise ValueError("legacy timestamp requires explicit UTC offset in minutes")
        timestamp=datetime.strptime(record["timestamp"],"%Y%m%d_%H%M%S").replace(
            tzinfo=timezone(timedelta(minutes=legacy_offset))).astimezone(timezone.utc)
    timestamp=timestamp.isoformat()
    asset=record["asset"]
    current=number(record["current_price"])
    if current<=0:
        raise ValueError("invalid current price")
    seen=set()
    for section,strategy in [("price_targets","liquidation_continuation"),("ta_price_targets","liquidation_reversal")]:
        for side in ("long","short"):
            for row in record.get(section,{}).get(side+"_targets",[]):
                entry,stop,take=(number(row[k]) for k in ("entry_price","stop_loss","take_profit"))
                if entry==current or not (0<stop<entry<take if side=="long" else 0<take<entry<stop):
                    raise ValueError("invalid archived candidate geometry")
                mode="passive_limit" if (entry<current if side=="long" else entry>current) else "breakout_candidate"
                if row.get("entry_mode",mode)!=mode or row.get("strategy",strategy)!=strategy:
                    raise ValueError("archived metadata disagrees with prices")
                if strategy=="liquidation_reversal" and mode!="passive_limit":
                    raise ValueError("archived reversal was not passive")
                identity=(asset,timestamp,strategy,side,entry,stop,take)
                if identity in seen:
                    continue
                seen.add(identity)
                score=row.get("trigger_probability")
                if score is not None:
                    score=number(score)
                    if not 0<=score<=1:
                        raise ValueError("invalid trigger score")
                yield {"id":hashlib.sha256(repr(identity).encode()).hexdigest()[:24],"asset":asset,
                       "generated_at":timestamp,"strategy":strategy,"direction":side,"entry_mode":mode,
                       "entry_price":entry,"stop_loss":stop,"take_profit":take,"trigger_probability":score}


def build_archive(paths,candle_path,legacy_offset=None):
    signals={}
    rejected=[]
    hashes={}
    for path in sorted(paths):
        raw=path.read_bytes()
        try:
            records=list(archive_candidates(json.loads(raw),legacy_offset))
        except (ValueError,KeyError,TypeError) as exc:
            rejected.append({"file":path.name,"reason":str(exc)})
            continue
        hashes[path.name]=hashlib.sha256(raw).hexdigest()
        for record in records:
            if record["id"] in signals and record!=signals[record["id"]]:
                raise ValueError("conflicting duplicate candidate")
            signals[record["id"]]=record
    bars={}
    with candle_path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            bars.setdefault(row.pop("asset"),[]).append(row)
    for rows in bars.values():
        parse_bars(rows)
    return {"dataset_kind":"user_supplied_archive_unverified_provenance","signals":list(signals.values()),"bars":bars,
            "import_report":{"accepted_files":len(hashes),"rejected_files":rejected,"source_sha256":hashes,
                             "candles_sha256":hashlib.sha256(candle_path.read_bytes()).hexdigest()}}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("analysis_directory",type=Path)
    parser.add_argument("candles_csv",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--legacy-utc-offset-minutes",type=int)
    args=parser.parse_args()
    result=build_archive(args.analysis_directory.glob("*_enhanced_analysis_*.json"),args.candles_csv,args.legacy_utc_offset_minutes)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False))
    print(json.dumps({"signals":len(result["signals"]),**result["import_report"]},indent=2))
