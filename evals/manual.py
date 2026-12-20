"""Prepare blinded review forms and aggregate explicitly completed human scores."""
import argparse
import json
import random
from pathlib import Path

from .run import load_cases

DIMENSIONS = ("diagnosis", "evidence", "scope", "test_usefulness")

def prepare(report, seed):
    cases, frozen = load_cases()
    if report.get("mode") != "live_claude" or report.get("cases_sha256") != frozen["cases_sha256"]:
        raise ValueError("Expected a live report from the current frozen cases.")
    labels = {case["id"]:case for case in cases}
    items = []
    for record in report["records"]:
        case = labels[record["id"]]
        for configuration, result in record["live"].items():
            design = result.get("design")
            evidence = result.get("designer_evidence", result.get("evidence", []))
            items.append({"case_id":case["id"],"configuration":configuration,"task":case["task"],"kind":case["kind"],"rubric":{"required_facts":case["required_facts"],"allowed_alternatives":case["allowed_alternatives"],"expected_abstention":case["expected_abstention"],"regression_checks":case["regression_checks"]},"status":"response available" if design else "no response", "design":design,"evidence":evidence})
    random.Random(seed).shuffle(items)
    blind, mapping = [], {}
    for index, item in enumerate(items, 1):
        key = "R" + str(index).zfill(4)
        mapping[key] = {"case_id":item.pop("case_id"), "configuration":item.pop("configuration")}
        blind.append({"review_id":key,**item,"scores":{name:None for name in DIMENSIONS},"claims_reviewed":None,"claims_supported":None,"patch_applicable":None,"correct_abstention":None,"notes":""})
    return {"cases_sha256":frozen["cases_sha256"],"items":blind}, {"cases_sha256":frozen["cases_sha256"],"mapping":mapping}

def aggregate(review, mapping):
    if review["cases_sha256"] != mapping["cases_sha256"]:
        raise ValueError("Review and mapping do not belong together.")
    review_ids = [item["review_id"] for item in review["items"]]
    if len(review_ids) != len(set(review_ids)) or set(review_ids) != set(mapping["mapping"]):
        raise ValueError("Review IDs must match the mapping exactly, without duplicates.")
    groups = {}
    for item in review["items"]:
        config = mapping["mapping"][item["review_id"]]["configuration"]
        group = groups.setdefault(config,{"dimension_values":{d:[] for d in DIMENSIONS},"claims_supported":0,"claims_reviewed":0,"patch_applicable":[],"correct_abstention":[]})
        for dimension in DIMENSIONS:
            value = item["scores"].get(dimension)
            if value is not None:
                if type(value) is not int or value not in (0,1,2): raise ValueError("Scores must be 0, 1, 2 or null.")
                group["dimension_values"][dimension].append(value)
        reviewed, supported = item.get("claims_reviewed"), item.get("claims_supported")
        if reviewed is not None or supported is not None:
            if type(reviewed) is not int or type(supported) is not int or not 0 <= supported <= reviewed:
                raise ValueError("Claim counts must be nonnegative integers and supported cannot exceed reviewed.")
            group["claims_reviewed"] += reviewed; group["claims_supported"] += supported
        for field in ("patch_applicable","correct_abstention"):
            value = item.get(field)
            if value is not None:
                if type(value) is not bool: raise ValueError(field + " must be true, false or null.")
                if field == "correct_abstention" and not item["rubric"]["expected_abstention"]:
                    raise ValueError("Score correct abstention only for missing-evidence cases.")
                group[field].append(value)
    output = {}
    for config, group in groups.items():
        dimensions = {name:{"mean":sum(values)/len(values) if values else None,"denominator":len(values)} for name,values in group["dimension_values"].items()}
        def ratio(values): return {"numerator":sum(values),"denominator":len(values),"rate":sum(values)/len(values) if values else None}
        output[config] = {"scores":dimensions,"supported_claims":{"numerator":group["claims_supported"],"denominator":group["claims_reviewed"]},"applicable_patches":ratio(group["patch_applicable"]),"correct_abstentions":ratio(group["correct_abstention"])}
    return output

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    create=sub.add_parser("prepare"); create.add_argument("report"); create.add_argument("--out",required=True); create.add_argument("--seed",type=int,default=42)
    score=sub.add_parser("aggregate"); score.add_argument("review"); score.add_argument("mapping")
    args=parser.parse_args()
    if args.command == "prepare":
        report=json.loads(Path(args.report).read_text(encoding="utf-8")); review,mapping=prepare(report,args.seed)
        folder=Path(args.out); folder.mkdir(parents=True,exist_ok=True)
        for name,data in (("blind_review.json",review),("mapping_private.json",mapping)):
            with (folder/name).open("x",encoding="utf-8",newline="\n") as file:
                json.dump(data,file,indent=2,ensure_ascii=False); file.write("\n")
        print("Wrote blind_review.json and mapping_private.json. Keep the mapping hidden until scoring is complete.")
    else:
        review=json.loads(Path(args.review).read_text(encoding="utf-8")); mapping=json.loads(Path(args.mapping).read_text(encoding="utf-8"))
        print(json.dumps(aggregate(review,mapping),indent=2))

if __name__ == "__main__": main()
