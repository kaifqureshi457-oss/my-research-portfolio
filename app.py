import os

import altair as alt
import numpy as np
import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="Kaif Qureshi Research", layout="wide")
st.title("Research Portfolio: Sustainable Policy & Carbon Finance")
st.subheader("Author: Kaif Qureshi")

WHO_PM25 = 5  # WHO 2021 annual PM2.5 guideline, µg/m³


# ---------- Helpers ----------
def get_json(url, params, timeout=15):
    try:
        r = requests.get(url, params=params, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


def geocode_city(name):
    data = get_json("https://geocoding-api.open-meteo.com/v1/search",
                    {"name": name.strip(), "count": 1})
    if not data or not data.get("results"):
        return None
    r = data["results"][0]
    return {"lat": r["latitude"], "lon": r["longitude"],
            "name": r["name"], "country": r.get("country", "")}


def pvgis(tool, params, timeout=60):
    """Try PVGIS 5.3 first, then 5.2. Raise an error that says what failed."""
    errors = []
    for version in ("v5_3", "v5_2"):
        try:
            r = requests.get(f"https://re.jrc.ec.europa.eu/api/{version}/{tool}",
                             params=params, timeout=timeout)
            if r.ok:
                return r.json()
            errors.append(f"{version}: HTTP {r.status_code} {r.text[:200]}")
        except Exception as e:
            errors.append(f"{version}: {type(e).__name__}: {e}")
    raise RuntimeError(" | ".join(errors))


def backup_solar(lat, lon, kwp, year):
    """Estimate hourly kWh from Open-Meteo sunlight data when PVGIS is unavailable."""
    r = requests.get(
        "https://archive-api.open-meteo.com/v1/archive",
        params={"latitude": lat, "longitude": lon,
                "start_date": f"{year}-01-01", "end_date": f"{year}-12-31",
                "hourly": "global_tilted_irradiance",
                "tilt": min(abs(lat), 90), "azimuth": 0 if lat >= 0 else 180},
        timeout=60)
    r.raise_for_status()
    sun = r.json()["hourly"]["global_tilted_irradiance"]
    # 0.80 is an assumed performance ratio (heat, wiring, inverter and dirt losses)
    return [(v or 0) / 1000 * kwp * 0.80 for v in sun]


@st.cache_data(show_spinner=False, ttl=3600)
def annual_solar(lat, lon, kwp):
    try:
        data = pvgis("PVcalc", {"lat": lat, "lon": lon, "peakpower": kwp, "loss": 14,
                                "optimalangles": 1, "outputformat": "json"})
        return data["outputs"]["totals"]["fixed"]["E_y"], "PVGIS"
    except Exception:
        return sum(backup_solar(lat, lon, kwp, 2020)), "Open-Meteo backup, 2020 weather"


@st.cache_data(show_spinner=False, ttl=3600)
def hourly_solar(lat, lon, kwp, year):
    try:
        data = pvgis("seriescalc", {
            "lat": lat, "lon": lon, "peakpower": kwp, "loss": 14,
            "pvcalculation": 1, "optimalangles": 1,
            "startyear": year, "endyear": year, "outputformat": "json"})
        return [h["P"] / 1000 for h in data["outputs"]["hourly"]], "PVGIS"
    except Exception:
        return backup_solar(lat, lon, kwp, year), "Open-Meteo backup"


def show_live(city):
    loc = geocode_city(city)
    data = loc and get_json(
        "https://air-quality-api.open-meteo.com/v1/air-quality",
        {"latitude": loc["lat"], "longitude": loc["lon"],
         "current": "pm2_5,nitrogen_dioxide,us_aqi"})
    if not data:
        st.error("Could not get data. Try a nearby major city.")
        return
    cur = data.get("current", {})
    st.success(f"Live data for {loc['name']}, {loc['country']}")
    c1, c2, c3 = st.columns(3)
    c1.metric("PM2.5 (µg/m³)", cur.get("pm2_5"))
    c2.metric("NO2 (µg/m³)", cur.get("nitrogen_dioxide"))
    c3.metric("US AQI", cur.get("us_aqi"))


def coverage(solar, demand, battery):
    stored = covered = 0.0
    for s, d in zip(solar, demand):
        direct = min(s, d)
        stored = min(battery, stored + (s - direct) * 0.9)
        used = min(d - direct, stored)
        stored -= used
        covered += direct + used
    return covered / demand.sum()


def pdf_button(label, path):
    if os.path.exists(path):
        with open(path, "rb") as f:
            st.download_button(label, f.read(), path, "application/pdf")
    else:
        st.info(f"{path} is not in the repository yet.")


@st.cache_data(show_spinner=False)
def load_data():
    df = pd.read_csv("data.csv").rename(columns={"PM2.5": "PM25"})
    for col in ("Year", "PM25", "NO2"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["Year", "City", "Country"])
    df["Year"] = df["Year"].astype(int)
    df["Label"] = df["City"].astype(str) + ", " + df["Country"].astype(str)
    return df


tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "Data Explorer", "Air Quality Research", "Carbon Credits Research",
    "Solar & Carbon Calculator", "Hourly Solar Check"])

# ---------- 1. Data explorer ----------
with tab1:
    st.header("Global Air Quality Data")
    st.caption("Annual mean PM2.5 and NO2, 2018-2022. The red dashed line is the "
               "WHO 2021 annual PM2.5 guideline (5 µg/m³). Values may differ from "
               "those in the air quality paper, which uses some official city sources.")
    df = None
    try:
        df = load_data()
    except Exception as e:
        st.error(f"Could not load data.csv: {e}")

    if df is not None and not df.empty:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Cities", f"{df['Label'].nunique():,}")
        m2.metric("Countries", f"{df['Country'].nunique():,}")
        m3.metric("Years", f"{df['Year'].min()} to {df['Year'].max()}")
        m4.metric("WHO PM2.5 guideline", f"{WHO_PM25} µg/m³")

        top = (df.dropna(subset=["PM25"]).sort_values("Year")
               .groupby("Label").tail(1).nlargest(10, "PM25"))
        st.write("### 10 most polluted cities (latest reading)")
        st.caption("Latest years differ between cities. Hover over a bar to see its year.")
        bars = alt.Chart(top).mark_bar().encode(
            x=alt.X("PM25:Q", title="PM2.5 (µg/m³)"),
            y=alt.Y("Label:N", sort="-x", title=None),
            tooltip=["City", "Country", "Year", "PM25"])
        line = alt.Chart(pd.DataFrame({"x": [WHO_PM25]})).mark_rule(
            color="red", strokeDash=[6, 4]).encode(x="x:Q")
        st.altair_chart(bars + line, width="stretch")

        st.write("### Explore a city")
        countries = sorted(df["Country"].unique())
        c1, c2 = st.columns(2)
        country = c1.selectbox("Country", countries,
                               index=countries.index("India") if "India" in countries else 0)
        cities = sorted(df.loc[df["Country"] == country, "City"].unique())
        start = next((i for i, c in enumerate(cities) if c in ("Delhi", "New Delhi")), 0)
        city = c2.selectbox("City", cities, index=start)
        cdf = df[(df["City"] == city) & (df["Country"] == country)].sort_values("Year")

        latest = cdf.dropna(subset=["PM25"]).tail(1)
        if not latest.empty:
            v = float(latest["PM25"].iloc[0])
            st.metric(f"{city}: PM2.5 in {latest['Year'].iloc[0]}", f"{v:.1f} µg/m³",
                      f"{v / WHO_PM25:.1f}x the WHO guideline", delta_color="off")
        for col, name in (("PM25", "PM2.5"), ("NO2", "NO2")):
            if cdf[col].notna().any():
                st.write(f"### {name} trend for {city}")
                st.altair_chart(alt.Chart(cdf.dropna(subset=[col])).mark_line(point=True).encode(
                    x=alt.X("Year:O"), y=alt.Y(f"{col}:Q", title=f"{name} (µg/m³)"),
                    tooltip=["Year", col]), width="stretch")

        st.write("### Compare cities")
        labels = sorted(df["Label"].unique())
        wanted = ("Delhi", "New Delhi", "Beijing", "London", "New York", "Tokyo")
        home = ("India", "China", "United Kingdom", "UK", "United States",
                "United States of America", "USA", "Japan")
        defaults = df[df["City"].isin(wanted) & df["Country"].isin(home)]["Label"].unique()
        picks = st.multiselect("Cities", labels, default=sorted(defaults))
        sel = df[df["Label"].isin(picks)].dropna(subset=["PM25"])
        if not sel.empty:
            table = sel.pivot_table(index="Year", columns="Label", values="PM25")
            table.index = table.index.astype(str)
            st.line_chart(table)

    st.write("### Live air quality")
    st.caption("US EPA 0-500 AQI scale. Modelled data, not an official monitor reading.")
    live_city = st.text_input("City name", "Delhi", key="live_city")
    if st.button("Get live reading"):
        show_live(live_city)

    with st.expander("Data sources"):
        st.markdown(
            "Historical data: compiled from a primary research dataset and the WHO Ambient "
            "Air Quality Database (2024 update, V6.1), licensed CC BY-NC-SA 3.0 IGO. Live "
            "data: Open-Meteo Air Quality API, based on the Copernicus (CAMS) model.")

# ---------- 2. Air quality paper ----------
with tab2:
    st.header("Urban Air Quality and Governance: Five Global Cities")
    st.write("Annual PM2.5 and NO2 trends in New York, London, Delhi, Beijing and Tokyo, "
             "2018-2022. Posted on SSRN.")
    st.markdown("[SSRN page](https://doi.org/10.2139/ssrn.6339520)")
    pdf_button("Download Air Quality Report", "kaif_qureshi_report.pdf")

# ---------- 3. Carbon credits paper ----------
with tab3:
    st.header("Carbon Credits & Sustainability")
    st.write("This study models how carbon credit revenue affects the payback period of a "
             "representative 50 kW rural solar microgrid in Uttar Pradesh. Posted on SSRN.")
    st.markdown("[SSRN page](https://doi.org/10.2139/ssrn.6703118)")
    pdf_button("Download Carbon Credits Report", "carbon_credits_report.pdf")
    with st.expander("Main results and limits"):
        st.markdown(
            "For a representative 50 kW microgrid, carbon revenue at USD 12.50/tCO2e shortens "
            "gross simple payback from 5.6 to 4.9 years, and at USD 25/tCO2e to 4.4 years. "
            "The gross figures exclude operation and maintenance, replacement, collection "
            "losses and financing costs.")

# ---------- 4. Solar and carbon calculator ----------
with tab4:
    st.header("Solar Potential & Carbon Credit Payback")
    st.subheader("1. Solar generation")
    place = st.text_input("City or location", "Lucknow")
    size = st.number_input("System size (kWp)", 1.0, 1000.0, 5.0, 0.5)
    if st.button("Estimate solar generation"):
        loc = geocode_city(place)
        if not loc:
            st.error("City lookup failed. Check the spelling or try again.")
        else:
            try:
                with st.spinner("Getting solar data..."):
                    kwh, source = annual_solar(loc["lat"], loc["lon"], size)
                st.session_state["estimate"] = (size, float(kwh))
                st.success(f"{loc['name']}, {loc['country']}: {kwh:,.0f} kWh per year "
                           f"({kwh / 365:.1f} kWh per day) for {size} kWp")
                st.caption(f"Solar data source: {source}.")
            except Exception as e:
                st.error(f"Could not get a solar estimate. Details: {e}")

    st.subheader("2. Payback with and without carbon credits")
    est_size, est_kwh = st.session_state.get("estimate", (None, None))
    default_gen = est_kwh if est_size == size else size * 1400.0
    gen = st.number_input("Annual generation (kWh)", 0.0, value=float(default_gen), step=100.0)
    cost_kwp = st.number_input("System cost per kWp (₹)", 1000.0, value=70000.0, step=1000.0)
    cost = cost_kwp * size
    st.caption(f"Total system cost for {size} kWp: ₹{cost:,.0f}")
    tariff = st.number_input("Avoided electricity cost (₹/kWh)", 0.1, value=7.0, step=0.5)
    price = st.number_input("Carbon credit price (USD/tCO2e)", 0.0, value=12.5, step=0.5)
    factor = st.number_input("Grid emission factor (kgCO2/kWh)", 0.0, value=0.722,
                             step=0.01, format="%.3f")
    rate = st.number_input("Exchange rate (₹ per USD, late December 2026)", 1.0,
                           value=93.5, step=0.5)
    mrv = st.number_input("Verification (MRV) cost (₹/year)", 0.0, value=0.0, step=1000.0)
    if st.button("Calculate payback"):
        savings = gen * tariff
        if savings <= 0:
            st.error("Annual generation must be greater than zero.")
        else:
            tonnes = gen * factor / 1000
            revenue = tonnes * price * rate
            net = max(revenue - mrv, 0)
            c1, c2, c3 = st.columns(3)
            c1.metric("Payback without credits", f"{cost / savings:.1f} years")
            c2.metric("Payback with credits", f"{cost / (savings + net):.1f} years")
            c3.metric("Net carbon income per year", f"₹{net:,.0f}")
            st.caption(f"Avoided emissions: {tonnes:.1f} tCO2e per year. A gross estimate: "
                       "maintenance, replacement and financing are not included. Small "
                       "systems would need to be grouped together to earn credits.")

# ---------- 5. Hourly solar check ----------
with tab5:
    st.header("Yearly claim or hour by hour?")
    st.write("How much of your electricity use does solar really cover?")
    h_city = st.text_input("City", "Delhi", key="h_city")
    year = st.slider("Weather year", 2005, 2023, 2020)
    h_kwp = st.number_input("Solar size (kWp)", 1.0, 100000.0, 100.0)
    annual = st.number_input("Electricity use per year (kWh)", 1000.0, value=150000.0)
    shape = st.selectbox("Demand pattern (made up, for illustration)",
                         ["Same all day and night", "Mostly 9 am to 6 pm"])
    battery = st.number_input("Usable battery (kWh)", 0.0, value=100.0)
    if st.button("Compare"):
        loc = geocode_city(h_city)
        solar = None
        if not loc:
            st.error("City lookup failed. Check the spelling or try again.")
        else:
            try:
                with st.spinner("Getting solar data..."):
                    solar, source = hourly_solar(loc["lat"], loc["lon"], h_kwp, year)
            except Exception as e:
                st.error(f"Could not get solar data. Details: {e}")
        if solar:
            hours = (np.arange(len(solar)) + loc["lon"] / 15) % 24
            w = (np.where((hours >= 9) & (hours < 18), 3.0, 1.0)
                 if shape.startswith("Mostly") else np.ones(len(solar)))
            demand = w / w.sum() * annual
            c1, c2, c3 = st.columns(3)
            c1.metric("Yearly claim", f"{min(sum(solar) / annual, 1):.0%}")
            c2.metric("Hourly, no battery", f"{coverage(solar, demand, 0):.0%}")
            c3.metric("Hourly, with battery", f"{coverage(solar, demand, battery):.0%}")
            st.caption("A simple estimate: made-up demand profile, approximate solar time, "
                       f"no battery power limit, no costs. Solar data: {source}.")
