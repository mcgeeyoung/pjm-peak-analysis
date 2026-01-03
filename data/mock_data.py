"""
Mock Data Generator for PJM Peak Analysis Tool

Generates realistic synthetic data for testing when API access is unavailable.
"""

import numpy as np
import pandas as pd
from datetime import datetime, timedelta
from typing import List, Optional
import sys
sys.path.append('..')
from config.settings import PJM_ZONES, ALL_ZONES


def generate_hourly_load(
    start_date: str,
    end_date: str,
    zones: Optional[List[str]] = None
) -> pd.DataFrame:
    """
    Generate synthetic hourly load data for PJM zones.

    Includes realistic patterns:
    - Daily cycle (higher load during business hours)
    - Weekly cycle (lower on weekends)
    - Seasonal variation (higher in summer/winter)
    - Zone-specific base loads
    """
    zones = zones or ALL_ZONES
    np.random.seed(42)

    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    hours = pd.date_range(start, end, freq='h')

    # Zone base loads (approximate MW)
    zone_base_loads = {
        'AEP': 15000, 'APS': 5000, 'ATSI': 8000, 'BGE': 6500,
        'COMED': 12000, 'DAY': 3000, 'DEOK': 4500, 'DOM': 11000,
        'DPL': 3500, 'DUQ': 3000, 'EKPC': 2500, 'JCPL': 5500,
        'METED': 3000, 'PECO': 8500, 'PENELEC': 4000, 'PEPCO': 6000,
        'PPL': 6500, 'PSEG': 9500, 'RECO': 500, 'RTO': 140000
    }

    records = []

    for zone in zones:
        base_load = zone_base_loads.get(zone, 5000)

        for hour in hours:
            # Daily pattern (peaks at 2-6 PM)
            hour_of_day = hour.hour
            daily_factor = 1.0 + 0.3 * np.sin((hour_of_day - 6) * np.pi / 12) if 6 <= hour_of_day <= 22 else 0.85

            # Weekly pattern (lower on weekends)
            day_of_week = hour.dayofweek
            weekly_factor = 0.85 if day_of_week >= 5 else 1.0

            # Seasonal pattern (higher in summer/winter)
            month = hour.month
            if month in [6, 7, 8]:  # Summer
                seasonal_factor = 1.25
            elif month in [12, 1, 2]:  # Winter
                seasonal_factor = 1.15
            else:
                seasonal_factor = 1.0

            # Random noise
            noise = np.random.normal(1.0, 0.05)

            load = base_load * daily_factor * weekly_factor * seasonal_factor * noise

            records.append({
                'datetime_beginning_ept': hour,
                'area': zone,
                'load_mw': max(load, base_load * 0.5),
                'is_verified': True
            })

    df = pd.DataFrame(records)
    return df.sort_values(['area', 'datetime_beginning_ept']).reset_index(drop=True)


def generate_hourly_lmp(
    start_date: str,
    end_date: str,
    zones: Optional[List[str]] = None
) -> pd.DataFrame:
    """
    Generate synthetic hourly LMP data.

    Prices correlate with load but with additional volatility
    and occasional price spikes.
    """
    zones = zones or ALL_ZONES
    np.random.seed(43)

    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    hours = pd.date_range(start, end, freq='h')

    records = []

    for zone in zones:
        # Zone-specific price premiums
        zone_premium = {'PSEG': 5, 'PECO': 3, 'BGE': 2, 'PEPCO': 2}.get(zone, 0)

        for hour in hours:
            # Base price
            base_price = 35.0 + zone_premium

            # Daily pattern (higher during peak hours)
            hour_of_day = hour.hour
            if 14 <= hour_of_day <= 19:  # Afternoon peak
                daily_factor = 1.5
            elif 7 <= hour_of_day <= 22:  # Daytime
                daily_factor = 1.2
            else:  # Night
                daily_factor = 0.7

            # Seasonal pattern
            month = hour.month
            if month in [7, 8]:  # Peak summer
                seasonal_factor = 1.8
            elif month in [1, 2]:  # Winter
                seasonal_factor = 1.4
            else:
                seasonal_factor = 1.0

            # Random volatility and occasional spikes
            noise = np.random.lognormal(0, 0.2)

            # Occasional price spikes (about 1% of hours)
            if np.random.random() < 0.01:
                spike = np.random.uniform(2, 5)
            else:
                spike = 1.0

            price = base_price * daily_factor * seasonal_factor * noise * spike

            # Calculate components
            congestion = np.random.uniform(-5, 15)
            loss = np.random.uniform(-2, 5)

            records.append({
                'datetime_beginning_ept': hour,
                'zone': zone,
                'pnode_name': zone,
                'total_lmp_rt': max(price, 5.0),
                'congestion_price_rt': congestion,
                'marginal_loss_price_rt': loss,
                'system_energy_price_rt': price - congestion - loss
            })

    df = pd.DataFrame(records)
    return df.sort_values(['zone', 'datetime_beginning_ept']).reset_index(drop=True)


def generate_load_forecast(
    zones: Optional[List[str]] = None,
    days_ahead: int = 7
) -> pd.DataFrame:
    """
    Generate synthetic 7-day load forecast.
    """
    zones = zones or ALL_ZONES
    np.random.seed(44)

    zone_base_loads = {
        'AEP': 15000, 'APS': 5000, 'ATSI': 8000, 'BGE': 6500,
        'COMED': 12000, 'DAY': 3000, 'DEOK': 4500, 'DOM': 11000,
        'DPL': 3500, 'DUQ': 3000, 'EKPC': 2500, 'JCPL': 5500,
        'METED': 3000, 'PECO': 8500, 'PENELEC': 4000, 'PEPCO': 6000,
        'PPL': 6500, 'PSEG': 9500, 'RECO': 500, 'RTO': 140000
    }

    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    hours = [now + timedelta(hours=i) for i in range(days_ahead * 24)]

    records = []

    for zone in zones:
        base_load = zone_base_loads.get(zone, 5000)

        for hour in hours:
            # Similar pattern to historical but with forecast uncertainty
            hour_of_day = hour.hour
            daily_factor = 1.0 + 0.3 * np.sin((hour_of_day - 6) * np.pi / 12) if 6 <= hour_of_day <= 22 else 0.85

            day_of_week = hour.weekday()
            weekly_factor = 0.85 if day_of_week >= 5 else 1.0

            # Add uncertainty that grows with forecast horizon
            hours_ahead = (hour - now).total_seconds() / 3600
            uncertainty = 1.0 + np.random.normal(0, 0.02 * (hours_ahead / 24))

            forecast_load = base_load * daily_factor * weekly_factor * uncertainty

            records.append({
                'evaluated_at_ept': now,
                'forecast_datetime_ept': hour,
                'forecast_area': zone,
                'zone': zone,
                'forecasted_load_mw': max(forecast_load, base_load * 0.5)
            })

    return pd.DataFrame(records)


class MockPJMClient:
    """
    Mock PJM API client for testing.

    Provides the same interface as PJMDataMinerClient but returns synthetic data.
    """

    def __init__(self, subscription_key: Optional[str] = None):
        self.subscription_key = subscription_key or "MOCK_KEY"

    def fetch_hourly_load(
        self,
        zone: str,
        start_date: str,
        end_date: str
    ) -> pd.DataFrame:
        df = generate_hourly_load(start_date, end_date, [zone])
        df = df.rename(columns={'area': 'zone'})
        return df

    def fetch_hourly_load_all_zones(
        self,
        start_date: str,
        end_date: str
    ) -> pd.DataFrame:
        return generate_hourly_load(start_date, end_date)

    def fetch_hourly_lmp(
        self,
        pnode_name: str,
        start_date: str,
        end_date: str,
        market: str = "rt"
    ) -> pd.DataFrame:
        return generate_hourly_lmp(start_date, end_date, [pnode_name])

    def fetch_hourly_lmp_all_zones(
        self,
        start_date: str,
        end_date: str,
        market: str = "rt"
    ) -> pd.DataFrame:
        return generate_hourly_lmp(start_date, end_date)

    def fetch_load_forecast(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None
    ) -> pd.DataFrame:
        return generate_load_forecast()


def create_mock_client() -> MockPJMClient:
    """Create a mock PJM API client instance"""
    return MockPJMClient()


def test_mock_connection(client: Optional[MockPJMClient] = None) -> bool:
    """Mock connection test - always returns True"""
    return True


if __name__ == "__main__":
    print("Testing Mock Data Generator...")

    # Test load data
    load_df = generate_hourly_load("2025-01-01", "2025-01-07", ["PECO", "PSEG"])
    print(f"\nGenerated {len(load_df)} hourly load records")
    print(load_df.head())

    # Test LMP data
    lmp_df = generate_hourly_lmp("2025-01-01", "2025-01-07", ["PECO", "PSEG"])
    print(f"\nGenerated {len(lmp_df)} hourly LMP records")
    print(lmp_df.head())

    # Test forecast
    forecast_df = generate_load_forecast(["PECO"])
    print(f"\nGenerated {len(forecast_df)} forecast records")
    print(forecast_df.head())

    print("\nMock data generation successful!")
