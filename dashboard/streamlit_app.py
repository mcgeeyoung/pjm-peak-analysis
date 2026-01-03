"""
PJM Peak Analysis Dashboard - Streamlit Version

Interactive dashboard for visualizing:
- Historical peak load and price hours
- Overlap analysis
- 7-day forecast
- Zone comparisons
"""

import os
from datetime import datetime, timedelta
from pathlib import Path

import streamlit as st
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
import numpy as np

# Add project root to path
import sys
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import (
    ALL_ZONES,
    ZONE_DISPLAY_NAMES,
    DATA_DIR,
)

# Page config
st.set_page_config(
    page_title="PJM Peak Analysis Dashboard",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded"
)

# =============================================================================
# Data Loading Functions
# =============================================================================

@st.cache_data(ttl=300)
def load_peaks_data():
    """Load most recent peaks data"""
    data_path = Path(DATA_DIR)
    peak_files = list(data_path.glob("peaks_*.csv"))

    if not peak_files:
        return pd.DataFrame()

    latest_file = max(peak_files, key=lambda x: x.stat().st_mtime)
    return pd.read_csv(latest_file)


@st.cache_data(ttl=300)
def load_overlap_data():
    """Load most recent overlap data"""
    data_path = Path(DATA_DIR)
    overlap_files = list(data_path.glob("overlap_*.csv"))

    if not overlap_files:
        return pd.DataFrame()

    latest_file = max(overlap_files, key=lambda x: x.stat().st_mtime)
    return pd.read_csv(latest_file)


@st.cache_data(ttl=300)
def load_forecast_data():
    """Load most recent forecast data"""
    data_path = Path(DATA_DIR)
    forecast_files = list(data_path.glob("forecast_*.csv"))

    if not forecast_files:
        return pd.DataFrame()

    latest_file = max(forecast_files, key=lambda x: x.stat().st_mtime)
    df = pd.read_csv(latest_file)
    df["target_datetime"] = pd.to_datetime(df["target_datetime"])
    return df


# =============================================================================
# Chart Functions
# =============================================================================

def create_forecast_timeline(forecast_df):
    """Create 7-day forecast timeline chart"""
    if forecast_df.empty:
        return go.Figure().update_layout(
            title="No forecast data available",
            height=400
        )

    # Aggregate by hour (show RTO or average across zones)
    if "RTO" in forecast_df["zone"].values:
        plot_df = forecast_df[forecast_df["zone"] == "RTO"].copy()
    else:
        plot_df = forecast_df.groupby("target_datetime").agg({
            "predicted_price": "mean",
            "predicted_load": "mean",
            "is_predicted_price_peak": "any",
            "is_predicted_load_peak": "any",
        }).reset_index()

    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.1,
        subplot_titles=("Predicted Price ($/MWh)", "Predicted Load (MW)")
    )

    # Price trace
    fig.add_trace(
        go.Scatter(
            x=plot_df["target_datetime"],
            y=plot_df["predicted_price"],
            mode="lines",
            name="Price",
            line=dict(color="green"),
        ),
        row=1, col=1
    )

    # Mark price peaks
    price_peaks = plot_df[plot_df["is_predicted_price_peak"]]
    fig.add_trace(
        go.Scatter(
            x=price_peaks["target_datetime"],
            y=price_peaks["predicted_price"],
            mode="markers",
            name="Price Peak",
            marker=dict(color="red", size=10, symbol="triangle-up"),
        ),
        row=1, col=1
    )

    # Load trace
    fig.add_trace(
        go.Scatter(
            x=plot_df["target_datetime"],
            y=plot_df["predicted_load"],
            mode="lines",
            name="Load",
            line=dict(color="blue"),
        ),
        row=2, col=1
    )

    # Mark load peaks
    load_peaks = plot_df[plot_df["is_predicted_load_peak"]]
    fig.add_trace(
        go.Scatter(
            x=load_peaks["target_datetime"],
            y=load_peaks["predicted_load"],
            mode="markers",
            name="Load Peak",
            marker=dict(color="orange", size=10, symbol="triangle-up"),
        ),
        row=2, col=1
    )

    fig.update_layout(
        height=500,
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )

    return fig


def create_zone_heatmap(overlap_df):
    """Create zone comparison heatmap"""
    if overlap_df.empty:
        return go.Figure().update_layout(title="No data available", height=400)

    # Pivot to create matrix
    pivot = overlap_df.pivot_table(
        index="zone",
        columns="month",
        values="exact_overlap_rate",
        aggfunc="mean"
    )

    fig = go.Figure(data=go.Heatmap(
        z=pivot.values * 100,
        x=pivot.columns,
        y=pivot.index,
        colorscale="RdYlGn",
        colorbar=dict(title="Overlap %"),
    ))

    fig.update_layout(
        height=500,
        xaxis_title="Month",
        yaxis_title="Zone",
    )

    return fig


def create_hour_distribution(peaks_df):
    """Create peak hour distribution histogram"""
    if peaks_df.empty:
        return go.Figure().update_layout(title="No data available", height=400)

    # Parse datetime and extract hour
    peaks_df = peaks_df.copy()
    peaks_df["datetime"] = pd.to_datetime(peaks_df["datetime"])
    peaks_df["hour"] = peaks_df["datetime"].dt.hour

    # Separate by type
    load_peaks = peaks_df[peaks_df["peak_type"] == "load"]
    price_peaks = peaks_df[peaks_df["peak_type"] == "price"]

    fig = go.Figure()

    fig.add_trace(go.Histogram(
        x=load_peaks["hour"],
        name="Load Peaks",
        opacity=0.7,
        marker_color="blue",
        xbins=dict(start=0, end=24, size=1),
    ))

    fig.add_trace(go.Histogram(
        x=price_peaks["hour"],
        name="Price Peaks",
        opacity=0.7,
        marker_color="green",
        xbins=dict(start=0, end=24, size=1),
    ))

    fig.update_layout(
        barmode="overlay",
        xaxis_title="Hour of Day",
        yaxis_title="Count",
        height=400,
        xaxis=dict(tickmode="linear", tick0=0, dtick=2),
    )

    return fig


def create_zone_comparison(peaks_df, selected_zones):
    """Create zone comparison chart"""
    if peaks_df.empty or not selected_zones:
        return go.Figure().update_layout(title="Select zones to compare", height=400)

    # Filter to selected zones
    filtered = peaks_df[peaks_df["zone"].isin(selected_zones)]

    # Get average peak values by zone and type
    summary = filtered.groupby(["zone", "peak_type"])["value"].mean().reset_index()

    fig = px.bar(
        summary,
        x="zone",
        y="value",
        color="peak_type",
        barmode="group",
        labels={"value": "Average Peak Value", "zone": "Zone", "peak_type": "Peak Type"},
    )

    fig.update_layout(height=400)

    return fig


# =============================================================================
# Sidebar
# =============================================================================

st.sidebar.title("⚡ PJM Peak Analysis")
st.sidebar.markdown("---")

page = st.sidebar.radio(
    "Navigation",
    ["Overview", "Historical Analysis", "7-Day Forecast", "Zone Comparison"]
)

st.sidebar.markdown("---")
st.sidebar.caption(f"Last Updated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")

# Refresh button
if st.sidebar.button("🔄 Refresh Data"):
    st.cache_data.clear()
    st.rerun()


# =============================================================================
# Main Content
# =============================================================================

# Load data
peaks_df = load_peaks_data()
overlap_df = load_overlap_data()
forecast_df = load_forecast_data()

if page == "Overview":
    st.title("PJM Peak Analysis Dashboard")
    st.markdown("Monitor load and price peaks across PJM zones")

    # Metrics row
    col1, col2, col3, col4 = st.columns(4)

    avg_overlap = overlap_df["exact_overlap_rate"].mean() * 100 if not overlap_df.empty else 0
    high_alerts = 0
    if not forecast_df.empty:
        high_alerts = len(forecast_df[
            forecast_df["is_predicted_price_peak"] & forecast_df["is_predicted_load_peak"]
        ])

    with col1:
        st.metric("Zones Analyzed", len(ALL_ZONES))
    with col2:
        st.metric("Avg Overlap Rate", f"{avg_overlap:.0f}%")
    with col3:
        st.metric("High-Alert Hours", high_alerts)
    with col4:
        st.metric("Forecast Period", "7 Days")

    st.markdown("---")

    # Charts
    col1, col2 = st.columns([2, 1])

    with col1:
        st.subheader("7-Day Forecast Timeline")
        st.plotly_chart(create_forecast_timeline(forecast_df), use_container_width=True, key="overview_forecast_timeline")

    with col2:
        st.subheader("⚠️ High-Alert Hours")
        if not forecast_df.empty:
            alerts = forecast_df[
                forecast_df["is_predicted_price_peak"] & forecast_df["is_predicted_load_peak"]
            ].sort_values("target_datetime")

            if alerts.empty:
                st.success("No high-alert hours in forecast period")
            else:
                for _, row in alerts.head(10).iterrows():
                    dt = pd.to_datetime(row["target_datetime"])
                    st.markdown(
                        f"**{row['zone']}** - {dt.strftime('%a %m/%d %H:%M')}  \n"
                        f"${row['predicted_price']:.0f}/MWh | {row['predicted_load']:,.0f} MW"
                    )
        else:
            st.warning("No forecast data available")

    st.markdown("---")

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Zone Overlap Heatmap")
        st.plotly_chart(create_zone_heatmap(overlap_df), use_container_width=True, key="overview_zone_heatmap")

    with col2:
        st.subheader("Peak Hour Distribution")
        st.plotly_chart(create_hour_distribution(peaks_df), use_container_width=True, key="overview_hour_distribution")


elif page == "Historical Analysis":
    st.title("Historical Peak Analysis")

    if peaks_df.empty:
        st.warning("No historical data available. Run the analysis pipeline first.")
    else:
        # Zone filter
        selected_zone = st.selectbox("Select Zone", ["All"] + list(peaks_df["zone"].unique()))

        if selected_zone != "All":
            filtered_peaks = peaks_df[peaks_df["zone"] == selected_zone]
        else:
            filtered_peaks = peaks_df

        # Summary stats
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Total Peak Hours", len(filtered_peaks))
        with col2:
            load_peaks_count = len(filtered_peaks[filtered_peaks["peak_type"] == "load"])
            st.metric("Load Peaks", load_peaks_count)
        with col3:
            price_peaks_count = len(filtered_peaks[filtered_peaks["peak_type"] == "price"])
            st.metric("Price Peaks", price_peaks_count)

        st.markdown("---")

        # Peak hour distribution
        st.subheader("Peak Hour Distribution")
        st.plotly_chart(create_hour_distribution(filtered_peaks), use_container_width=True, key="historical_hour_distribution")

        # Data table
        st.subheader("Peak Hours Data")
        filtered_peaks_display = filtered_peaks.copy()
        filtered_peaks_display["datetime"] = pd.to_datetime(filtered_peaks_display["datetime"])
        st.dataframe(
            filtered_peaks_display.sort_values("datetime", ascending=False),
            use_container_width=True,
            hide_index=True
        )


elif page == "7-Day Forecast":
    st.title("7-Day Forecast")

    if forecast_df.empty:
        st.warning("No forecast data available. Run the analysis pipeline first.")
    else:
        # Zone filter
        selected_zone = st.selectbox("Select Zone", ["RTO"] + [z for z in forecast_df["zone"].unique() if z != "RTO"])

        zone_forecast = forecast_df[forecast_df["zone"] == selected_zone]

        # Summary
        col1, col2, col3 = st.columns(3)
        with col1:
            price_peaks = zone_forecast["is_predicted_price_peak"].sum()
            st.metric("Predicted Price Peaks", int(price_peaks))
        with col2:
            load_peaks = zone_forecast["is_predicted_load_peak"].sum()
            st.metric("Predicted Load Peaks", int(load_peaks))
        with col3:
            coincident = (zone_forecast["is_predicted_price_peak"] & zone_forecast["is_predicted_load_peak"]).sum()
            st.metric("Coincident Peaks", int(coincident))

        st.markdown("---")

        # Timeline
        st.subheader(f"Forecast for {selected_zone}")

        fig = make_subplots(
            rows=2, cols=1,
            shared_xaxes=True,
            vertical_spacing=0.1,
            subplot_titles=("Predicted Price ($/MWh)", "Predicted Load (MW)")
        )

        fig.add_trace(
            go.Scatter(
                x=zone_forecast["target_datetime"],
                y=zone_forecast["predicted_price"],
                mode="lines",
                name="Price",
                line=dict(color="green"),
                fill="tozeroy",
                fillcolor="rgba(0,255,0,0.1)"
            ),
            row=1, col=1
        )

        fig.add_trace(
            go.Scatter(
                x=zone_forecast["target_datetime"],
                y=zone_forecast["predicted_load"],
                mode="lines",
                name="Load",
                line=dict(color="blue"),
                fill="tozeroy",
                fillcolor="rgba(0,0,255,0.1)"
            ),
            row=2, col=1
        )

        fig.update_layout(height=500)
        st.plotly_chart(fig, use_container_width=True, key="forecast_zone_timeline")

        # Data table
        st.subheader("Forecast Data")
        st.dataframe(
            zone_forecast.sort_values("target_datetime"),
            use_container_width=True,
            hide_index=True
        )


elif page == "Zone Comparison":
    st.title("Zone Comparison")

    if peaks_df.empty:
        st.warning("No data available. Run the analysis pipeline first.")
    else:
        # Multi-select zones
        available_zones = list(peaks_df["zone"].unique())
        selected_zones = st.multiselect(
            "Select Zones to Compare",
            available_zones,
            default=["PECO", "PSEG", "BGE"] if all(z in available_zones for z in ["PECO", "PSEG", "BGE"]) else available_zones[:3]
        )

        if selected_zones:
            st.subheader("Average Peak Values by Zone")
            st.plotly_chart(create_zone_comparison(peaks_df, selected_zones), use_container_width=True, key="zone_comparison_bar")

            # Overlap comparison
            if not overlap_df.empty:
                st.subheader("Overlap Rate Comparison")
                zone_overlap = overlap_df[overlap_df["zone"].isin(selected_zones)]

                fig = px.box(
                    zone_overlap,
                    x="zone",
                    y="exact_overlap_rate",
                    color="zone",
                    labels={"exact_overlap_rate": "Overlap Rate", "zone": "Zone"}
                )
                fig.update_layout(height=400, showlegend=False)
                fig.update_yaxes(tickformat=".0%")
                st.plotly_chart(fig, use_container_width=True, key="zone_overlap_box")
        else:
            st.info("Select at least one zone to compare")
