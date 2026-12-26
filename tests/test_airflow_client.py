from datetime import datetime, timezone

import pytest

from triage_agent.airflow_client import AirflowClient, TaskRef

T0, T1 = datetime(2026, 12, 1, tzinfo=timezone.utc), datetime(2026, 12, 8, tzinfo=timezone.utc)


class FakeSession:
    """Yalnızca GET'e izin verir (v2 token alma hariç); istekleri kaydeder ve sayfalar."""

    def __init__(self, total=0, page=100, key="task_instances"):
        self.calls, self.headers, self.total, self.page, self.key = [], {}, total, page, key

    def get(self, url, params=None, **kw):
        self.calls.append((url, params))
        off = params.get("offset", 0)
        rows = [{"dag_id": f"dag_{i:04d}", "dag_run_id": "r", "task_id": "t", "end_date": f"2026-12-02T{i:05d}"}
                for i in range(off, min(off + min(self.page, params.get("limit", 100)), self.total))]
        return Resp({self.key: rows, "total_entries": self.total})

    def post(self, url, **kw):
        assert url.endswith("/auth/token")
        return Resp({"access_token": "x"})


class Resp:
    status_code = 200

    def __init__(self, data): self.data = data
    def raise_for_status(self): pass
    def json(self): return self.data


def client(monkeypatch, session, version="v1"):
    monkeypatch.setattr("triage_agent.airflow_client.requests.Session", lambda: session)
    return AirflowClient("http://192.0.2.5:8080", "u", "p", version)


def test_filters_and_scope(monkeypatch):
    s = FakeSession(total=1)
    c = client(monkeypatch, s)
    c.list_failed_task_instances(T0, T1, "daily finance")
    url, p = s.calls[0]
    assert url.endswith("/api/v1/dags/daily%20finance/dagRuns/~/taskInstances")
    assert p["state"] == "failed" and p["end_date_gte"].startswith("2026-12-01") and p["end_date_lte"].startswith("2026-12-08")
    c.list_failed_task_instances(T0)
    assert "/dags/~/dagRuns/~/" in s.calls[1][0] and "end_date_lte" not in s.calls[1][1]


def test_paging_when_server_caps_page_size(monkeypatch):
    c = client(monkeypatch, FakeSession(total=120, page=50))  # 100 istenir, sunucu 50 verir
    assert len(c.list_failed_task_instances(T0)) == 120 and c.truncated is False
    c = client(monkeypatch, FakeSession(total=5000))
    assert len(c.list_failed_task_instances(T0)) == 1000 and c.truncated is True


@pytest.mark.parametrize("version,param", [("v1", "only_active"), ("v2", "exclude_stale")])
def test_list_dags(monkeypatch, version, param):
    s = FakeSession(total=130, key="dags")
    names = client(monkeypatch, s, version).list_dags()
    assert len(names) == 130 and names == sorted(names)
    assert s.calls[0][1][param] == "true" and [p["offset"] for _, p in s.calls] == [0, 100]


def test_mapped_task_key_and_path(monkeypatch):
    s = FakeSession()
    client(monkeypatch, s).get_task_instance(TaskRef("d", "r", "t", 1, map_index=3))
    assert s.calls[0][0].endswith("/taskInstances/t/3")
    assert TaskRef("d", "r", "t", 1, 3).key() != TaskRef("d", "r", "t", 1, 4).key()
    assert TaskRef("d", "r", "t", 1).key() == "d/r/t/1"
