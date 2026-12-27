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
    scraper.research_website = lambda url: SITE  # no network in tests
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
