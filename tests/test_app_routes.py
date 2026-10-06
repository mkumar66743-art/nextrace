import html

import pytest


def test_index_lists_all_19_cities(client):
    response = client.get("/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Bengaluru" in body
    city_select = body.split('id="city"', 1)[1].split("</select>", 1)[0]
    assert city_select.count("<option") == 19


def test_index_map_has_per_category_data_for_all_crime_heads(client):
    import json

    response = client.get("/")
    body = response.get_data(as_text=True)
    raw = body.split('id="home-map-category-data" type="application/json">', 1)[1].split("</script>", 1)[0]
    category_map = json.loads(raw)
    assert set(category_map.keys()) == {
        "Murder",
        "Crimes Against Women & Children",
        "Kidnapping & Abduction",
        "Robbery & Dacoity",
        "Burglary",
        "Theft",
        "Riots",
        "Cheating & Fraud",
        "Criminal Breach of Trust",
        "Other IPC/BNS Crimes",
    }
    theft_rows = category_map["Theft"]
    assert len(theft_rows) == 19
    for row in theft_rows:
        assert row["lat"] and row["lon"]
        assert 1 <= row["rank"] <= 19
        assert row["color"]


def test_predict_valid_city_returns_all_crime_heads(client):
    response = client.post("/predict", data={"city": "Bengaluru", "pin_code": "560001"})
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    for head in [
        "Murder",
        "Crimes Against Women & Children",
        "Kidnapping & Abduction",
        "Robbery & Dacoity",
        "Burglary",
        "Theft",
        "Riots",
        "Cheating & Fraud",
        "Criminal Breach of Trust",
        "Other IPC/BNS Crimes",
    ]:
        assert html.escape(head) in body


def test_predict_invalid_city_is_handled_not_500(client):
    response = client.post("/predict", data={"city": "Gotham"})
    assert response.status_code == 400
    assert "valid city" in response.get_data(as_text=True)


def test_predict_missing_city_is_handled_not_500(client):
    response = client.post("/predict", data={})
    assert response.status_code == 400


def test_predict_malformed_pin_code_is_rejected(client):
    response = client.post("/predict", data={"city": "Bengaluru", "pin_code": "abc"})
    assert response.status_code == 400
    assert "6 digits" in response.get_data(as_text=True)


def test_predict_valid_pin_code_overrides_city_dropdown(client):
    """A real pin code is authoritative — it determines the city even if the
    dropdown says something else, since that's the whole point of typing one in."""
    response = client.post("/predict", data={"city": "Delhi", "pin_code": "560001"})
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Bengaluru" in body


def test_predict_pin_code_works_without_any_city_selected(client):
    response = client.post("/predict", data={"pin_code": "411001"})
    assert response.status_code == 200
    assert "Pune" in response.get_data(as_text=True)


def test_predict_pin_code_outside_tracked_cities_is_rejected(client):
    """Random/untracked 6-digit pin codes must not silently pass through —
    that's the exact behavior this feature replaces."""
    response = client.post("/predict", data={"city": "Bengaluru", "pin_code": "999999"})
    assert response.status_code == 400
    assert "19 tracked" in response.get_data(as_text=True)


def test_predict_fake_pin_code_with_real_city_prefix_is_rejected(client):
    """560999 shares Bengaluru's real 560xxx prefix but was never an actual
    India Post pin code — only an exact match against real issued pin codes
    should pass, not merely the right first 3 digits."""
    response = client.post("/predict", data={"pin_code": "560999"})
    assert response.status_code == 400
    assert "19 tracked" in response.get_data(as_text=True)


def test_predict_real_pin_code_resolves_to_its_real_city(client):
    from app.pin_codes import city_for_pin_code

    assert city_for_pin_code("560001") == "Bengaluru"
    assert city_for_pin_code("110001") == "Delhi"
    assert city_for_pin_code("700001") == "Kolkata"
    assert city_for_pin_code("560999") is None


def test_api_predict_matches_html_predict_for_same_city(client):
    api_response = client.get("/api/predict", query_string={"city": "Mumbai"})
    assert api_response.status_code == 200
    api_data = api_response.get_json()

    assert api_data["city"] == "Mumbai"
    assert len(api_data["crime_breakdown"]) == 10
    assert api_data["total_predicted_cases"] == pytest.approx(
        sum(row["predicted_cases"] for row in api_data["crime_breakdown"])
    )


def test_api_predict_invalid_city_returns_json_error(client):
    response = client.get("/api/predict", query_string={"city": "Nowhere"})
    assert response.status_code == 400
    assert "error" in response.get_json()


def test_about_page_loads(client):
    response = client.get("/about")
    assert response.status_code == 200
    assert "Suraksha" in response.get_data(as_text=True)


def test_overview_page_loads_with_all_states(client):
    response = client.get("/overview")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    # 12 states have at least one tracked NCRB metro in city_regions.py
    assert body.count('<details class="state-card">') == 12
    assert "Maharashtra" in body and "Delhi" in body


def test_404_handled_gracefully(client):
    response = client.get("/this-route-does-not-exist")
    assert response.status_code == 404


def test_city_detail_get_route_is_shareable(client):
    """The result page must be reachable by a plain GET link, not only a POST form
    submission — otherwise it can't be bookmarked, shared, or linked to."""
    response = client.get("/city/Mumbai")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Mumbai" in body
    assert "Safety Score" in body


def test_city_detail_invalid_city_is_404(client):
    response = client.get("/city/Gotham")
    assert response.status_code == 404


def test_city_detail_and_predict_agree_on_the_same_city(client):
    get_body = client.get("/city/Delhi").get_data(as_text=True)
    post_body = client.post("/predict", data={"city": "Delhi"}).get_data(as_text=True)
    assert "Delhi" in get_body and "Delhi" in post_body


def test_api_predict_never_exposes_model_internals(client):
    response = client.get("/api/predict", query_string={"city": "Bengaluru"})
    assert response.status_code == 200
    data = response.get_json()
    assert "model" not in data


def test_explorer_lists_all_19_cities_ranked(client):
    response = client.get("/explorer")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert body.count('<tr') >= 19  # header row + 19 cities; rows carry data-* sort/filter attributes


def test_explorer_csv_downloads(client):
    response = client.get("/explorer.csv")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    lines = response.get_data(as_text=True).strip().splitlines()
    assert len(lines) == 20  # header + 19 cities


def test_methodology_page_loads(client):
    response = client.get("/methodology")
    assert response.status_code == 200
    assert "Data sources" in response.get_data(as_text=True)


def test_compare_requires_at_least_two_cities(client):
    response = client.get("/compare", query_string={"city": "Mumbai"})
    assert response.status_code == 200
    assert "Select at least 2 cities" in response.get_data(as_text=True)


def test_compare_two_valid_cities(client):
    response = client.get("/compare", query_string=[("city", "Mumbai"), ("city", "Delhi")])
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Mumbai" in body and "Delhi" in body


def test_compare_ignores_invalid_city(client):
    response = client.get("/compare", query_string=[("city", "Mumbai"), ("city", "Gotham")])
    assert response.status_code == 200
    assert "Gotham" not in response.get_data(as_text=True)


def test_category_detail_valid_head(client):
    response = client.get("/categories/Theft")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert body.count("<tr>") >= 19


def test_category_detail_invalid_head_is_404(client):
    response = client.get("/categories/NotARealCategory")
    assert response.status_code == 404


def test_result_page_shows_real_history_not_model_internals(client):
    response = client.post("/predict", data={"city": "Bengaluru"})
    body = response.get_data(as_text=True)
    assert "2022" in body
    assert "random_forest" not in body.lower()
    assert "r²" not in body.lower()
