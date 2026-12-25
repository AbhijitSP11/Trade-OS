import re

import pytest

from tradeos.config import load_settings
from tradeos.deep import analyze, pdftext, store


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF with one line of Helvetica text per entry (enough for pypdf to read back)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        lines = " ".join(f"({ln}) Tj 0 -14 Td" for ln in safe.split("\n"))
        stream = f"BT /F1 11 Tf 40 780 Td {lines} ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {content} 0 R >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


FILLER = "The company continued to focus on operations across its plants and markets during the year. " * 3


def annual_pages() -> list[str]:
    p = [f"Page {i}\n{FILLER}" for i in range(1, 121)]
    p[0] = "Acme Industries Limited\nAnnual Report 2025-26\n" + FILLER
    p[1] = ("Contents\nChairman's Message 6\nManagement Discussion and Analysis 20\nIndependent Auditor's Report 80\n"
            "Related Party Transactions 95\nSegment Information 100\n")
    p[5] = "Chairman's Message\nDear Shareholders, we expect revenue growth of 15% in FY27 and margins of 18%.\n" + FILLER
    p[6] = "We will commission the new plant by Q3 FY27.\n" + FILLER
    for i in range(19, 27):
        p[i] = (f"Management Discussion and Analysis\nDemand outlook page {i}\n" if i == 19 else f"MD&A continued {i}\n") + FILLER
    p[27] = "Board's Report\nYour directors present the report.\n" + FILLER
    p[79] = "Independent Auditor's Report\nTo the members. Emphasis of Matter: we draw attention to note 42.\n" + FILLER
    p[94] = "Note 38 Related party transactions with promoter entities: purchases Rs 120 crore\n" + FILLER
    p[99] = "Note 40 Segment information: Chemicals and Pharma\n" + FILLER
    p[101] = "Note 41 Contingent liabilities not provided for: Rs 300 crore tax demand\n" + FILLER
    return p


def test_pick_pages_annual_report():
    pk = pdftext.pick_pages(annual_pages(), "annual_report")
    secs = {s["key"]: s["pages"] for s in pk.sections}
    assert secs["letter"][0] == 6 and 7 in secs["letter"]
    assert secs["mdna"] == list(range(20, 28))           # stops at the Board's Report on page 28
    assert 2 not in pk.pages                              # the contents page is not a section start
    assert 95 in secs["rpt"] and 100 in secs["segment"] and 102 in secs["contingent"]
    assert 80 in secs["auditor"]
    assert any(f["text"] == "emphasis of matter" and f["page"] == 80 for f in pk.flags)
    assert len(pk.pages) <= pdftext.MAX_PAGES["annual_report"]


def test_pick_pages_short_docs_kept_whole():
    pk = pdftext.pick_pages(["Moderator: Ladies and gentlemen"] * 10, "transcript")
    assert pk.pages == list(range(1, 11))


def test_guesses():
    assert pdftext.guess_kind(annual_pages()) == "annual_report"
    assert pdftext.guess_kind(["Ladies and gentlemen, good day and welcome to the Q2 FY27 earnings conference call. Moderator:"]) == "transcript"
    assert pdftext.guess_kind(["CRISIL Ratings press release. Rating Rationale. Rating reaffirmed."]) == "rating"
    assert pdftext.guess_period(["Q2 FY27 earnings conference call"]) == "Q2 FY27"
    assert pdftext.guess_period(annual_pages()) == "FY26"
    assert pdftext.guess_period([""], "Acme_Q4FY26_transcript.pdf") == "Q4 FY26"
    assert pdftext.period_key("Q2 FY27") > pdftext.period_key("FY26") > pdftext.period_key("Q3 FY26")


@pytest.fixture()
def st(tmp_path, monkeypatch):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test")
    return st


def add_docs(st):
    ar = store.add(st, "ACME", make_pdf(annual_pages()), "acme-annual-report.pdf")
    tr = store.add(st, "acme", make_pdf(["Q1 FY27 earnings conference call\nModerator: welcome\n" + FILLER,
                                         "CFO: revenue grew 9% and margin was 16%. Plant delayed to Q1 FY28.\n" + FILLER]), "acme_q1fy27_transcript.pdf")
    return ar, tr


def test_store_add_update_remove(st):
    ar, tr = add_docs(st)
    assert ar["kind"] == "annual_report" and ar["period"] == "FY26" and ar["pages"] == 120 and not ar["scanned"]
    assert tr["kind"] == "transcript" and tr["period"] == "Q1 FY27"
    assert [d["id"] for d in store.docs(st, "ACME")] == [tr["id"], ar["id"]]     # newest period first
    again = store.add(st, "ACME", make_pdf(annual_pages()), "renamed.pdf")
    assert again["id"] == ar["id"] and len(store.docs(st, "ACME")) == 2
    up = store.update(st, "ACME", tr["id"], kind="other", period="Q1 FY27")
    assert up["kind"] == "other"
    with pytest.raises(store.DeepError):
        store.add(st, "ACME", b"hello", "x.pdf")
    assert store.remove(st, "ACME", tr["id"]) and len(store.docs(st, "ACME")) == 1


class FakeGemini:
    """Answers section prompts and the synthesis prompt; can refuse a model to test the fallback."""

    def __init__(self, refuse: str | None = None):
        self.prompts, self.models, self.refuse = [], [], refuse

    def __call__(self, parts, key, model, http=None, on_retry=None):
        from tradeos.youtube.sources import SourceError
        self.models.append(model)
        if self.refuse and model == self.refuse:
            raise SourceError("Gemini API 429: Quota exceeded for metric generate_content_free_tier_requests, limit: 0")
        text = parts[0]["text"]
        self.prompts.append(text)
        if "Write the front page" in text:
            return dict(FRONT), {"promptTokenCount": 500, "candidatesTokenCount": 300}
        title = re.search(r'Write the "(.+?)" section', text).group(1)
        return dict(SECTION_ANSWERS.get(title, BASE_SECTION)), {"promptTokenCount": 1000, "candidatesTokenCount": 800}


BASE_SECTION = {"analysis": "Revenue grew **9%** [D2 p.2] while margins held. " * 40,
                "key_points": [{"point": "Margins steady", "cite": "D2 p.2"}],
                "quotes": [{"quote": "we expect revenue growth of 15% in FY27 and margins of 18%", "cite": "D1 p.6"},
                           {"quote": "revenue grew 9% and margin was 16%", "cite": "D2 p.1"},
                           {"quote": "this sentence is not in any document at all anywhere", "cite": "D1 p.6"}]}
SECTION_ANSWERS = {
    "Guidance and management track record": {**BASE_SECTION,
        "guidance": [{"metric": "Revenue growth", "target": "15%", "period": "FY27", "said_in": "D1", "cite": "D1 p.6"}],
        "promises": [{"promise": "Plant by Q3 FY27", "made_in": "D1", "due": "Q3 FY27", "status": "missed",
                      "evidence": "Delayed to Q1 FY28", "cite": "D2 p.2"},
                     {"promise": "15% growth", "made_in": "D1", "due": "FY27", "status": "too early", "evidence": "", "cite": "D2 p.2"}]},
    "Governance, related parties and audit": {**BASE_SECTION,
        "red_flags": [{"area": "related party", "severity": "medium", "detail": "Rs 120 crore purchases from promoter firms", "cite": "D1 p.95"},
                      {"area": "auditor", "severity": "bad", "detail": "Emphasis of matter", "cite": "D1 p.300"}]},
    "Industry, outlook, catalysts and risks": {**BASE_SECTION, "outlook": {"demand": "steady"},
        "tone": {"label": "cautious", "evidence": "hedged answers", "cite": "D2 p.2"},
        "risks": [{"risk": "Tax demand", "trigger": "order", "cite": "D1 p.102"}]},
}
FRONT = {"verdict": "Hold", "confidence": "medium", "one_line": "Growth slower than promised; wait for the plant.",
         "executive_summary": "Revenue grew 9% against 15% guided. " * 20,
         "thesis": {"bull": {"case": "Plant ramps", "must_happen": "Q1 FY28 start", "signposts": "capex updates"}},
         "for": [{"point": "Margins steady", "cite": "D2 p.2"}], "against": [{"point": "Plant delayed", "cite": "D2 p.2; D1 p.7"}],
         "horizon": {"3m": "Range bound"}, "watch_next": ["Plant date"], "missing": []}


class Models:
    """Stands in for the models list call."""
    def get(self, url, headers=None, params=None, timeout=None):
        class R:
            status_code = 200
            def json(self):
                return {"models": [{"name": "models/gemini-9.1-pro", "supportedGenerationMethods": ["generateContent"]},
                                   {"name": "models/gemini-9.2-pro-preview-tts", "supportedGenerationMethods": ["generateContent"]},
                                   {"name": "models/gemini-9.0-pro", "supportedGenerationMethods": ["generateContent"]},
                                   {"name": "models/gemini-9.1-flash", "supportedGenerationMethods": ["generateContent"]}]}
        return R()


def test_run_writes_sections_checks_quotes_and_cites(st, monkeypatch):
    add_docs(st)
    fake = FakeGemini()
    monkeypatch.setattr(analyze.sources, "gemini_json", fake)
    r = analyze.run(st, "ACME", http=Models(), sleep=lambda s: None)
    assert r["version"] == 2 and r["verdict"] == "hold" and r["confidence"] == "medium"
    assert fake.models[0] == "gemini-9.1-pro" and r["models_used"] == ["gemini-9.1-pro"]
    assert len(r["sections"]) == len(analyze.SECTIONS) and r["calls"] == len(analyze.SECTIONS) + 1
    assert [d["kind"] for d in r["docs"]] == ["annual_report", "transcript"]       # oldest first: D1 annual, D2 call
    gov = next(p for p in fake.prompts if 'Write the "Governance' in p)
    assert "[p.95]" in gov and "[p.20]" not in gov                                 # governance gets RPT pages, not the MD&A
    biz = next(p for p in fake.prompts if 'Write the "Business' in p)
    assert "[p.20]" in biz and "[p.95]" not in biz
    q = next(s for s in r["sections"] if s["key"] == "business")["quotes"]
    assert [x["status"] for x in q] == ["page", "nearby", "not_found"]           # p.1 quote is really on p.2
    assert r["quotes_checked"]["verified"] >= 2 and r["quotes_checked"]["not_found"] >= 1
    assert r["red_flags"][0]["area"] == "related_party" and r["red_flags"][1]["severity"] == "medium"
    assert r["unchecked_cites"] >= 1                                               # p.300 was never sent
    assert r["promises"][1]["status"] == "too_early"
    assert r["promise_score"]["judged"] == 1 and r["promise_score"]["kept_pct"] == 0
    assert r["tone"]["label"] == "cautious" and r["thesis"]["bull"]["case"] == "Plant ramps"
    assert store.latest(st, "ACME")["id"] == r["id"]
    # A second run passes the recorded guidance on as EARLIER, so promises survive deleted PDFs.
    analyze.run(st, "ACME", http=Models(), sleep=lambda s: None)
    g = [p for p in fake.prompts if 'Write the "Guidance' in p][-1]
    assert "Revenue growth" in g.split("=== EARLIER ===")[1].split("===")[0]
    assert analyze.brief(st, "ACME")["verdict"] == "hold"


def test_pro_not_on_plan_falls_back_to_flash(st, monkeypatch):
    add_docs(st)
    fake = FakeGemini(refuse="gemini-9.1-pro")
    monkeypatch.setattr(analyze.sources, "gemini_json", fake)
    r = analyze.run(st, "ACME", http=Models(), sleep=lambda s: None)
    assert fake.models[:3] == ["gemini-9.1-pro", "gemini-9.0-pro", "gemini-9.0-pro"]
    assert r["models_used"] == ["gemini-9.0-pro"] and r["model_notes"]


def test_candidates_order_and_override(st):
    cfg = analyze.settings(st)
    assert analyze.candidates(cfg, "k", http=Models()) == ["gemini-9.1-pro", "gemini-9.0-pro", cfg["fallback_model"]]
    assert analyze.candidates({**cfg, "gemini_model": "my-model"}, "k", http=Models()) == ["my-model"]
    assert analyze.candidates({**cfg, "prefer_pro": False}, "k", http=Models()) == [cfg["fallback_model"]]


def test_research_pack(st):
    from tradeos.deep import pack
    add_docs(st)
    name, text = pack.build(st, "ACME")
    assert name.startswith("ACME-research-pack-") and name.endswith(".md")
    assert "## Request" in text and "### D1" in text and "[p.20]" in text and "Guidance and management track record" in text
    assert "pages 6-10" in text or "pages 6-" in text


def test_numbers_tables(st):
    import pandas as pd
    from tradeos.data.store import Store
    from tradeos.deep import numbers
    rows = []
    for y, rev, op, pat in ((2023, 1000, 180, 100), (2024, 1100, 200, 120), (2025, 1250, 210, 115), (2026, 1300, 200, 125)):
        for item, v in (("revenue", rev), ("operating_profit", op), ("net_profit", pat)):
            rows.append({"symbol": "ACME", "isin": "X", "endpoint": "income_yearly", "basis": "consolidated", "item": item,
                         "period": pd.Timestamp(f"{y}-03-31"), "value": float(v)})
    rows.append({"symbol": "ACME", "isin": "X", "endpoint": "income_yearly", "basis": "standalone", "item": "revenue",
                 "period": pd.Timestamp("2026-03-31"), "value": 999.0})
    Store(st.data_dir).write_table("upstox_facts", pd.DataFrame(rows))
    t = numbers.tables(st, "ACME")["annual"]
    assert t["columns"] == ["", "FY23", "FY24", "FY25", "FY26"]
    body = {r[0]: r[1:] for r in t["rows"]}
    assert body["Revenue"][-1] == 1300.0                         # consolidated preferred over standalone
    assert body["Revenue growth YoY %"] == [None, 10.0, 13.6, 4.0]
    assert body["Operating margin %"][0] == 18.0
    assert "| Revenue | 1,000.0 |" in numbers.as_text(t)


def test_run_needs_key_and_docs(st, monkeypatch):
    with pytest.raises(store.DeepError, match="no documents"):
        analyze.run(st, "ACME")
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(store.DeepError, match="GEMINI_API_KEY"):
        analyze.run(st, "ACME")


def test_api_flow(st, monkeypatch):
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    monkeypatch.setattr(analyze.sources, "gemini_json", FakeGemini())
    c = TestClient(create_app(st))
    r = c.post("/api/deep/ACME/docs", files={"file": ("ar.pdf", make_pdf(annual_pages()), "application/pdf")}, data={"period": "FY26"})
    assert r.status_code == 200, r.text
    doc = r.json()
    assert c.get(f"/api/deep/ACME/docs/{doc['id']}/file").headers["content-type"] == "application/pdf"
    home = c.get("/api/deep").json()
    assert home["gemini_key"] and home["stocks"][0]["symbol"] == "ACME"
    s = c.get("/api/deep/ACME").json()
    assert s["plan"]["docs"][0]["label"] == "D1" and s["latest"] is None
    monkeypatch.setattr(analyze, "candidates", lambda cfg, key, http=None: ["gemini-test"])
    job = c.post("/api/deep/ACME/run").json()
    assert job["running"] or job["report_id"]
    import time
    for _ in range(50):
        j = c.get("/api/deep/ACME").json()["job"]
        if not j["running"]:
            break
        time.sleep(0.1)
    assert j["error"] is None, j["error"]
    assert c.get(f"/api/deep/ACME/reports/{j['report_id']}").json()["verdict"] == "hold"
    pk = c.get("/api/deep/ACME/pack")
    assert pk.status_code == 200 and "attachment" in pk.headers["content-disposition"] and "## Request" in pk.text
    assert c.post(f"/api/deep/ACME/docs/{doc['id']}", json={"period": "FY25"}).json()["period"] == "FY25"
    assert c.delete(f"/api/deep/ACME/docs/{doc['id']}").status_code == 200
    assert c.get("/api/deep/bad sym!").status_code == 400


def test_holdings_trades_and_notes_never_reach_gemini(st, monkeypatch):
    """Google may read what is sent on the free tier."""
    import json
    import pandas as pd
    from tradeos.data.store import Store
    from tradeos.journal.store import log_signal
    from tradeos.paper import desk
    from tradeos.portfolio.research import save_statement
    from tradeos.portfolio.statement import parse_statement
    from tradeos.rules import watchlist
    from test_borrowed import frame
    from test_portfolio import csv, statement_rows
    root = load_settings().root
    (st.root / "config").mkdir()
    (st.root / "config" / "rules.example.toml").write_bytes((root / "config" / "rules.example.toml").read_bytes())
    s = Store(st.data_dir)
    s.upsert_partitioned("eod", pd.concat([frame("ACME", [100.0] * 400), frame("NIFTYBEES", [100.0] * 400)]), ["symbol", "date"])
    s.write_table("equity_list", pd.DataFrame([{"symbol": "ACME", "company": "Acme Industries Limited", "isin": "INE000A01011", "series": "EQ"}]))
    raw = csv(statement_rows(holdings=[["Acme Industries Limited", "INE000A01011", 918273, 64.21, 58962309, 100, 91827300, 32864991]]))
    save_statement(st, parse_statement(raw, "h.csv"), raw, "h.csv")
    desk.place_buy(st, "ACME", note="SECRETNOTE desk")
    watchlist.add_manual(st, "ACME", note="SECRETNOTE watchlist")
    log_signal(st, {"symbol": "ACME", "call": "Buy", "reasoning": "SECRETNOTE journal", "source": "claude",
                    "forecasts": {"3m": {"direction": "up", "confidence": 0.6}}, "stop": 90, "target": 120})
    add_docs(st)
    sent = []

    def fake(parts, key, model, http=None, on_retry=None):
        sent.append(json.dumps(parts, default=str))
        return FakeGemini()(parts, key, model)

    monkeypatch.setattr(analyze.sources, "gemini_json", fake)
    analyze.run(st, "ACME", http=Models(), sleep=lambda s: None)
    assert len(sent) == len(analyze.SECTIONS) + 1 and "rule_score" in "".join(sent)
    for private in ("SECRETNOTE", "918273", "64.21", "in_portfolio"):
        assert private not in "".join(sent), private
