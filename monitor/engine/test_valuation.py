from engine.valuation import value, score, dcf_value

BASE = dict(is_india=True, price=100, eps_ttm=5, pe_5y_median=22, peer_pe=[20, 24, 30],
            ebitda_ttm=1000, net_debt=500, shares=100, ev_ebitda_hist_median=12,
            fcf_ttm=400, profit_cagr_3y=0.12, roe=0.18, operating_margin=0.2)

def test_blend_and_targets():
    v = value(BASE)
    assert set(v["used"]) == {"pe", "ev_ebitda", "dcf"}
    assert abs(v["methods"]["pe"]["value"] - 5 * (24 + 22) / 2) < 1e-9
    assert abs(v["methods"]["ev_ebitda"]["value"] - (1000 * 12 - 500) / 100) < 1e-9
    t = v["targets"]; assert t["bear"] < t["base"] < t["bull"]
    assert v["growth"] == 0.12 and v["growth_source"] == "3y profit CAGR"

def test_skip_negative_eps_and_fcf():
    v = value({**BASE, "eps_ttm": -1, "fcf_ttm": -5})
    assert v["used"] == ["ev_ebitda"]

def test_growth_clamp():
    assert value({**BASE, "consensus_eps_growth": 0.9})["growth"] == 0.35

def test_bank():
    v = value(dict(is_india=True, is_financial=True, price=100, book_value_ps=50, roe=0.16, peer_pb=[2, 3]))
    assert v["used"] == ["pb"] and v["fair_value"] > 0

def test_dcf_positive():
    assert dcf_value(100, 0.1, 0.05, 0.12, 0, 10) > 0

def test_score_range():
    s = score(BASE); assert 0 <= s["score"] <= 100
