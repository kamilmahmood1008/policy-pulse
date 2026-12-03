"""Free checks for flashpoint_client. Usage:
    python test_client.py          # mock-mode test: cache, spend log, no network
    python test_client.py auth     # FREE: log in only, prints 'auth ok'
    python test_client.py probe    # FREE: ask for demographics w/o paying, inspect the 402
"""
import os
import sys

import flashpoint_client as fp

ARGS = {"location": "78701"}


def mock_test():
    assert fp.is_mock_mode(), "run with MOCK_MODE unset (default on)"
    events = []
    # cached real response is served first
    real = fp.call_tool("demographics", ARGS, on_event=events.append)
    assert not real.get("mock"), "cached real response should be served first"
    assert fp.unwrap(real)["demographics"]["age"]["totalPopulation"] == 10659
    # an uncached location gets a realistic mock fixture (no network, no spend)
    before = fp.total_spend()
    r = fp.call_tool("demographics", {"location": "00001"}, on_event=events.append)
    assert r.get("mock") is True, r
    inner = fp.unwrap(r)
    assert inner["_mock"] is True and "demographics" in inner, inner.keys()
    assert fp.total_spend() == before
    # real calls must be refused without allow_paid, even if someone flips mock off
    os.environ["MOCK_MODE"] = "0"
    try:
        fp.call_tool("demographics", {"location": "00000"})
        raise SystemExit("FAIL: paid call was not blocked")
    except fp.PaidCallNotAllowed:
        pass
    finally:
        os.environ["MOCK_MODE"] = "1"
    assert fp.expected_cost("panel", {"action": "create_and_run"}) == 0.60
    assert "run" not in fp.PANEL_PRICES
    assert fp.timeout_for("tool_survey") == 660 and fp.timeout_for("panel") == 3000
    assert fp.timeout_for("presentation") == 300 and fp.timeout_for("demographics") == 120
    print("mock test ok; events:", events, "| total spend:", fp.total_spend())


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "mock"
    if mode == "auth":
        fp.get_jwt(force=True)
        print("auth ok")
    elif mode == "probe":
        print(fp.probe_402("demographics", ARGS))
    else:
        mock_test()
