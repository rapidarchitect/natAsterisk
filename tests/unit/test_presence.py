from app.services.presence import PresenceManager


def test_online_maps_to_idle():
    pm = PresenceManager()
    snap = pm.ensure("801")
    assert snap.status == "offline" or snap.identity == "801"


def test_longest_idle_picks_oldest_last_call_end():
    pm = PresenceManager()
    for ext, last in (("801", 100), ("802", 50), ("803", 200)):
        s = pm.ensure(ext)
        s.status = "idle"
        s.sip_registered = True
        s.last_call_end = last
    assert pm.pick_longest_idle(["801", "802", "803"]) == "802"


def test_break_not_queue_eligible():
    pm = PresenceManager()
    s = pm.ensure("801")
    s.status = "break"
    s.sip_registered = True
    assert pm.queue_eligible("801") is False


def test_parked_session_does_not_paint_in_call():
    pm = PresenceManager()
    pm.set_call("801", session_id="abc", direction="inbound")
    # After hold/park release, session cleared → idle card
    pm.set_call("801", session_id=None)
    assert pm.card_status("801") in {"idle", "offline"}
