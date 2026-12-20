import os
import sys
import time
from unittest.mock import MagicMock

import pytest

os.environ.setdefault("WATCHES_TABLE", "routemaster_watches")
os.environ.setdefault("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:routemaster-alerts")
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import route_evaluator as reval


def make_watch(**overrides):
    now = int(time.time())
    w = {
        "watch_id": "w1",
        "status": "ACTIVE",
        "leg1_train": "12311",
        "leg2_train": "22387",
        "junction": "DHN",
        "distance_km": 220,
        "buffer_min": 30,
        "next_option": "12321 at 22:15",
        "last_state": "SAFE",
        "last_delay_min": 0,
        "last_leg2_delay_min": 0,
        "last_fog_status": "CLEAR",
        "last_alert_epoch": 0,
        "last_live_epoch": now,
        "poll_interval_min": 15,
        "next_check_epoch": 0,
        "expires_epoch": now + 3600,
    }
    w.update(overrides)
    return w


@pytest.fixture
def mocks(monkeypatch):
    fake_table = MagicMock()
    fake_sns = MagicMock()
    monkeypatch.setattr(reval, "table", fake_table)
    monkeypatch.setattr(reval, "sns", fake_sns)
    return fake_table, fake_sns


def test_stale_feed_widens_buffer_and_tightens_poll(mocks):
    table, sns = mocks
    table.scan.return_value = {"Items": [make_watch(buffer_min=10)]}
    res = reval.handler(
        {
            "force": True,
            "simulated_leg1_delay_min": 0,
            "simulated_leg2_delay_min": 0,
            "simulated_visibility_m": 1000,
            "simulated_stale_min": 45,
        },
        None,
    )
    row = res["evaluated"][0]
    assert res["statusCode"] == 200
    assert row["confidence"] == "LOW"
    assert row["gps_age_min"] == 45
    assert row["effective_buffer_min"] == 31
    assert row["next_interval_min"] == 5
    assert row["alert_sent"] is False
    sns.publish.assert_not_called()


def test_zero_delay_counts_as_live_update(mocks, monkeypatch):
    table, sns = mocks
    now = int(time.time())
    table.scan.return_value = {"Items": [make_watch(last_live_epoch=now - 3600)]}
    monkeypatch.setattr(reval, "fetch_delay_min", lambda train_no, station_code: 0)
    res = reval.handler(
        {
            "force": True,
            "simulated_leg2_delay_min": 0,
            "simulated_visibility_m": 1000,
        },
        None,
    )
    row = res["evaluated"][0]
    assert row["confidence"] == "HIGH"
    assert row["gps_age_min"] == 0
    assert row["effective_buffer_min"] == 30
    assert row["next_interval_min"] == 25
    sns.publish.assert_not_called()


@pytest.mark.parametrize(
    "vis,expected_fog,expected_slack",
    [(150, "DENSE_FOG", 35), (350, "MODERATE_FOG", 42), (800, "CLEAR", 50)],
)
def test_fog_tiers(mocks, vis, expected_fog, expected_slack):
    table, _ = mocks
    table.scan.return_value = {"Items": [make_watch(buffer_min=50)]}
    res = reval.handler(
        {
            "force": True,
            "simulated_leg1_delay_min": 0,
            "simulated_leg2_delay_min": 0,
            "simulated_visibility_m": vis,
            "simulated_stale_min": 0,
        },
        None,
    )
    row = res["evaluated"][0]
    assert row["weather"] == expected_fog
    assert row["effective_slack_min"] == expected_slack


def test_dedup_skipped_on_unchanged_state(mocks):
    table, sns = mocks
    now = int(time.time())
    table.scan.return_value = {
        "Items": [
            make_watch(
                last_state="SAFE",
                last_delay_min=0,
                last_leg2_delay_min=0,
                last_fog_status="CLEAR",
                last_alert_epoch=now,
            )
        ]
    }
    res = reval.handler(
        {
            "force": True,
            "simulated_leg1_delay_min": 0,
            "simulated_leg2_delay_min": 0,
            "simulated_visibility_m": 1000,
            "simulated_stale_min": 0,
        },
        None,
    )
    row = res["evaluated"][0]
    assert row["alert_sent"] is False
    assert row["reason"] == "DEDUP_SKIPPED"
    assert row["next_interval_min"] == 25
    sns.publish.assert_not_called()


def test_12h_expiry_stops_polling(mocks):
    table, sns = mocks
    now = int(time.time())
    table.scan.return_value = {"Items": [make_watch(expires_epoch=now - 60)]}
    res = reval.handler({"force": True}, None)
    assert res["evaluated"][0]["action"] == "EXPIRED"
    sns.publish.assert_not_called()
    assert table.update_item.call_args.kwargs["ExpressionAttributeValues"][":st"] == "EXPIRED"


def test_missed_auto_completes_watch(mocks):
    table, sns = mocks
    table.scan.return_value = {"Items": [make_watch(buffer_min=16, last_state="AT_RISK")]}
    res = reval.handler(
        {
            "force": True,
            "simulated_leg1_delay_min": 30,
            "simulated_leg2_delay_min": 0,
            "simulated_visibility_m": 150,
            "simulated_stale_min": 0,
        },
        None,
    )
    row = res["evaluated"][0]
    assert row["state"] == "MISSED"
    assert row["status"] == "COMPLETED"
    assert row["effective_slack_min"] == -29
    assert row["alert_sent"] is True
    assert row["reason"] == "STATE_ESCALATION"
    sns.publish.assert_called_once()


def test_ses_html_email_sent_when_configured(mocks, monkeypatch):
    table, sns = mocks
    fake_ses = MagicMock()
    monkeypatch.setattr(reval, "ses", fake_ses)
    monkeypatch.setattr(reval, "SES_FROM", "alerts@example.com")
    monkeypatch.setattr(reval, "SES_TO", "user@example.com")
    monkeypatch.setattr(reval, "APP_URL", "https://routemaster.example.com")
    table.scan.return_value = {
        "Items": [make_watch(buffer_min=16, last_state="AT_RISK", next_option="12321 <PF 2>")]
    }
    res = reval.handler(
        {
            "force": True,
            "simulated_leg1_delay_min": 30,
            "simulated_leg2_delay_min": 0,
            "simulated_visibility_m": 150,
            "simulated_stale_min": 0,
        },
        None,
    )
    assert res["evaluated"][0]["alert_sent"] is True
    sns.publish.assert_not_called()
    fake_ses.send_email.assert_called_once()
    html_body = fake_ses.send_email.call_args.kwargs["Message"]["Body"]["Html"]["Data"]
    assert "MISSED" in html_body
    assert "12321 &lt;PF 2&gt;" in html_body
    assert "https://routemaster.example.com" in html_body
