import streamlit as st
import numpy as np
import pandas as pd
import requests
import altair as alt
from sklearn.ensemble import RandomForestRegressor


# ---------- Demo AQI model: trained when the app starts (no .pkl file needed) ----------
@st.cache_resource
def load_model():
    """Trains a small Random Forest on synthetic data. The data are generated from
    a simple linear formula (AQI = 1.2*PM2.5 + 0.8*NO2 + noise), so this is an
    illustrative demo and not a model of real AQI observations."""
    rng = np.random.default_rng(42)
    n = 2000
    pm25 = rng.uniform(10, 350, n)
    no2 = rng.uniform(5, 150, n)
    aqi = np.clip(pm25 * 1.2 + no2 * 0.8 + rng.normal(0, 10, n), 0, 500)
    X = np.column_stack([pm25, no2])
    m = RandomForestRegressor(n_estimators=100, random_state=42)
    m.fit(X, aqi)
    return m


st.set_page_config(page_title="Kaif Qureshi Research", layout="wide")
st.title("Research Portfolio: Sustainable Policy & Carbon Finance")
st.subheader("Author: Kaif Qureshi")

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "Interactive Data Explorer",
    "Air Quality Research",
    "Carbon Credits Research",
    "AQI Forecast",
    "Solar & Carbon Analysis"
])

# ---------- Helper: geocode a city name to lat/lon (free, no key) ----------
def geocode_city(city_name):
    try:
        geo = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": city_name, "count": 1},
            timeout=10
        ).json()
        if not geo.get("results"):
            return None
        r = geo["results"][0]
        return {"lat": r["latitude"], "lon": r["longitude"],
                "name": r["name"], "country": r.get("country", "")}
    except Exception:
        return None


# ---------- Helper: live air quality lookup (free, no API key needed) ----------
def get_live_aqi(city_name):
    """Looks up a city's coordinates, then fetches current PM2.5, NO2, and
    US AQI (0-500 scale, close to India's CPCB AQI formula) from
    Open-Meteo's free air quality API."""
    loc = geocode_city(city_name)
    if not loc:
        return None
    try:
        air = requests.get(
            "https://air-quality-api.open-meteo.com/v1/air-quality",
            params={
                "latitude": loc["lat"],
                "longitude": loc["lon"],
                "current": "pm2_5,nitrogen_dioxide,us_aqi"
            },
            timeout=10
        ).json()
        current = air.get("current", {})
        current["matched_name"] = loc["name"]
        current["country"] = loc["country"]
        return current
    except Exception:
        return None


# ---------- Helper: solar PV generation estimate (free, no key -- PVGIS, EU JRC) ----------
def get_solar_estimate(lat, lon, peak_power_kw, system_loss_pct=14):
    """Calls the EU Joint Research Centre's PVGIS PVcalc tool to estimate
    annual solar PV energy generation for a grid-tied system at this location."""
    try:
        resp = requests.get(
            "https://re.jrc.ec.europa.eu/api/v5_2/PVcalc",
            params={
                "lat": lat,
                "lon": lon,
                "peakpower": peak_power_kw,
                "loss": system_loss_pct,
                "outputformat": "json"
            },
            timeout=15
        ).json()
        totals = resp.get("outputs", {}).get("totals", {}).get("fixed", {})
        return totals  # contains E_y (kWh/year), E_d (kWh/day avg), etc.
    except Exception:
        return None


with tab1:
    st.header("Global Air Quality & Carbon Data")
    st.caption(
        "Annual mean PM2.5 and NO2 for cities worldwide (2018-2022), compiled from a primary "
        "research dataset and the WHO Ambient Air Quality Database. The red dashed line marks "
        "the WHO 2021 annual guideline for PM2.5 (5 μg/m³)."
    )

    WHO_PM25 = 5  # WHO 2021 annual PM2.5 guideline, μg/m³

    df = pd.read_csv("data.csv")
    df["Year"] = pd.to_numeric(df["Year"], errors="coerce")
    df = df.dropna(subset=["Year"])

    # ---- Headline numbers ----
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Cities in dataset", f"{df['City'].nunique():,}")
    m2.metric("Countries", f"{df['Country'].nunique():,}")
    m3.metric("Years covered", f"{int(df['Year'].min())} to {int(df['Year'].max())}")
    m4.metric("WHO PM2.5 guideline", f"{WHO_PM25} μg/m³")

    # ---- Most polluted cities, latest reading for each city ----
    snap = (
        df.dropna(subset=["PM2.5"]).sort_values("Year").groupby("City").tail(1)
        .rename(columns={"PM2.5": "PM25"})
    )
    top = snap.nlargest(10, "PM25")
    st.write("### The 10 most polluted cities in the dataset (latest reading)")
    bars = alt.Chart(top).mark_bar().encode(
        x=alt.X("PM25:Q", title="PM2.5 (μg/m³)"),
        y=alt.Y("City:N", sort="-x", title=None),
        tooltip=["City", "Country", "Year", alt.Tooltip("PM25:Q", title="PM2.5", format=".1f")],
    )
    guide = alt.Chart(pd.DataFrame({"x": [WHO_PM25]})).mark_rule(
        color="red", strokeDash=[6, 4]
    ).encode(x="x:Q")
    st.altair_chart(bars + guide, width="stretch")

    st.divider()

    # ---- Explore one city (defaults to Delhi if it is in the data) ----
    st.write("### Explore a city")
    countries = sorted(df["Country"].unique())
    default_country = "India" if "India" in countries else countries[0]
    col1, col2 = st.columns(2)
    with col1:
        country = st.selectbox(
            "Select Country", options=countries, index=countries.index(default_country)
        )
    with col2:
        city_options = sorted(df.loc[df["Country"] == country, "City"].unique())
        default_city = next(
            (c for c in ["Delhi", "New Delhi"] if c in city_options), city_options[0]
        )
        city = st.selectbox(
            "Select City", options=city_options, index=city_options.index(default_city)
        )

    city_df = df[df["City"] == city].sort_values("Year")

    latest_row = city_df.dropna(subset=["PM2.5"]).tail(1)
    if not latest_row.empty:
        v = float(latest_row["PM2.5"].iloc[0])
        y = int(latest_row["Year"].iloc[0])
        st.metric(
            f"{city}: PM2.5 in {y}",
            f"{v:.1f} μg/m³",
            f"{v / WHO_PM25:.1f}x the WHO guideline",
            delta_color="off",
        )

    st.write(f"### PM2.5 Trends for {city}, {country}")
    city_plot = city_df.rename(columns={"PM2.5": "PM25"})[["Year", "PM25"]].dropna()
    if not city_plot.empty:
        line = alt.Chart(city_plot).mark_line(point=True).encode(
            x=alt.X("Year:O", title="Year"),
            y=alt.Y("PM25:Q", title="PM2.5 (μg/m³)"),
            tooltip=["Year", alt.Tooltip("PM25:Q", title="PM2.5", format=".1f")],
        )
        rule = alt.Chart(pd.DataFrame({"y": [WHO_PM25]})).mark_rule(
            color="red", strokeDash=[6, 4]
        ).encode(y="y:Q")
        st.altair_chart(line + rule, width="stretch")
    else:
        st.caption("No PM2.5 measurements available for this city in the dataset.")

    if "NO2" in city_df.columns and city_df["NO2"].notna().any():
        st.write(f"### NO2 Trends for {city}, {country}")
        no2_plot = city_df[["Year", "NO2"]].dropna()
        no2_plot["Year"] = no2_plot["Year"].astype(int).astype(str)
        st.line_chart(no2_plot.set_index("Year")["NO2"])
    else:
        st.caption("No NO2 measurements available for this city in the dataset.")

    st.divider()

    # ---- Five-city story from the air quality report ----
    st.write("### Compare cities")
    all_cities = sorted(df["City"].unique())
    story = [c for c in ["Delhi", "New Delhi", "Beijing", "London", "New York", "Tokyo"] if c in all_cities]
    compare_cities = st.multiselect(
        "Select cities to compare (starts with the cities from the air quality report)",
        options=all_cities,
        default=story,
    )
    if compare_cities:
        compare_df = df[df["City"].isin(compare_cities)]
        pivoted = compare_df.pivot_table(index="Year", columns="City", values="PM2.5")
        pivoted.index = pivoted.index.astype(int).astype(str)
        st.line_chart(pivoted)

    st.divider()
    st.write("### Live AQI Right Now")
    st.caption(
        "Pick any city in the world -- this pulls a real-time reading, not historical data. "
        "AQI shown uses the US EPA 0-500 scale, which India's CPCB AQI formula is closely modeled on."
    )
    live_city = st.text_input("Enter a city name for a live reading", value=city)
    if st.button("Get Live AQI"):
        live = get_live_aqi(live_city)
        if live:
            st.success(f"Showing live data for {live.get('matched_name')}, {live.get('country')}")
            c1, c2, c3 = st.columns(3)
            c1.metric("Live PM2.5 (μg/m³)", live.get("pm2_5"))
            c2.metric("Live NO2 (μg/m³)", live.get("nitrogen_dioxide"))
            c3.metric("Live US AQI", live.get("us_aqi"))
        else:
            st.error("Couldn't find that city -- try a nearby major city name instead.")

    with st.expander("Methodology & data sources"):
        st.markdown(
            "**Historical data (2018-2022):** compiled from a primary research dataset "
            "and the World Health Organization's Ambient Air Quality Database (2024 update, "
            "V6.1), which reports annual mean ground-station concentrations of PM2.5, PM10 and "
            "NO2 for over 7,000 human settlements. WHO updates this database roughly every "
            "2-3 years, so 2022 is the most recent verified annual figure available at time "
            "of writing. WHO data licensed under CC BY-NC-SA 3.0 IGO.\n\n"
            "**Live readings:** provided by Open-Meteo's Air Quality API, which uses the "
            "Copernicus Atmosphere Monitoring Service (CAMS) model rather than a single "
            "ground sensor. Estimates may differ from official national monitors (e.g. "
            "CPCB in India) due to differing methodology, station density, and averaging area; "
            "this is expected and does not indicate an error in either source."
        )


with tab2:
    st.header("Report: Urban Air Quality Transitions")
    with open("kaif_qureshi_report.pdf", "rb") as f:
        st.download_button("Download Air Quality Report", f, "kaif_qureshi_report.pdf")
    st.write("This research explores how governance capacity relates to air quality recovery.")
    with st.expander("Methodology & data sources"):
        st.markdown(
            "Findings are based on a comparative analysis of urban air quality governance "
            "across five global cities, drawing on publicly available regulatory records "
            "and ambient air quality monitoring data. Full methodology, city selection "
            "criteria, and limitations are detailed in the downloadable report above."
        )


with tab3:
    st.header("Report: Carbon Credits & Sustainability")
    with open("carbon_credits_report.pdf", "rb") as f:
        st.download_button("Download Carbon Credits Report", f, "carbon_credits_report.pdf")
    st.write(
        "This study models how carbon credit revenue affects the payback period of a "
        "representative 50 kW rural solar microgrid in Uttar Pradesh."
    )
    with st.expander("Methodology & data sources"):
        st.markdown(
            "The paper estimates simple payback under several carbon price scenarios. "
            "For a representative 50 kW microgrid, carbon revenue at USD 12.50/tCO2e "
            "shortens gross simple payback from 5.6 to 4.9 years (about 11%), and at "
            "USD 25/tCO2e to 4.4 years (about 20%). Carbon revenue helps but does not, "
            "on its own, close the financing gap. These results rest on stated "
            "assumptions, and the gross figures exclude operation and maintenance, "
            "replacement, collection losses and financing costs. See the downloadable "
            "paper for the full model and its limitations, and the calculator below for "
            "an interactive version applied to a system you specify."
        )


with tab4:
    st.header("AQI Predictor (illustrative demo)")
    st.write(
        "Estimate an Air Quality Index value from pollutant concentrations using an "
        "illustrative Random Forest model trained on synthetic data."
    )

    col1, col2 = st.columns(2)
    with col1:
        pm25_input = st.slider("PM2.5 (μg/m³)", 0.0, 300.0, 25.0, step=0.5)
    with col2:
        no2_input = st.slider("NO2 (μg/m³)", 0.0, 200.0, 20.0, step=0.5)

    model = load_model()
    predicted_aqi = model.predict([[pm25_input, no2_input]])[0]

    st.metric("Predicted AQI", f"{predicted_aqi:.0f}")

    if predicted_aqi <= 50:
        st.success("Good")
    elif predicted_aqi <= 100:
        st.warning("Moderate")
    elif predicted_aqi <= 150:
        st.warning("Unhealthy for Sensitive Groups")
    else:
        st.error("Unhealthy")

    st.caption(
        "Model: RandomForestRegressor trained on 2,000 synthetic samples generated from a "
        "simple formula. It is a demonstration, not an official AQI calculation."
    )

    st.divider()
    st.subheader("Or check live pollutant levels for a real city")
    live_city2 = st.text_input("City name", value="Delhi", key="tab4_city")
    if st.button("Fetch live levels", key="tab4_fetch"):
        live2 = get_live_aqi(live_city2)
        if live2:
            st.success(f"Live data for {live2.get('matched_name')}, {live2.get('country')}")
            c1, c2, c3 = st.columns(3)
            c1.metric("PM2.5 (μg/m³)", live2.get("pm2_5"))
            c2.metric("NO2 (μg/m³)", live2.get("nitrogen_dioxide"))
            c3.metric("US AQI", live2.get("us_aqi"))
        else:
            st.error("City not found -- try a nearby major city name.")

    with st.expander("Methodology & data sources"):
        st.markdown(
            "The predictor is a RandomForestRegressor trained on 2,000 synthetic "
            "PM2.5 and NO2 pairs, with AQI generated as 1.2 x PM2.5 + 0.8 x NO2 plus "
            "random noise. It does not use real AQI observations and is not an official "
            "AQI formula, so treat its output as an illustration of the method. It "
            "estimates AQI only from the pollutant values you enter and does not fetch "
            "live data itself. Use the live lookup above for real-time readings."
        )


with tab5:
    st.header("Solar PV Potential & Carbon Credit Payback Calculator")
    st.write(
        "Combines a real solar generation estimate for any location with the payback-period "
        "effect of carbon credit revenue, following the method in the author's rural solar "
        "microgrid research."
    )

    st.subheader("1. Solar generation potential")
    solar_city = st.text_input("City or location", value="Lucknow", key="solar_city")
    peak_power = st.number_input(
        "System size (kWp, peak power)", min_value=1.0, max_value=1000.0, value=5.0, step=0.5
    )

    if st.button("Estimate solar generation"):
        loc = geocode_city(solar_city)
        if not loc:
            st.error("Couldn't find that location -- try a nearby major city name.")
        else:
            totals = get_solar_estimate(loc["lat"], loc["lon"], peak_power)
            if totals and "E_y" in totals:
                st.success(f"Estimate for {loc['name']}, {loc['country']} -- {peak_power} kWp system")
                c1, c2 = st.columns(2)
                c1.metric("Estimated annual generation", f"{totals['E_y']:.0f} kWh/year")
                c2.metric("Estimated daily average", f"{totals.get('E_d', 0):.1f} kWh/day")
                st.session_state["annual_kwh"] = totals["E_y"]
            else:
                st.error("Couldn't retrieve a solar estimate for this location right now.")

    st.divider()
    st.subheader("2. Payback period: with vs. without carbon credit revenue")

    default_kwh = st.session_state.get("annual_kwh", 7000.0)
    annual_generation = st.number_input(
        "Annual generation (kWh/year) -- auto-filled from above if calculated",
        min_value=0.0, value=float(default_kwh), step=100.0
    )
    system_cost = st.number_input("Total system cost (₹)", min_value=1000.0, value=350000.0, step=5000.0)
    tariff = st.number_input("Avoided electricity cost (₹ per kWh)", min_value=0.1, value=7.0, step=0.5)
    carbon_price = st.number_input(
        "Carbon credit price (USD per tCO2e)", min_value=0.0, value=12.5, step=0.5
    )
    emission_factor = st.number_input(
        "Grid emission factor (kgCO2 per kWh)", min_value=0.0, value=0.722, step=0.01, format="%.3f"
    )
    usd_inr = st.number_input("Exchange rate (₹ per USD)", min_value=1.0, value=83.0, step=0.5)

    if st.button("Calculate payback"):
        annual_savings = annual_generation * tariff
        if annual_savings <= 0:
            st.error("Annual savings must be greater than zero to calculate payback.")
        else:
            baseline_payback = system_cost / annual_savings
            avoided_tonnes = annual_generation * emission_factor / 1000
            carbon_revenue = avoided_tonnes * carbon_price * usd_inr
            with_credits = system_cost / (annual_savings + carbon_revenue)
            reduction = (1 - with_credits / baseline_payback) * 100

            c1, c2, c3 = st.columns(3)
            c1.metric("Payback without carbon credits", f"{baseline_payback:.1f} years")
            c2.metric("Payback with carbon revenue", f"{with_credits:.1f} years")
            c3.metric("Annual carbon revenue", f"₹{carbon_revenue:,.0f}")
            st.caption(
                f"Avoided emissions: {avoided_tonnes:.1f} tCO2e per year. "
                f"Carbon revenue shortens simple payback by about {reduction:.0f}% on these inputs. "
                "This is a gross simple payback that excludes operation and maintenance, "
                "replacement, collection losses and financing costs, as in the paper. The "
                "carbon price is an assumption, not an observed market price."
            )

    with st.expander("Methodology & data sources"):
        st.markdown(
            "**Solar estimate:** generation figures come from PVGIS (Photovoltaic Geographical "
            "Information System), maintained by the European Commission's Joint Research "
            "Centre, using satellite-derived irradiance data for the entered coordinates. "
            "Assumes a fixed-mounted, grid-tied system with a default 14% system loss.\n\n"
            "**Payback calculator:** baseline payback is system cost divided by annual "
            "savings. Carbon revenue is annual avoided emissions (generation x grid emission "
            "factor) multiplied by the carbon price and the exchange rate. Payback with "
            "credits is system cost divided by savings plus carbon revenue. This follows the "
            "simple payback method in the author's paper on carbon credit revenue for rural "
            "solar microgrids, and uses the paper's default assumptions (emission factor "
            "0.722 kgCO2/kWh, USD 12.50/tCO2e, INR 83 per USD) as starting values."
        )
