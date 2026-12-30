import numpy as np
import requests
import streamlit as st


@st.cache_data(show_spinner=False)
def hourly_solar(lat, lon, kwp, year):
    """Hourly PV output (kWh) from PVGIS for one past weather year."""
    r = requests.get(
        "https://re.jrc.ec.europa.eu/api/v5_2/seriescalc",
        params={"lat": lat, "lon": lon, "peakpower": kwp, "loss": 14,
                "pvcalculation": 1, "optimalangles": 1,
                "startyear": year, "endyear": year, "outputformat": "json"},
        timeout=60,
    )
    r.raise_for_status()
    return [h["P"] / 1000 for h in r.json()["outputs"]["hourly"]]


def coverage(solar, demand, battery_kwh):
    """Share of demand met by solar directly or through the battery."""
    stored = covered = 0.0
    for s, d in zip(solar, demand):
        direct = min(s, d)
        stored = min(battery_kwh, stored + (s - direct) * 0.9)
        used = min(d - direct, stored)
        stored -= used
        covered += direct + used
    return covered / demand.sum()


def render(geocode_city):
    st.header("Yearly claim or hour by hour?")
    st.write("How much of your electricity use does solar really cover?")

    city = st.text_input("City", "Delhi", key="h_city")
    year = st.slider("Weather year", 2005, 2020, 2020)
    kwp = st.number_input("Solar size (kWp)", 1.0, 100000.0, 100.0)
    annual = st.number_input("Electricity use per year (kWh)", 1000.0, value=150000.0)
    shape = st.selectbox("Demand pattern (made up, for illustration)",
                         ["Same all day and night", "Mostly 9 am to 6 pm"])
    battery = st.number_input("Usable battery (kWh)", 0.0, value=100.0)

    if not st.button("Compare", key="h_go"):
        return
    loc = geocode_city(city)
    if not loc:
        st.error("City not found.")
        return
    try:
        solar = hourly_solar(loc["lat"], loc["lon"], kwp, year)
    except Exception:
        st.error("Could not get solar data from PVGIS. Please try again.")
        return

    # PVGIS uses UTC; shift by longitude to approximate local solar time
    offset = loc["lon"] / 15
    hours = (np.arange(len(solar)) + offset) % 24
    if shape.startswith("Mostly"):
        weights = np.where((hours >= 9) & (hours < 18), 3.0, 1.0)
    else:
        weights = np.ones(len(solar))
    demand = weights / weights.sum() * annual

    c1, c2, c3 = st.columns(3)
    c1.metric("Yearly claim", f"{min(sum(solar) / annual, 1):.0%}")
    c2.metric("Hour by hour, no battery", f"{coverage(solar, demand, 0):.0%}")
    c3.metric("Hour by hour, with battery", f"{coverage(solar, demand, battery):.0%}")
    st.caption(
        "A simple estimate. The demand profile is made up, the battery has no "
        "power limit, and costs are not included. Solar data: PVGIS (European Commission)."
    )
