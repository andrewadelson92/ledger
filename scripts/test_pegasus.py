"""Pegasus endpoint + occurrence checks on a throwaway SQLite DB.

    PEGASUS_TOKEN=t LEDGER_DB_PATH=/tmp/ledger_pegasus_test.db .venv/bin/python scripts/test_pegasus.py
"""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("PEGASUS_TOKEN", "test-token")
db_path = os.environ.setdefault("LEDGER_DB_PATH", "/tmp/ledger_pegasus_test.db")
if os.path.exists(db_path):
    os.remove(db_path)

from app import app, db  # noqa: E402
from models import Entry, User  # noqa: E402
import pegasus  # noqa: E402

TOKEN = os.environ["PEGASUS_TOKEN"]

with app.app_context():
    me = User(email="me@example.com", is_active=True)
    other = User(email="other@example.com", is_active=True)
    db.session.add_all([me, other])
    db.session.commit()
    now = datetime.utcnow()
    db.session.add_all([
        Entry(user_id=me.id, type="daily_planner", created_at=now - timedelta(days=1), payload={
            "focus": "Be kind",
            "diary_emotions": [{"name": "Content", "intensity": 4}],
            "diary_urges": [{"behavior": "Laying in bed", "intensity": 2}],
        }),
        Entry(user_id=me.id, type="skill_used", created_at=now, payload={"module": "M", "skill": "Observe", "note": ""}),
        Entry(user_id=me.id, type="thought_record", created_at=now, mark_for_review=True, payload={
            "situation": "Meeting", "automatic_thought": "They hate it",
            "emotions": [{"name": "Anxious", "intensity_before": 4}],
            "emotions_after": [{"name": "Anxious", "intensity_after": 2}],
        }),
        Entry(user_id=me.id, type="journal", created_at=now, payload={"text": "Private words"}),
        Entry(user_id=me.id, type="mantra_event", created_at=now, mark_for_review=True, payload={
            "action": "invoke", "mantra_id": "m1", "text": "This too shall pass", "journal": "Mantra note",
        }),
        Entry(user_id=me.id, type="mantra_event", created_at=now, payload={
            "action": "add", "mantra_id": "m2", "text": "One thing at a time", "journal": "",
        }),
        Entry(user_id=other.id, type="skill_used", created_at=now, payload={"module": "DT", "skill": "STOP"}),
    ])
    db.session.commit()

c = app.test_client()
start = (datetime.utcnow() - timedelta(days=7)).isoformat()
end = (datetime.utcnow() + timedelta(minutes=1)).isoformat()
q = f"/api/pegasus/entries?email=me@example.com&start={start}&end={end}"

r = c.get(q)
assert r.status_code == 401, r.status_code
r = c.get(q, headers={"Authorization": "Bearer wrong"})
assert r.status_code == 401, r.status_code

r = c.get(q, headers={"Authorization": f"Bearer {TOKEN}"})
assert r.status_code == 200, r.status_code
data = r.get_json()
assert data["user_found"] is True
skills = [s["skill"] for d in data["days"].values() for s in d["skills"]]
assert skills == ["Observe"], skills  # other user's STOP never appears
assert any(d["diary"] for d in data["days"].values())
assert any(d["type"] == "thought_record" and d["mark_for_review"] for d in data["discuss"])
assert data["journal"] == [], "journal excluded by default"
mantras = [m for d in data["days"].values() for m in d.get("mantras", [])]
assert {m["text"] for m in mantras} == {"This too shall pass", "One thing at a time"}, mantras
assert all(m["note"] == "" for m in mantras), "mantra notes follow include_journal"
marked = [d for d in data["discuss"] if d["type"] == "mantra_event"]
assert len(marked) == 1 and marked[0]["summary"] == "This too shall pass" and marked[0]["mark_for_review"]

r = c.get(q + "&include_journal=1", headers={"Authorization": f"Bearer {TOKEN}"})
assert r.get_json()["journal"][0]["text"] == "Private words"
assert any(m["note"] == "Mantra note" for d in r.get_json()["days"].values() for m in d["mantras"])

r = c.get(q.replace("me@example.com", "nobody@example.com"), headers={"Authorization": f"Bearer {TOKEN}"})
assert r.get_json()["user_found"] is False

with app.app_context():
    me_id = User.query.filter_by(email="me@example.com").one().id
    by_type = {e.type: e for e in Entry.query.filter_by(user_id=me_id).all()}
    assert pegasus.occurrence_for(by_type["daily_planner"])["trigger_type"] == "diary_card"
    occ = pegasus.occurrence_for(by_type["skill_used"])
    assert occ["trigger_type"] == "skill_used" and occ["detail"]["modules"] == ["M"], occ
    checkin_entry = Entry(user_id=me_id, type="checkin", created_at=now, payload={"emotions": [{"name": "Fear", "intensity": 4}]})
    db.session.add(checkin_entry)
    db.session.commit()

    sent = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"ok": true, "status": "recorded", "landed": []}'

    def fake_urlopen(req, timeout=None):
        import json
        sent.append(json.loads(req.data.decode("utf-8")))
        return FakeResponse()

    os.environ["LONG_TRACK_URL"] = "http://longtrack.invalid"
    real_urlopen = pegasus.urllib.request.urlopen
    pegasus.urllib.request.urlopen = fake_urlopen
    try:
        for entry_type in ("checkin", "journal"):
            entry = checkin_entry if entry_type == "checkin" else by_type["journal"]
            assert pegasus.send_occurrence(entry, base_url="http://ledger.invalid")["ok"]
    finally:
        pegasus.urllib.request.urlopen = real_urlopen
        os.environ.pop("LONG_TRACK_URL")
    assert [(s["trigger_type"], s["label"], s["deleted"]) for s in sent] == [
        ("checkin", "Check-in", False),
        ("journal", "Journal entry", False),
    ], sent
    for s in sent:
        assert "Fear" not in str(s) and "Private words" not in str(s), "no inner content leaves Ledger"

with app.app_context():
    me = User.query.filter_by(email="me@example.com").one()
    me.set_password("testpass123")
    db.session.add(Entry(
        user_id=me.id,
        type="daily_planner",
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        payload={"committed_actions": [
            {"text": "Evening prayer", "responsibility_id": 1, "place": "owe", "responsibility_text": "Prayer"},
            {"text": "Take a walk", "responsibility_id": 2, "place": "owe", "responsibility_text": "Walk"},
        ]},
    ))
    db.session.commit()
    entry_id = Entry.query.filter_by(user_id=me.id, type="daily_planner").order_by(Entry.id.desc()).first().id

def fake_done(email, actions):
    assert [a["text"] for a in actions] == ["Evening prayer", "Take a walk"]
    return [True, False]

real_done = pegasus.committed_actions_done
real_fetch = pegasus.fetch_responsibilities
pegasus.committed_actions_done = fake_done
pegasus.fetch_responsibilities = lambda email: []
try:
    home = app.test_client()
    assert home.post("/login", data={"email": "me@example.com", "password": "testpass123"}).status_code in (302, 303)
    page = home.get("/").get_data(as_text=True)
    assert page.find("Evening prayer") < page.find("Take a walk")
    assert 'href="/pegasus"' in page
    assert ">Pegasus</a>" in page
    pegasus_page = home.get("/pegasus")
    assert pegasus_page.status_code == 200
    assert "two apps for one practice" in pegasus_page.get_data(as_text=True)
    settings_page = home.get("/settings").get_data(as_text=True)
    assert "two apps for one practice" not in settings_page
    assert "History" in page and "tab=log" in page
    assert "Sign out (me@example.com)" in page
    assert "How to use Ledger" in page
    assert 'line-through decoration-zinc-300">Evening prayer' in page
    assert 'text-zinc-900">Take a walk' in page
    detail = home.get(f"/entry/{entry_id}").get_data(as_text=True)
    assert 'line-through decoration-zinc-300">Evening prayer' in detail
    assert 'text-zinc-900">Take a walk' in detail
finally:
    pegasus.committed_actions_done = real_done
    pegasus.fetch_responsibilities = real_fetch

print("ledger pegasus OK")
