"""
PJM Peak Analysis Dashboard

Interactive dashboard built with Dash and Plotly for visualizing:
- Historical peak load and price hours
- Overlap analysis
- 7-day forecast
- Zone comparisons
"""

import os
from datetime import datetime, timedelta
from pathlib import Path

import dash
from dash import dcc, html, dash_table, callback, Input, Output, State
import dash_bootstrap_components as dbc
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
    DASHBOARD_HOST,
    DASHBOARD_PORT,
    DASHBOARD_DEBUG,
)

# Initialize Dash app
app = dash.Dash(
    __name__,
    external_stylesheets=[dbc.themes.BOOTSTRAP],
    title="PJM Peak Analysis Dashboard",
    suppress_callback_exceptions=True,
)

server = app.server  # For deployment

# =============================================================================
# Data Loading Functions
# =============================================================================

def load_peaks_data():
    """Load most recent peaks data"""
    data_path = Path(DATA_DIR)
    peak_files = list(data_path.glob("peaks_*.csv"))
    
    if not peak_files:
        return pd.DataFrame()
    
    latest_file = max(peak_files, key=lambda x: x.stat().st_mtime)
    return pd.read_csv(latest_file)


def load_overlap_data():
    """Load most recent overlap data"""
    data_path = Path(DATA_DIR)
    overlap_files = list(data_path.glob("overlap_*.csv"))
    
    if not overlap_files:
        return pd.DataFrame()
    
    latest_file = max(overlap_files, key=lambda x: x.stat().st_mtime)
    return pd.read_csv(latest_file)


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
# Layout Components
# =============================================================================

def create_metric_card(title, value, subtitle=None, color="primary"):
    """Create a metric card component"""
    return dbc.Card(
        dbc.CardBody([
            html.H6(title, className="card-subtitle mb-2 text-muted"),
            html.H3(value, className=f"card-title text-{color}"),
            html.P(subtitle, className="card-text small") if subtitle else None,
        ]),
        className="mb-3",
    )


def create_header():
    """Create dashboard header"""
    return dbc.Navbar(
        dbc.Container([
            dbc.NavbarBrand("PJM Peak Analysis Dashboard", className="ms-2"),
            dbc.Nav([
                dbc.NavItem(dbc.NavLink("Overview", href="/", active="exact")),
                dbc.NavItem(dbc.NavLink("Historical", href="/historical")),
                dbc.NavItem(dbc.NavLink("Forecast", href="/forecast")),
                dbc.NavItem(dbc.NavLink("Zone Analysis", href="/zones")),
            ], className="me-auto", navbar=True),
            html.Span(
                f"Last Updated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                className="text-muted small"
            ),
        ]),
        color="dark",
        dark=True,
        className="mb-4",
    )


def create_overview_layout():
    """Create overview page layout"""
    
    # Load data
    peaks_df = load_peaks_data()
    overlap_df = load_overlap_data()
    forecast_df = load_forecast_data()
    
    # Calculate metrics
    avg_overlap = overlap_df["exact_overlap_rate"].mean() * 100 if not overlap_df.empty else 0
    
    high_alerts = 0
    if not forecast_df.empty:
        high_alerts = len(forecast_df[
            forecast_df["is_predicted_price_peak"] & forecast_df["is_predicted_load_peak"]
        ])
    
    return dbc.Container([
        dbc.Row([
            dbc.Col([
                create_metric_card(
                    "Zones Analyzed",
                    str(len(ALL_ZONES)),
                    "Including RTO aggregate"
                )
            ], width=3),
            dbc.Col([
                create_metric_card(
                    "Avg Overlap Rate",
                    f"{avg_overlap:.0f}%",
                    "Load-price peak coincidence",
                    color="success" if avg_overlap > 50 else "warning"
                )
            ], width=3),
            dbc.Col([
                create_metric_card(
                    "High-Alert Hours",
                    str(high_alerts),
                    "Next 7 days",
                    color="danger" if high_alerts > 10 else "info"
                )
            ], width=3),
            dbc.Col([
                create_metric_card(
                    "Forecast Period",
                    "7 Days",
                    f"Through {(datetime.now() + timedelta(days=7)).strftime('%b %d')}"
                )
            ], width=3),
        ], className="mb-4"),
        
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("7-Day Forecast Timeline"),
                    dbc.CardBody([
                        dcc.Graph(id="forecast-timeline", figure=create_forecast_timeline(forecast_df))
                    ])
                ])
            ], width=8),
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("⚠️ High-Alert Hours"),
                    dbc.CardBody([
                        create_alerts_list(forecast_df)
                    ])
                ])
            ], width=4),
        ], className="mb-4"),
        
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("Zone Overlap Comparison"),
                    dbc.CardBody([
                        dcc.Graph(id="zone-heatmap", figure=create_zone_heatmap(overlap_df))
                    ])
                ])
            ], width=6),
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("Peak Hour Distribution"),
                    dbc.CardBody([
                        dcc.Graph(id="hour-distribution", figure=create_hour_distribution(peaks_df))
                    ])
                ])
            ], width=6),
        ]),
    ])


# =============================================================================
# Chart Functions
# =============================================================================

def create_forecast_timeline(forecast_df):
    """Create 7-day forecast timeline chart"""
    if forecast_df.empty:
        return go.Figure().update_layout(
            title="No forecast data available",
            height=300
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
            marker=dict(color="red", size=8, symbol="triangle-up"),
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
            marker=dict(color="orange", size=8, symbol="triangle-up"),
        ),
        row=2, col=1
    )
    
    fig.update_layout(
        height=400,
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    
    return fig


def create_zone_heatmap(overlap_df):
    """Create zone comparison heatmap"""
    if overlap_df.empty:
        return go.Figure().update_layout(title="No data available", height=300)
    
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
        height=400,
        xaxis_title="Month",
        yaxis_title="Zone",
    )
    
    return fig


def create_hour_distribution(peaks_df):
    """Create peak hour distribution histogram"""
    if peaks_df.empty:
        return go.Figure().update_layout(title="No data available", height=300)
    
    # Parse datetime and extract hour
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
        xbins=dict(start=0, end=24, size=1),
    ))
    
    fig.add_trace(go.Histogram(
        x=price_peaks["hour"],
        name="Price Peaks",
        opacity=0.7,
        xbins=dict(start=0, end=24, size=1),
    ))
    
    fig.update_layout(
        barmode="overlay",
        xaxis_title="Hour of Day",
        yaxis_title="Count",
        height=300,
        xaxis=dict(tickmode="linear", tick0=0, dtick=2),
    )
    
    return fig


def create_alerts_list(forecast_df):
    """Create list of high-alert hours"""
    if forecast_df.empty:
        return html.P("No forecast data available", className="text-muted")
    
    # Filter to high-alert hours
    alerts = forecast_df[
        forecast_df["is_predicted_price_peak"] & forecast_df["is_predicted_load_peak"]
    ].sort_values("target_datetime")
    
    if alerts.empty:
        return html.P("No high-alert hours in forecast period", className="text-success")
    
    items = []
    for _, row in alerts.head(10).iterrows():
        dt = pd.to_datetime(row["target_datetime"])
        items.append(
            dbc.ListGroupItem([
                html.Div([
                    html.Strong(f"{row['zone']}"),
                    html.Span(f" - {dt.strftime('%a %m/%d %H:%M')}", className="text-muted"),
                ]),
                html.Small(
                    f"${row['predicted_price']:.0f}/MWh | {row['predicted_load']:,.0f} MW",
                    className="text-muted"
                )
            ])
        )
    
    return dbc.ListGroup(items, flush=True)


# =============================================================================
# App Layout
# =============================================================================

app.layout = html.Div([
    dcc.Location(id="url", refresh=False),
    create_header(),
    html.Div(id="page-content"),
])


@app.callback(
    Output("page-content", "children"),
    Input("url", "pathname")
)
def display_page(pathname):
    """Route to appropriate page based on URL"""
    if pathname == "/" or pathname == "/overview":
        return create_overview_layout()
    elif pathname == "/historical":
        return html.Div("Historical Analysis Page - Coming Soon")
    elif pathname == "/forecast":
        return html.Div("Forecast Page - Coming Soon")
    elif pathname == "/zones":
        return html.Div("Zone Analysis Page - Coming Soon")
    else:
        return html.Div("404 - Page Not Found")


# =============================================================================
# Main
# =============================================================================

if __name__ == "__main__":
    print(f"Starting dashboard at http://{DASHBOARD_HOST}:{DASHBOARD_PORT}")
    app.run(
        host=DASHBOARD_HOST,
        port=DASHBOARD_PORT,
        debug=DASHBOARD_DEBUG
    )
