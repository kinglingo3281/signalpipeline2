"""Chronological holdout evaluation of entry-touch scores."""
import argparse
import json
from pathlib import Path
from statistics import mean
from evaluation.replay import instant, run


def bucket(score):
    return min(4,int(score*5))


def calibrate(results, minimum=30, train_fraction=.7, prior_strength=10):
    if not 0<train_fraction<1 or minimum<1 or prior_strength<=0:
        raise ValueError("invalid calibration configuration")
    rows=sorted((r for r in results if r["entry_touched"] is not None and r["trigger_score"] is not None),
                key=lambda r:instant(r["generated_at"]))
    if len(rows)<2*minimum:
        return {"status":"insufficient_data","eligible_count":len(rows)}
    split=instant(rows[int(len(rows)*train_fraction)]["generated_at"])
    train=[r for r in rows if instant(r["horizon_end"])<=split and instant(r["generated_at"])<split]
    test=[r for r in rows if instant(r["generated_at"])>=split]
    result={"train_count":len(train),"test_count":len(test),"purged_count":len(rows)-len(train)-len(test),"split_at":split.isoformat()}
    if min(len(train),len(test))<minimum:
        return dict(result,status="insufficient_data")
    baseline=mean(float(r["entry_touched"]) for r in train)
    rates={}
    counts={}
    for i in range(5):
        group=[r for r in train if bucket(r["trigger_score"])==i]
        counts[i]=len(group)
        rates[i]=(sum(float(r["entry_touched"]) for r in group)+prior_strength*baseline)/(len(group)+prior_strength)
    def brier(prediction):
        return mean((prediction(r)-float(r["entry_touched"]))**2 for r in test)
    return dict(result,status="evaluated",training_base_rate=baseline,bin_counts=counts,calibrated_bins=rates,
                raw_brier=brier(lambda r:r["trigger_score"]),baseline_brier=brier(lambda r:baseline),
                calibrated_brier=brier(lambda r:rates[bucket(r["trigger_score"])]))


def report(dataset,horizon_hours=24,fee_bps=0,minimum=30,max_start_delay_seconds=0):
    replay=run(dataset,horizon_hours,fee_bps,max_start_delay_seconds)
    rows=replay["results"]
    return {"dataset_kind":replay["dataset_kind"],"horizon_hours":horizon_hours,"max_start_delay_seconds":max_start_delay_seconds,"overall":calibrate(rows,minimum),
            "by_strategy":{key:calibrate([r for r in rows if r["strategy"]==key],minimum)
                           for key in sorted({r["strategy"] for r in rows})}}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset",type=Path)
    parser.add_argument("--horizon-hours",type=float,default=24)
    parser.add_argument("--minimum",type=int,default=30)
    parser.add_argument("--max-start-delay-seconds",type=float,default=0)
    args=parser.parse_args()
    print(json.dumps(report(json.loads(args.dataset.read_text()),args.horizon_hours,minimum=args.minimum,max_start_delay_seconds=args.max_start_delay_seconds),indent=2,allow_nan=False))
