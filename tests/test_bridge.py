"""Exercise the native line protocol with the same executable used by the simulator."""
import json
import subprocess
from pathlib import Path


def run_bridge(*commands):
    build = Path(__file__).resolve().parents[1] / "build"
    paths = [build / name for name in ("book_bridge", "Release/book_bridge.exe", "book_bridge.exe")]
    exe = next((path for path in paths if path.is_file()), None)
    assert exe, "Build the C++ bridge with python run.py build"
    result = subprocess.run(
        [str(exe)], input="\n".join(commands) + "\n", text=True, capture_output=True, check=True, timeout=10
    )
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(replies) == len(commands)
    return replies


def test_bridge_matches_resting_prices_and_updates_depth():
    replies = run_bridge(
        "snapshot", "add 1 sell 10100 5", "add 2 sell 10050 3", "add 3 sell 10100 2",
        "add 4 buy 10100 7", "snapshot", "cancel 1", "add 5 buy 9900 3", "modify 5 10100 3", "reset",
    )
    assert replies[0] == replies[-1] == {"bids": [], "asks": [], "fills": []}
    assert replies[3]["asks"] == [[10050, 3], [10100, 7]]
    assert replies[4] == {"bids": [], "asks": [[10100, 3]], "fills": [[4, 2, 10050, 3], [4, 1, 10100, 4]]}
    assert replies[5] == {"bids": [], "asks": [[10100, 3]], "fills": []}
    assert replies[6]["asks"] == [[10100, 2]]
    assert replies[8] == {"bids": [[10100, 1]], "asks": [], "fills": [[5, 3, 10100, 2]]}


def test_bridge_rejects_bad_commands_without_mutating_the_book():
    invalid = [
        "", "bad", "reset extra", "cancel 1 extra", "cancel 2", "modify 2 100 1", "modify 1 0 5",
        "modify 1 99 2 extra", "add 1 sell 100 1", "add 2 bid 100 1", "add -2 buy 100 1",
        "add 2 buy 100 -1", "add 2 buy 100 1.5", "add 2 buy 100 18446744073709551616",
        "add 2 buy 9223372036854775808 1", "add 2 buy 100 18446744073709551615",
    ]
    replies = run_bridge("add 1 buy 100 5", *invalid, "snapshot", "add 2 sell 100 5")
    assert all(reply.get("error") for reply in replies[1:-2])
    assert replies[0] == replies[-2] == {"bids": [[100, 5]], "asks": [], "fills": []}
    assert replies[-1]["fills"] == [[1, 2, 100, 5]]


def test_bridge_limits_output_without_dropping_deeper_orders():
    bids = [f"add {i} buy {i} 1" for i in range(1, 52)]
    asks = [f"add {i} sell {i} 2" for i in range(101, 152)]
    replies = run_bridge(*bids, *asks, "cancel 51", "cancel 101")
    assert replies[-3]["bids"] == [[i, 1] for i in range(51, 1, -1)]
    assert replies[-3]["asks"] == [[i, 2] for i in range(101, 151)]
    assert replies[-1]["bids"][-1] == [1, 1]
    assert replies[-1]["asks"][-1] == [151, 2]
