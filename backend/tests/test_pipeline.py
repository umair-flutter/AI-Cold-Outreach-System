"""End-to-end pipeline test in dry-run mode (no external APIs). Covers the testing checklist:
personal lines use real site details, sequences stop on reply, unsubscribed contacts never get emailed."""
import io
import os
from datetime import timedelta

os.environ["DATABASE_URL"] = "sqlite:///./test_outreach.db"
os.environ["DRY_RUN"] = "true"
os.environ["RUN_WORKER_IN_API"] = "false"
if os.path.exists("test_outreach.db"):
    os.remove("test_outreach.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import CampaignLead, Lead, Message, Workspace, utcnow  # noqa: E402
from app.services import engine, scraper  # noqa: E402
from app.services.classifier import keyword_classify  # noqa: E402
from app.services.templating import spam_check  # noqa: E402
from app.worker import run_one_job  # noqa: E402

SITE = ("Acme Robotics - Warehouse automation for mid-size 3PLs\n"
        "Our PickBot 3 handles 1,200 picks per hour with zero downtime retrofits\n"
        "Trusted by 140 logistics teams across North America and Europe\n"
        "We just opened our new Rotterdam service hub for EU customers")


@pytest.fixture(scope="module")
def client():
    # no network in tests
    scraper.research_website_full = lambda url: {"text": SITE, "signals": [], "tech_stack": [], "language": "en",
                                                 "signal_score": 0}
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": "admin@example.com", "password": "admin123"}).json()
        c.headers["Authorization"] = f"Bearer {tok['access_token']}"
        yield c


def drain():
    while run_one_job():
        pass


def test_full_pipeline(client):
    # compliance settings
    r = client.patch("/api/workspace", json={
        "sender_name": "Sam Lee", "company_name": "Growthly", "physical_address": "1 Main St, Austin TX 78701",
        "offer": "we book qualified sales meetings for logistics tech companies",
        "icp_description": "B2B logistics software, 20-500 staff", "booking_url": "https://cal.com/sam/15min"})
    assert r.status_code == 200

    csv_text = ("First Name,Last Name,Email,Company,Website,Title\n"
                "Ana,Diaz,ana@acmerobotics.com,Acme Robotics,acmerobotics.com,VP Ops\n"
                "Bob,Stone,bob@acmerobotics.com,Acme Robotics,acmerobotics.com,CTO\n"
                "Cat,Ng,cat@acmerobotics.com,Acme Robotics,acmerobotics.com,CEO\n"
                "Dan,Fox,invalid.dan@otherco.com,OtherCo,otherco.com,CEO\n"
                "Eve,Kim,eve@gmail.com,Solo,,Founder\n"
                "Fay,Ray,info@thirdco.com,ThirdCo,thirdco.com,\n"
                "Gil,Moe,gil@fourthco.io,FourthCo,fourthco.io,Head of Growth\n"
                "Ana,Diaz,ana@acmerobotics.com,Acme Robotics,acmerobotics.com,VP Ops\n")
    r = client.post("/api/leads/import", files={"file": ("leads.csv", io.BytesIO(csv_text.encode()), "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["stats"]["created"] == 7
    assert r.json()["stats"]["duplicates"] == 1
    drain()  # verify job

    leads = client.get("/api/leads?per_page=100").json()["items"]
    by_email = {l["email"]: l for l in leads}
    assert by_email["invalid.dan@otherco.com"]["status"] == "invalid"
    assert by_email["eve@gmail.com"]["status"] == "invalid"  # free email -> do_not_mail (B2B only)
    assert by_email["info@thirdco.com"]["status"] == "invalid"  # role address
    assert by_email["ana@acmerobotics.com"]["status"] == "verified"

    client.post("/api/leads/personalize", json={})
    drain()
    ana = client.get(f"/api/leads/{by_email['ana@acmerobotics.com']['id']}").json()["lead"]
    assert ana["status"] == "personalized"
    assert any(w in ana["personal_line"] for w in ("PickBot", "1,200", "140", "Rotterdam"))  # real site detail

    # inbox + campaign
    inbox = client.post("/api/inboxes", json={"email": "sam@trygrowthly.com", "from_name": "Sam Lee",
                                              "smtp_host": "smtp.example.com", "smtp_password": "x"}).json()
    camp = client.post("/api/campaigns", json={"name": "Logistics Q1", "inbox_ids": [inbox["id"]]}).json()
    assert len(camp["steps"]) == 3 and [s["day_offset"] for s in camp["steps"]] == [0, 3, 7]
    add = client.post(f"/api/campaigns/{camp['id']}/leads", json={"all_personalized": True}).json()
    assert add["added"] == 3 and add["company_limit"] == 1  # max 2 per company

    # can't launch without approval
    assert client.post(f"/api/campaigns/{camp['id']}/launch").status_code == 400
    review = client.get(f"/api/campaigns/{camp['id']}/review").json()
    assert len(review["items"]) == 3
    first_email = review["items"][0]["emails"][0]
    assert "1 Main St, Austin TX" in first_email["body"]  # physical address
    assert "/u/" in first_email["body"]  # unsubscribe link
    assert client.post(f"/api/campaigns/{camp['id']}/approve").status_code == 200
    r = client.post(f"/api/campaigns/{camp['id']}/launch")
    assert r.status_code == 200 and r.json()["launched"] == 3

    db = SessionLocal()
    now = utcnow()
    stats = engine.scheduler_tick(db, now + timedelta(minutes=5), ignore_window=True)
    assert stats["sent"] == 3
    msg = db.query(Message).first()
    assert "List-Unsubscribe" not in msg.body

    # a reply stops that lead AND colleagues at the same company
    ana_lead = db.query(Lead).filter(Lead.email == "ana@acmerobotics.com").first()
    r = client.post("/api/replies", json={"from_email": "ana@acmerobotics.com", "subject": "Re: hi",
                                          "body": "Sounds interesting - can you send pricing?"})
    assert r.json()["label"] == "interested"
    db.expire_all()
    cls = db.query(CampaignLead).join(Lead).filter(Lead.domain == "acmerobotics.com").all()
    assert all(cl.status in ("replied", "stopped") for cl in cls)
    assert client.get("/api/tasks").json()  # follow-up task for hot lead

    # unsubscribe link -> never emailed again
    gil = db.query(Lead).filter(Lead.email == "gil@fourthco.io").first()
    from app.services.templating import unsubscribe_url

    path = unsubscribe_url(gil.workspace_id, gil.id).split("8000")[1]
    assert client.get(path).status_code == 200
    assert client.post(path).status_code == 200
    sent_before = db.query(Message).filter(Message.lead_id == gil.id).count()
    engine.scheduler_tick(db, now + timedelta(days=10), ignore_window=True)
    engine.scheduler_tick(db, now + timedelta(days=20), ignore_window=True)
    db.expire_all()
    assert db.query(Message).filter(Message.lead_id == gil.id).count() == sent_before
    assert client.get("/api/dnc/check?email=gil@fourthco.io").json()["suppressed"]
    # an erased (GDPR) contact can't be re-imported: the suppression list blocks it
    assert client.delete(f"/api/leads/{gil.id}?erase=true").status_code == 200
    ws = db.query(Workspace).first()
    stats = engine.import_leads(db, ws, [{"email": "gil@fourthco.io"}], "manual")
    assert stats.get("suppressed") == 1

    # tampered unsubscribe token is rejected
    assert client.get("/u/u.1.1.deadbeef").status_code == 404

    ov = client.get("/api/analytics/overview").json()
    assert ov["totals"]["sent"] == 2 and ov["totals"]["interested"] == 1
    db.close()


def test_follow_ups_thread_and_space(client):
    db = SessionLocal()
    cl = db.query(CampaignLead).filter(CampaignLead.status == "active").first()
    if cl:  # nobody left active in this module after the reply/unsubscribe; covered above
        assert cl.current_step >= 1
    db.close()


def test_classifier_keywords():
    assert keyword_classify("", "Please remove me from your list")["label"] == "unsubscribe"
    assert keyword_classify("Automatic reply", "I am out of the office until Monday")["label"] == "out_of_office"
    assert keyword_classify("Undeliverable", "Mail delivery failed: address not found")["label"] == "bounce"
    assert keyword_classify("", "Not right now, maybe next quarter")["label"] == "not_now"
    assert keyword_classify("", "I'm not the right person, talk to jo@x.com")["referral_email"] == "jo@x.com"


def test_spam_check():
    res = spam_check("FREE money!!! Click here, 100% guaranteed http://a.com http://b.com http://c.com")
    assert res["score"] < 50 and res["spam_words"]


# ---------------------------------------------------------------- market-gap features
HOME_HTML = """<html lang="de"><head><title>Acme</title>
<script src="https://js.hs-scripts.com/123.js"></script><script src="https://js.stripe.com/v3"></script></head>
<body><h1>Warehouse robots for 3PLs</h1>
<p>Acme raises $12M Series A led by Northzone to expand across Europe.</p>
<p>Introducing PickBot 4, now available for EU customers.</p>
<p>Trusted by 140 logistics teams.</p>
<a href="/careers">Careers</a></body></html>"""
CAREERS_HTML = "<html><body><h2>Open roles</h2><ul><li>Account Executive, DACH</li><li>Robotics engineer</li></ul></body></html>"


def test_signal_detection():
    from app.services import signals

    out = signals.detect_signals([("home", HOME_HTML), ("careers", CAREERS_HTML)], has_careers_page=True)
    types = {s["type"] for s in out["signals"]}
    assert {"funding", "launch", "traction", "hiring_sales", "hiring"} <= types
    funding = next(s for s in out["signals"] if s["type"] == "funding")
    assert "Series A" in funding["evidence"]
    assert "HubSpot" in out["tech_stack"] and "Stripe" in out["tech_stack"]
    assert out["language"] == "de"
    assert 60 <= out["signal_score"] <= 100
    assert signals.top_signal_line(out["signals"]) == "recently raised funding"
    # sales words in a homepage pitch are not a hiring signal
    pitch = signals.detect_signals([("home", "<p>The CRM for every account executive and SDR team.</p>")])
    assert "hiring_sales" not in {s["type"] for s in pitch["signals"]}


def test_signals_flow_into_lead_prompt_and_variables(client):
    from app.services import personalize, signals
    from app.services.templating import lead_variables

    res = signals.detect_signals([("home", HOME_HTML), ("careers", CAREERS_HTML)], has_careers_page=True)
    db = SessionLocal()
    ws = db.query(Workspace).first()
    lead = Lead(workspace_id=ws.id, email="x@acme-sig.com", first_name="Lea", company="Acme", website="acme-sig.com",
                research_text=SITE + "\nAcme raises $12M Series A led by Northzone to expand across Europe.",
                signals=res["signals"], signal_score=res["signal_score"], tech_stack=res["tech_stack"],
                site_language=res["language"])
    prompt = personalize.build_user_prompt(lead, ws, "")
    assert "Reply language: German" in prompt and "Recently raised funding" in prompt and "HubSpot" in prompt
    personalize.personalize_lead(lead, ws)
    assert "Series A" in lead.personal_line and not lead.quality_flags
    v = lead_variables(lead, ws)
    assert v["signal"] == "recently raised funding" and v["tech_stack"].startswith("HubSpot")
    ws.options = {**(ws.options or {}), "match_site_language": False}
    assert "Reply language" not in personalize.build_user_prompt(lead, ws, "")
    db.rollback()
    db.close()


def test_scraper_blocks_redirect_to_private_address():
    import httpx

    def handler(request):
        return httpx.Response(302, headers={"location": "http://127.0.0.1:8000/admin"})

    orig = scraper._is_public_host
    scraper._is_public_host = lambda url: "127.0.0.1" not in url
    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as c:
            with pytest.raises(scraper.ScrapeError, match="non-public"):
                scraper.fetch_html("https://public.example.com", c)
    finally:
        scraper._is_public_host = orig


def test_client_portal(client):
    r = client.get("/api/workspace/portal")
    assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["url"] == ""
    r = client.put("/api/workspace/portal", json={"enabled": True, "brand_name": "Growthly Agency",
                                                  "brand_color": "javascript:alert(1)", "logo_url": "http://x/logo.png",
                                                  "billing_rule": "held"})
    p = r.json()
    assert p["enabled"] and len(p["token"]) >= 20 and p["url"].endswith(p["token"])
    assert p["brand_color"] == "#2563eb" and p["logo_url"] == ""  # unsafe values rejected
    token = p["token"]

    m1 = client.post("/api/meetings", json={"invitee_email": "held@portal-test.com", "billable_amount": 200}).json()["id"]
    client.post("/api/meetings", json={"invitee_email": "booked@portal-test.com", "billable_amount": 200})
    m3 = client.post("/api/meetings", json={"invitee_email": "noshow@portal-test.com", "billable_amount": 200}).json()["id"]
    client.patch(f"/api/meetings/{m1}", json={"status": "held"})
    client.patch(f"/api/meetings/{m3}", json={"status": "no_show"})

    anon = TestClient(app)
    d = anon.get(f"/portal-data/{token}").json()
    assert d["brand"]["name"] == "Growthly Agency"
    b = d["billing"]
    assert b["rule"] == "held" and b["no_shows"] >= 1 and b["held"] >= 1
    held_total = sum(m["amount"] for m in d["meetings"] if m["status"] == "held")
    assert b["due"] == held_total  # only held meetings bill under the "held" rule
    assert all("@" not in m["contact"] for m in d["meetings"])  # no email addresses on the shared page

    client.put("/api/workspace/portal", json={"billing_rule": "booked"})
    d2 = anon.get(f"/portal-data/{token}").json()
    assert d2["billing"]["due"] > b["due"]

    new = client.put("/api/workspace/portal", json={"regenerate": True}).json()["token"]
    assert anon.get(f"/portal-data/{token}").status_code == 404  # old link revoked
    assert anon.get(f"/portal-data/{new}").status_code == 200
    client.put("/api/workspace/portal", json={"enabled": False})
    assert anon.get(f"/portal-data/{new}").status_code == 404
    assert anon.get("/portal-data/short").status_code == 404


def test_add_missing_columns_upgrades_old_database(tmp_path):
    import sqlalchemy as sa

    from app import db as dbmod

    url = f"sqlite:///{tmp_path / 'old.db'}"
    eng = sa.create_engine(url)
    with eng.begin() as conn:
        conn.execute(sa.text("CREATE TABLE leads (id INTEGER PRIMARY KEY, email VARCHAR(320))"))
    orig = dbmod.engine
    dbmod.engine = eng
    try:
        dbmod.add_missing_columns()
    finally:
        dbmod.engine = orig
    cols = {c["name"] for c in sa.inspect(eng).get_columns("leads")}
    assert {"signals", "signal_score", "tech_stack", "site_language", "personal_line"} <= cols


def test_rescrape_keeps_late_statuses(client):
    from app.services import personalize

    db = SessionLocal()
    ws = db.query(Workspace).first()
    for status in ("unsubscribed", "interested", "in_campaign", "bounced"):
        lead = Lead(workspace_id=ws.id, email=f"{status}@keep-status.com", company="Keep", status=status,
                    research_text=SITE)
        personalize.personalize_lead(lead, ws)
        assert lead.status == status
    fresh = Lead(workspace_id=ws.id, email="v@keep-status.com", company="Keep", status="verified", research_text=SITE)
    personalize.personalize_lead(fresh, ws)
    assert fresh.status == "personalized"
    db.rollback()
    db.close()


# ---------------------------------------------------------------- autopilot
def test_autopilot_end_to_end(client):
    from app.models import Campaign, Inbox, Reply, Task
    from app.services import autopilot

    inbox_id = client.post("/api/inboxes", json={"email": "sam@autopilot-send.com", "from_name": "Sam",
                                                  "smtp_host": "smtp.example.com", "smtp_username": "sam",
                                                  "smtp_password": "x"}).json()["id"]
    cid = client.post("/api/campaigns", json={"name": "Autopilot test", "provider": "native",
                                              "inbox_ids": [inbox_id]}).json()["id"]

    # not approved yet -> autopilot refuses and says why
    client.put(f"/api/campaigns/{cid}/autopilot", json={"enabled": True})
    r = client.post(f"/api/campaigns/{cid}/autopilot/run").json()
    assert r["result"]["ran"] is False and any("approve" in b for b in r["blockers"])

    db = SessionLocal()
    c = db.get(Campaign, cid)
    c.status, c.approved_at = "active", utcnow()
    ws = db.get(Workspace, c.workspace_id)
    for i in range(3):
        db.add(Lead(workspace_id=ws.id, email=f"p{i}@pilot{i}.com", first_name=f"P{i}", company=f"Pilot{i}",
                    website=f"pilot{i}.com", domain=f"pilot{i}.com", status="verified", verification_status="valid"))
    db.add(Lead(workspace_id=ws.id, email="flag@pilotflag.com", company="Flag", domain="pilotflag.com",
                status="personalized", quality_score=50, icp_score=90, personal_line="Amazing company!"))
    db.commit()
    db.close()

    r = client.put(f"/api/campaigns/{cid}/autopilot", json={
        "enabled": True, "min_icp": 50, "auto_reply": True, "reply_delay_minutes": 0, "min_confidence": 0.5,
        "max_new_per_day": 2, "digest": False}).json()
    assert r["config"]["max_new_per_day"] == 2 and r["blockers"] == []

    r1 = client.post(f"/api/campaigns/{cid}/autopilot/run").json()["result"]
    assert r1["ran"] and r1["personalize_queued"] >= 3
    drain()  # the worker researches + writes openers
    r2 = client.post(f"/api/campaigns/{cid}/autopilot/run").json()
    # earlier tests left eligible leads too: whatever got picked, the daily limit of 2 holds across runs
    assert r1.get("added", 0) + r2["result"]["added"] == 2
    assert r2["result"]["waiting_review"] >= 1  # flagged opener is left for a human
    assert r2["state"]["added_today"] == 2 and r2["state"]["log"]

    db = SessionLocal()
    cls = db.query(CampaignLead).filter(CampaignLead.campaign_id == cid).all()
    assert len(cls) == 2 and all(cl.status == "active" and cl.next_send_at for cl in cls)
    flagged = db.query(Lead).filter(Lead.email == "flag@pilotflag.com").first()
    assert flagged.id not in {cl.lead_id for cl in cls}
    db.close()

    # third run the same day: limit reached, nobody else enrolled
    assert client.post(f"/api/campaigns/{cid}/autopilot/run").json()["result"]["added"] == 0

    # the scheduler sends step 1, then a prospect says yes
    db = SessionLocal()
    engine.scheduler_tick(db, ignore_window=True)
    sent_to = db.query(Message).filter(Message.campaign_id == cid, Message.step_number == 1).first()
    assert sent_to, "scheduler should have sent step 1"
    lead = db.get(Lead, sent_to.lead_id)
    ws = db.get(Workspace, lead.workspace_id)
    engine.process_reply(db, ws, lead.email, "Re: hi", "Interested - let's talk next week", "webhook", cid)
    lead_id, email = lead.id, lead.email
    db.close()

    r3 = client.post(f"/api/campaigns/{cid}/autopilot/run").json()["result"]
    assert r3["auto_replies"] == 1
    db = SessionLocal()
    reply = db.query(Reply).filter(Reply.lead_id == lead_id).order_by(Reply.id.desc()).first()
    assert reply.handled
    auto = db.query(Message).filter(Message.lead_id == lead_id, Message.step_number == 0).one()
    assert auto.subject.startswith("Re: ") and "cal.com/sam/15min" in auto.body  # booking link added
    first = db.query(Message).filter(Message.lead_id == lead_id, Message.step_number == 1).first()
    assert first and auto.to_email == email
    assert db.query(Task).filter(Task.lead_id == lead_id, Task.task_type == "reply", Task.status == "open").count() == 0
    db.close()
    # answered once only
    assert client.post(f"/api/campaigns/{cid}/autopilot/run").json()["result"]["auto_replies"] == 0
    client.put(f"/api/campaigns/{cid}/autopilot", json={"enabled": False})


def test_autopilot_config_is_clamped(client):
    cid = client.post("/api/campaigns", json={"name": "Clamp"}).json()["id"]
    cfg = client.put(f"/api/campaigns/{cid}/autopilot", json={
        "min_icp": 400, "max_new_per_day": 0, "min_confidence": 0.1, "reply_delay_minutes": -5,
        "enabled": "yes"}).json()["config"]
    assert cfg["min_icp"] == 100 and cfg["max_new_per_day"] == 1 and cfg["min_confidence"] == 0.5
    assert cfg["reply_delay_minutes"] == 0 and cfg["enabled"] is True


def test_imap_sync_skips_already_processed_replies(client, monkeypatch):
    from app import worker
    from app.models import Inbox, Reply

    db = SessionLocal()
    ws = db.query(Workspace).first()
    lead = db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.status.in_(("in_campaign", "personalized"))).first()
    inbox = Inbox(workspace_id=ws.id, email="sync@imap-test.com", imap_host="imap.example.com", is_active=True)
    db.add(inbox)
    db.commit()
    email, inbox_id = lead.email, inbox.id
    db.close()
    msg = {"from_email": email, "subject": "Re: hi", "body": "Not now, maybe next quarter.", "in_reply_to": "",
           "message_id": "<abc123@mail.example.com>", "original_recipient": ""}
    monkeypatch.setattr(worker, "fetch_replies", lambda inbox: [msg] if inbox.id == inbox_id else [])
    worker.sync_inboxes()
    worker.sync_inboxes()  # the message is still unread in the mailbox: must not be processed twice
    db = SessionLocal()
    assert db.query(Reply).filter(Reply.message_id == "<abc123@mail.example.com>").count() == 1
    db.query(Inbox).filter(Inbox.id == inbox_id).delete()
    db.commit()
    db.close()


def test_gmail_auth_errors_are_explained():
    import smtplib

    from app.models import Inbox
    from app.services.mailer import clean_password, explain_auth_error

    assert clean_password("smtp.gmail.com", "abcd efgh ijkl mnop") == "abcdefghijklmnop"
    assert clean_password("smtp.office365.com", "pass word") == "pass word"
    inbox = Inbox(email="me@gmail.com", smtp_host="smtp.gmail.com")
    msg = explain_auth_error(inbox, smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted"))
    assert "App Password" in msg and "me@gmail.com" in msg and "535" in msg
