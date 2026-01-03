#!/usr/bin/env python3
"""
PJM Peak Analysis Tool - Main Execution Script

Runs the daily analysis pipeline:
1. Fetches latest data from PJM Data Miner
2. Performs historical peak analysis
3. Generates 7-day forecast
4. Creates markdown report
5. Updates dashboard data

Usage:
    python main.py                    # Run full daily pipeline
    python main.py --fetch-only       # Only fetch new data
    python main.py --report-only      # Generate report from existing data
    python main.py --zone PECO        # Run for specific zone only
"""

import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
import json

import pandas as pd
from loguru import logger

# Add project root to path
PROJECT_ROOT = Path(__file__).parent
sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import (
    ALL_ZONES,
    HISTORICAL_MONTHS,
    REPORTS_DIR,
    CHARTS_DIR,
    DATA_DIR,
    DATABASE_PATH,
    LOG_FILE,
    ZONE_DISPLAY_NAMES,
)
from data.api_client import PJMDataMinerClient, create_client, test_connection
from data.mock_data import MockPJMClient, create_mock_client, test_mock_connection
from analysis.peaks import PeakAnalyzer, analyze_zone_for_period, peaks_to_dataframe
from forecast.price_predictor import (
    PriceForecaster,
    forecasts_to_dataframe,
    identify_high_alert_hours
)

# Configure logging
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
logger.add(LOG_FILE, rotation="10 MB", retention="30 days")


def ensure_directories():
    """Create output directories if they don't exist"""
    for directory in [REPORTS_DIR, CHARTS_DIR, DATA_DIR]:
        os.makedirs(directory, exist_ok=True)
    
    # Ensure database directory exists
    os.makedirs(os.path.dirname(DATABASE_PATH), exist_ok=True)


def fetch_historical_data(
    client: PJMDataMinerClient,
    zones: list,
    months: int = HISTORICAL_MONTHS
) -> tuple:
    """
    Fetch historical load and LMP data for all zones
    
    Returns:
        Tuple of (load_df, lmp_df)
    """
    end_date = datetime.now().strftime("%Y-%m-%d")
    start_date = (datetime.now() - timedelta(days=months * 31)).strftime("%Y-%m-%d")
    
    logger.info(f"Fetching historical data from {start_date} to {end_date}")
    
    # Fetch load data for all zones at once
    logger.info("Fetching hourly load data...")
    load_df = client.fetch_hourly_load_all_zones(start_date, end_date)
    logger.info(f"Retrieved {len(load_df)} load records")
    
    # Fetch LMP data (requires per-zone calls)
    logger.info("Fetching hourly LMP data...")
    lmp_df = client.fetch_hourly_lmp_all_zones(start_date, end_date)
    logger.info(f"Retrieved {len(lmp_df)} LMP records")
    
    return load_df, lmp_df


def fetch_load_forecast(client: PJMDataMinerClient) -> pd.DataFrame:
    """Fetch current 7-day load forecast"""
    logger.info("Fetching 7-day load forecast...")
    forecast_df = client.fetch_load_forecast()
    logger.info(f"Retrieved {len(forecast_df)} forecast records")
    return forecast_df


def run_historical_analysis(
    load_df: pd.DataFrame,
    lmp_df: pd.DataFrame,
    zones: list
) -> dict:
    """
    Run peak analysis for all zones over historical period
    
    Returns:
        Dictionary with analysis results
    """
    logger.info("Running historical peak analysis...")
    
    # Determine analysis period
    end_month = datetime.now().strftime("%Y-%m")
    start_month = (datetime.now() - timedelta(days=HISTORICAL_MONTHS * 31)).strftime("%Y-%m")
    
    results = {}
    
    for zone in zones:
        logger.info(f"Analyzing zone: {zone}")
        
        zone_results = analyze_zone_for_period(
            load_df, lmp_df, zone, start_month, end_month
        )
        results[zone] = zone_results
    
    return results


def run_forecast(
    load_df: pd.DataFrame,
    lmp_df: pd.DataFrame,
    load_forecast_df: pd.DataFrame,
    zones: list
) -> dict:
    """
    Generate 7-day price forecast for all zones
    
    Returns:
        Dictionary with forecast results
    """
    logger.info("Running price forecast...")
    
    # Merge load and LMP data for forecaster
    # First ensure datetime columns are aligned
    merged_df = pd.merge(
        load_df.rename(columns={"area": "zone"}),
        lmp_df[["datetime_beginning_ept", "zone", "total_lmp_rt"]],
        on=["datetime_beginning_ept", "zone"],
        how="inner"
    )
    
    # Initialize forecaster
    forecaster = PriceForecaster()
    forecaster.compute_thresholds(lmp_df, load_df.rename(columns={"area": "zone"}))
    
    # Generate forecasts
    forecast_start = datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    
    results = forecaster.forecast_all_zones(
        forecast_start, zones, load_forecast_df, merged_df
    )
    
    return results


def generate_markdown_report(
    analysis_results: dict,
    forecast_results: dict,
    output_path: str
) -> str:
    """
    Generate markdown report
    
    Returns:
        Path to generated report
    """
    logger.info("Generating markdown report...")
    
    report_date = datetime.now().strftime("%Y-%m-%d %H:%M")
    
    lines = [
        "# PJM Peak Analysis Report",
        f"**Generated:** {report_date}",
        "",
        "## Executive Summary",
        "",
    ]
    
    # Calculate summary statistics
    total_zones = len(analysis_results)
    
    # Average overlap rate across all zones and months
    overlap_rates = []
    for zone, zone_data in analysis_results.items():
        for month, month_data in zone_data.items():
            overlap = month_data.get("overlap_metrics")
            if overlap:
                overlap_rates.append(overlap.exact_overlap_rate)
    
    avg_overlap = sum(overlap_rates) / len(overlap_rates) if overlap_rates else 0
    
    # Count high alert hours
    high_alerts = identify_high_alert_hours(forecast_results)
    
    lines.extend([
        f"- **Zones analyzed:** {total_zones}",
        f"- **Average load-price peak overlap rate:** {avg_overlap:.0%}",
        f"- **High-alert hours in forecast:** {len(high_alerts)}",
        "",
        "---",
        "",
        "## Historical Peak Analysis (Rolling 12 Months)",
        "",
    ])
    
    # RTO-wide summary
    if "RTO" in analysis_results:
        lines.append("### RTO-Wide Summary")
        lines.append("")
        lines.append("| Month | Top Load Hour | Load (MW) | Top Price Hour | Price ($/MWh) | Overlap |")
        lines.append("|-------|---------------|-----------|----------------|---------------|---------|")
        
        for month, data in sorted(analysis_results["RTO"].items()):
            load_peaks = data.get("load_peaks", [])
            price_peaks = data.get("price_peaks", [])
            overlap = data.get("overlap_metrics")
            
            top_load = load_peaks[0] if load_peaks else None
            top_price = price_peaks[0] if price_peaks else None
            
            load_str = f"{top_load.datetime.strftime('%m/%d %H:%M')} | {top_load.value:,.0f}" if top_load else "N/A | N/A"
            price_str = f"{top_price.datetime.strftime('%m/%d %H:%M')} | ${top_price.value:.2f}" if top_price else "N/A | N/A"
            overlap_str = f"{overlap.exact_overlap_count}/5" if overlap else "N/A"
            
            lines.append(f"| {month} | {load_str} | {price_str} | {overlap_str} |")
        
        lines.extend(["", ""])
    
    # Zone summaries
    lines.append("### Zone Summaries")
    lines.append("")
    
    for zone in sorted(analysis_results.keys()):
        if zone == "RTO":
            continue
        
        zone_data = analysis_results[zone]
        display_name = ZONE_DISPLAY_NAMES.get(zone, zone)
        
        lines.append(f"<details>")
        lines.append(f"<summary><strong>{zone}</strong> ({display_name})</summary>")
        lines.append("")
        
        # Most recent month details
        recent_month = max(zone_data.keys())
        recent_data = zone_data[recent_month]
        
        lines.append(f"**Most Recent Month ({recent_month}):**")
        lines.append("")
        
        load_peaks = recent_data.get("load_peaks", [])
        price_peaks = recent_data.get("price_peaks", [])
        
        if load_peaks:
            lines.append("*Peak Load Hours:*")
            for peak in load_peaks:
                lines.append(f"- Rank {peak.rank}: {peak.datetime.strftime('%Y-%m-%d %H:%M')} - {peak.value:,.0f} MW")
            lines.append("")
        
        if price_peaks:
            lines.append("*Peak Price Hours:*")
            for peak in price_peaks:
                lines.append(f"- Rank {peak.rank}: {peak.datetime.strftime('%Y-%m-%d %H:%M')} - ${peak.value:.2f}/MWh")
            lines.append("")
        
        overlap = recent_data.get("overlap_metrics")
        if overlap:
            lines.append(f"*Overlap:* {overlap.exact_overlap_count}/5 exact matches, correlation: {overlap.hourly_correlation:.3f}")
            lines.append("")
        
        lines.append("</details>")
        lines.append("")
    
    # Forecast section
    lines.extend([
        "---",
        "",
        "## 7-Day Forecast",
        "",
    ])
    
    if high_alerts:
        lines.append("### ⚠️ High-Alert Hours")
        lines.append("")
        lines.append("Hours where **both** load and price peaks are predicted:")
        lines.append("")
        lines.append("| Zone | Date/Time | Predicted Price | Predicted Load | Confidence |")
        lines.append("|------|-----------|-----------------|----------------|------------|")
        
        for zone, forecast in high_alerts[:20]:  # Limit to top 20
            lines.append(
                f"| {zone} | {forecast.target_datetime.strftime('%Y-%m-%d %H:%M')} | "
                f"${forecast.predicted_price:.2f}/MWh | {forecast.predicted_load:,.0f} MW | "
                f"{forecast.confidence_score:.0%} |"
            )
        
        lines.extend(["", ""])
    
    lines.extend([
        "### Forecast Summary by Zone",
        "",
    ])
    
    for zone in sorted(forecast_results.keys()):
        forecasts = forecast_results[zone]
        
        price_peaks = sum(1 for f in forecasts if f.is_predicted_price_peak)
        load_peaks = sum(1 for f in forecasts if f.is_predicted_load_peak)
        both_peaks = sum(1 for f in forecasts if f.is_predicted_price_peak and f.is_predicted_load_peak)
        
        lines.append(f"- **{zone}:** {price_peaks} price peaks, {load_peaks} load peaks, {both_peaks} coincident")
    
    lines.extend([
        "",
        "---",
        "",
        "## Demand Response Implications",
        "",
        "### Optimal DR Dispatch Windows",
        "",
        "Based on historical patterns and the 7-day forecast, the following hours present the highest combined value for demand response:",
        "",
    ])
    
    # List top coincident peak hours
    if high_alerts:
        for i, (zone, f) in enumerate(high_alerts[:10], 1):
            lines.append(
                f"{i}. **{f.target_datetime.strftime('%A, %B %d at %H:%M')}** ({zone}) - "
                f"Est. price: ${f.predicted_price:.2f}/MWh"
            )
    else:
        lines.append("*No high-alert hours identified in the forecast period.*")
    
    lines.extend([
        "",
        "---",
        "",
        f"*Report generated by PJM Peak Analysis Tool v1.0*",
        f"*Data source: PJM Data Miner 2*",
    ])
    
    # Write report
    report_content = "\n".join(lines)
    
    with open(output_path, "w") as f:
        f.write(report_content)
    
    logger.info(f"Report written to {output_path}")
    return output_path


def save_data_exports(
    analysis_results: dict,
    forecast_results: dict,
    output_dir: str
):
    """Save analysis data as CSV/JSON for dashboard consumption"""
    
    timestamp = datetime.now().strftime("%Y%m%d")
    
    # Export peak hours
    all_peaks = []
    for zone, zone_data in analysis_results.items():
        for month, month_data in zone_data.items():
            for peak in month_data.get("load_peaks", []):
                all_peaks.append({
                    "zone": zone,
                    "month": month,
                    "peak_type": "load",
                    "rank": peak.rank,
                    "datetime": peak.datetime.isoformat(),
                    "value": peak.value
                })
            for peak in month_data.get("price_peaks", []):
                all_peaks.append({
                    "zone": zone,
                    "month": month,
                    "peak_type": "price",
                    "rank": peak.rank,
                    "datetime": peak.datetime.isoformat(),
                    "value": peak.value
                })
    
    peaks_df = pd.DataFrame(all_peaks)
    peaks_df.to_csv(f"{output_dir}/peaks_{timestamp}.csv", index=False)
    
    # Export overlap metrics
    overlap_data = []
    for zone, zone_data in analysis_results.items():
        for month, month_data in zone_data.items():
            overlap = month_data.get("overlap_metrics")
            if overlap:
                overlap_data.append({
                    "zone": zone,
                    "month": month,
                    "exact_overlap_count": overlap.exact_overlap_count,
                    "exact_overlap_rate": overlap.exact_overlap_rate,
                    "hourly_correlation": overlap.hourly_correlation,
                    "avg_hour_proximity": overlap.avg_hour_proximity
                })
    
    overlap_df = pd.DataFrame(overlap_data)
    overlap_df.to_csv(f"{output_dir}/overlap_{timestamp}.csv", index=False)
    
    # Export forecasts
    all_forecasts = []
    for zone, forecasts in forecast_results.items():
        for f in forecasts:
            all_forecasts.append({
                "zone": zone,
                "target_datetime": f.target_datetime.isoformat(),
                "predicted_price": f.predicted_price,
                "price_lower": f.price_lower,
                "price_upper": f.price_upper,
                "predicted_load": f.predicted_load,
                "is_predicted_price_peak": f.is_predicted_price_peak,
                "is_predicted_load_peak": f.is_predicted_load_peak,
                "confidence_score": f.confidence_score
            })
    
    forecast_df = pd.DataFrame(all_forecasts)
    forecast_df.to_csv(f"{output_dir}/forecast_{timestamp}.csv", index=False)
    
    logger.info(f"Data exports saved to {output_dir}")


def main():
    """Main execution entry point"""
    
    parser = argparse.ArgumentParser(description="PJM Peak Analysis Tool")
    parser.add_argument("--fetch-only", action="store_true", help="Only fetch data")
    parser.add_argument("--report-only", action="store_true", help="Generate report from cached data")
    parser.add_argument("--zone", type=str, help="Run for specific zone only")
    parser.add_argument("--output", type=str, help="Custom output path for report")
    parser.add_argument("--mock", action="store_true", help="Use mock data (for testing without API access)")
    args = parser.parse_args()
    
    logger.info("=" * 60)
    logger.info("PJM Peak Analysis Tool - Starting")
    logger.info("=" * 60)
    
    # Setup
    ensure_directories()
    
    # Determine zones to analyze
    zones = [args.zone] if args.zone else ALL_ZONES
    
    # Initialize API client
    if args.mock:
        logger.info("Using MOCK data mode (no API connection)")
        client = create_mock_client()
    else:
        logger.info("Initializing PJM API client...")
        try:
            client = create_client()
            if not test_connection(client):
                logger.error("Failed to connect to PJM API")
                sys.exit(1)
            logger.info("API connection successful")
        except Exception as e:
            logger.error(f"Failed to initialize API client: {e}")
            sys.exit(1)
    
    # Fetch data
    if not args.report_only:
        logger.info("Fetching data from PJM Data Miner...")
        load_df, lmp_df = fetch_historical_data(client, zones)
        load_forecast_df = fetch_load_forecast(client)
        
        # Cache data
        load_df.to_parquet(f"{DATA_DIR}/load_data.parquet")
        lmp_df.to_parquet(f"{DATA_DIR}/lmp_data.parquet")
        load_forecast_df.to_parquet(f"{DATA_DIR}/load_forecast.parquet")
        logger.info("Data cached successfully")
    else:
        # Load from cache
        logger.info("Loading data from cache...")
        load_df = pd.read_parquet(f"{DATA_DIR}/load_data.parquet")
        lmp_df = pd.read_parquet(f"{DATA_DIR}/lmp_data.parquet")
        load_forecast_df = pd.read_parquet(f"{DATA_DIR}/load_forecast.parquet")
    
    if args.fetch_only:
        logger.info("Fetch complete. Exiting.")
        return
    
    # Run analysis
    logger.info("Running historical analysis...")
    analysis_results = run_historical_analysis(load_df, lmp_df, zones)
    
    # Run forecast
    logger.info("Running forecast...")
    forecast_results = run_forecast(load_df, lmp_df, load_forecast_df, zones)
    
    # Generate report
    report_date = datetime.now().strftime("%Y%m%d")
    report_path = args.output or f"{REPORTS_DIR}/pjm_peak_report_{report_date}.md"
    
    generate_markdown_report(analysis_results, forecast_results, report_path)
    
    # Save data exports for dashboard
    save_data_exports(analysis_results, forecast_results, DATA_DIR)
    
    logger.info("=" * 60)
    logger.info("PJM Peak Analysis Tool - Complete")
    logger.info(f"Report: {report_path}")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
