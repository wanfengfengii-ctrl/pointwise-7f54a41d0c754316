"""Exercise fixed-beat requests that use the proposed double-beat sample inputs."""
import json

from tests.support import Rig, example_lineup


def expect(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def run_case(rig, programme, requests, states, airings):
    expect(rig.desk("/open", programme=programme, lineup=example_lineup())["state"], "open")
    copies = {}
    for name, text in (("school", "校门改从北口进。"), ("road", "施工车辆已让行。")):
        copy_id = f"{programme}-{name}"
        draft = rig.desk("/revision", copy_id=copy_id, text=text)
        expect(draft["state"], "registered")
        revision = draft["revision"]["revision"]
        review = rig.desk("/review", copy_id=copy_id, revision=revision, reviewer="陈老师", approved=True)
        expect(review["state"], "reviewed")
        released = rig.desk("/release", programme=programme, copy_id=copy_id, revision=revision, prompt_id=copy_id)
        expect(released["state"], "released")
        copies[name] = released["copy"]

    decisions = [rig.desk("/admit", programme=programme, request_id=request_id,
                          prompt_id=copies[name]["prompt_id"], beat=beat)
                 for request_id, beat, name in requests]
    expect([(item["state"], item.get("reason")) for item in decisions], states)
    rig.walk(1, 20, programme=programme)
    evidence = rig.playout("/evidence", programme=programme)
    expect(evidence["state"], "finished")
    receipts = evidence["receipts"]
    expect([(row["request_id"], row["beat"]) for row in receipts], airings)
    sealed = rig.desk("/seal", programme=programme, report_id=programme)
    expect(sealed["state"], "sealed")
    rows = sealed["report"]["airings"]
    expect([row["receipt"] for row in rows], receipts)
    names = {request_id: name for request_id, _, name in requests}
    expect([row["copy"] for row in rows], [copies[names[request_id]] for request_id, _ in airings])
    return {"decisions": decisions, "report": sealed["report"]}


def compare_fixed_requests(rig):
    accepted = ("accepted", None)
    conflict = ("rejected", "window_conflict")
    cases = (
        ("early-fixed", [("F", 10, "school"), ("C", 13, "road")],
         [accepted, conflict], [("F", 10)]),
        ("late-fixed", [("F", 20, "school"), ("D", 17, "road")],
         [accepted, conflict], [("F", 20)]),
        ("two-fixed", [("F1", 10, "school"), ("F2", 20, "school"), ("C", 13, "road")],
         [accepted, accepted, conflict], [("F1", 10), ("F2", 20)]),
        ("ordinary-pair", [("C", 13, "road"), ("D", 18, "road")],
         [accepted, accepted], [("C", 13), ("D", 18)]),
    )
    return {programme: run_case(rig, programme, requests, states, airings)
            for programme, requests, states, airings in cases}


def main():
    with Rig() as rig:
        results = compare_fixed_requests(rig)
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
