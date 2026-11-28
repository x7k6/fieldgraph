import time


def wait_until(probe, description, timeout=10):
    deadline = time.monotonic() + timeout
    while True:
        value = probe()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise AssertionError(f"watcher did not {description} within {timeout}s")
        time.sleep(0.025)


def test_watcher_reconciles_create_edit_and_delete(engine, workspace):
    from backend.watcher import Watcher

    watcher = Watcher(engine, interval_seconds=0.05)
    try:
        watcher.start()
        status = watcher.status()
        assert status["enabled"] and status["interval_seconds"] > 0
        rel = "incoming/gauge.md"
        path = workspace.write(rel, "# Sandstone gauge\nThe red marker rose.\n")
        added = wait_until(lambda: engine.search("Sandstone", 1)["citations"], "index a new file")
        assert added[0]["path"] == rel
        workspace.write(rel, "# Tuffaceous gauge\nThe blue marker fell by six centimetres.\n")
        updated = wait_until(lambda: engine.search("Tuffaceous", 1)["citations"], "index the edit")
        assert updated[0]["path"] == rel and "six centimetres" in updated[0]["text"]
        assert not engine.search("Sandstone", 1)["citations"]
        path.unlink()
        wait_until(lambda: engine.documents(1, 0)["total"] == 0, "remove the deleted file")
        assert engine.document(updated[0]["document_id"]) is None
        assert not engine.search("Tuffaceous", 1)["citations"]
    finally:
        watcher.stop()


def test_zero_interval_stays_disabled_and_stop_ends_reconciliation(engine, workspace):
    from backend.watcher import Watcher

    workspace.write("early.txt", "A quiet morning at Sedge Well.\n")
    paused = Watcher(engine, 0)
    try:
        paused.start()
        assert paused.status()["enabled"] is False
        assert paused.status()["interval_seconds"] == 0
        assert engine.documents(1, 0)["total"] == 0
    finally:
        paused.stop()

    running = Watcher(engine, 0.05)
    try:
        running.start()
        wait_until(lambda: engine.documents(1, 0)["total"] == 1, "resume reconciliation")
    finally:
        running.stop()
    workspace.write("late.txt", "The second visit happened after polling stopped.\n")
    # In contrast to waiting for positive events, verifying *absence* needs a
    # quiet window spanning several full intervals after stop() returns.
    time.sleep(0.2)
    assert engine.documents(2, 0)["total"] == 1
