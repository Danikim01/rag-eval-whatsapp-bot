import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "verify_duo.py"


def _load_duo():
    spec = importlib.util.spec_from_file_location("verify_duo", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def duo():
    return _load_duo()


def test_solo_scenario_passes(duo) -> None:
    result = duo.run_scenario("solo")
    assert result["pass"], result.get("problems")


def test_edges_scenario_passes(duo) -> None:
    result = duo.run_scenario("edges")
    assert result["pass"], result.get("problems")
    assert result["mode"] == "edges"
    names = {c["name"] for c in result["checks"]}
    assert "edge_yes_si_confirmar_webhook" in names
    assert "edge_owner_reject_typed" in names
    assert "edge_reject_sinmotivo" in names
    assert "edge_second_approve_ack" in names
    assert "edge_forged_client_button" in names
    assert "edge_bad_stock_still_approves" in names
    assert "edge_media_owner" in names
    assert "edge_dup_button_id" in names
    assert "edge_concurrent_owners_approve" in names
    by_name = {c["name"]: c for c in result["checks"]}
    assert by_name["edge_concurrent_owners_approve"]["pass"]
    concurrent = result["concurrent_owners"]
    assert concurrent["wins"] == 1, concurrent
    assert concurrent["dones"] == 1, concurrent
    assert concurrent["estado"] == "aprobado", concurrent
