"""
Price Forecasting Module

Predicts hourly prices for the next 7 days based on historical patterns,
incorporating load forecasts and similar condition matching.
"""

from typing import Dict, List, Tuple, Optional
from datetime import datetime, timedelta
import pandas as pd
import numpy as np
from dataclasses import dataclass
from loguru import logger

import sys
sys.path.append('..')
from config.settings import (
    FORECAST_DAYS,
    FORECAST_LOOKBACK_YEARS,
    LOAD_SIMILARITY_BAND,
    RECENCY_DECAY,
    PEAK_PRICE_PERCENTILE,
    PEAK_LOAD_PERCENTILE,
    FORECAST_CONFIDENCE_LEVEL
)


@dataclass
class HourlyForecast:
    """Forecast for a single hour"""
    target_datetime: datetime
    zone: str
    predicted_price: float
    price_lower: float
    price_upper: float
    predicted_load: float  # From PJM forecast
    is_predicted_price_peak: bool
    is_predicted_load_peak: bool
    confidence_score: float
    similar_hours_count: int


class PriceForecaster:
    """
    Forecasts hourly prices based on historical pattern matching
    
    Methodology:
    1. For each forecast hour, identify similar historical conditions:
       - Same day of week
       - Same hour of day
       - Similar forecasted load level (within +/- band)
       - Same or adjacent months (seasonality)
    
    2. Weight historical observations by:
       - Recency (more recent data weighted higher)
       - Load similarity (closer matches weighted higher)
    
    3. Calculate predicted price as weighted average with confidence intervals
    """
    
    def __init__(
        self,
        lookback_years: int = FORECAST_LOOKBACK_YEARS,
        load_band: float = LOAD_SIMILARITY_BAND,
        recency_decay: float = RECENCY_DECAY
    ):
        self.lookback_years = lookback_years
        self.load_band = load_band
        self.recency_decay = recency_decay
        
        # Thresholds computed from historical data
        self._price_threshold: Dict[str, float] = {}
        self._load_threshold: Dict[str, float] = {}
    
    def compute_thresholds(
        self,
        historical_prices: pd.DataFrame,
        historical_loads: pd.DataFrame,
        price_column: str = "total_lmp_rt",
        load_column: str = "load_mw"
    ):
        """
        Compute percentile thresholds for peak classification
        
        Args:
            historical_prices: Historical LMP data with 'zone' column
            historical_loads: Historical load data with 'zone' column
        """
        # Price thresholds by zone
        for zone in historical_prices["zone"].unique():
            zone_prices = historical_prices[historical_prices["zone"] == zone][price_column]
            self._price_threshold[zone] = zone_prices.quantile(PEAK_PRICE_PERCENTILE / 100)
        
        # Load thresholds by zone
        for zone in historical_loads["zone"].unique():
            zone_loads = historical_loads[historical_loads["zone"] == zone][load_column]
            self._load_threshold[zone] = zone_loads.quantile(PEAK_LOAD_PERCENTILE / 100)
        
        logger.info(f"Computed thresholds for {len(self._price_threshold)} zones")
    
    def find_similar_hours(
        self,
        target_datetime: datetime,
        target_load: float,
        zone: str,
        historical_df: pd.DataFrame,
        datetime_column: str = "datetime_beginning_ept",
        load_column: str = "load_mw",
        price_column: str = "total_lmp_rt"
    ) -> pd.DataFrame:
        """
        Find historical hours with similar conditions
        
        Args:
            target_datetime: Future datetime to forecast
            target_load: Forecasted load for that hour
            zone: Zone code
            historical_df: Historical data (must contain both load and price)
        
        Returns:
            DataFrame of similar historical hours with weights
        """
        # Filter to zone
        df = historical_df[historical_df["zone"] == zone].copy()
        
        if df.empty:
            return pd.DataFrame()
        
        # Same day of week
        target_dow = target_datetime.weekday()
        df = df[df[datetime_column].dt.weekday == target_dow]
        
        # Same hour of day
        target_hour = target_datetime.hour
        df = df[df[datetime_column].dt.hour == target_hour]
        
        # Same or adjacent months (seasonality)
        target_month = target_datetime.month
        adjacent_months = [
            (target_month - 1) if target_month > 1 else 12,
            target_month,
            (target_month + 1) if target_month < 12 else 1
        ]
        df = df[df[datetime_column].dt.month.isin(adjacent_months)]
        
        # Similar load level (within band)
        if target_load > 0:
            lower_bound = target_load * (1 - self.load_band)
            upper_bound = target_load * (1 + self.load_band)
            df = df[(df[load_column] >= lower_bound) & (df[load_column] <= upper_bound)]
        
        if df.empty:
            return pd.DataFrame()
        
        # Calculate weights
        df = df.copy()
        
        # Recency weight (exponential decay)
        days_ago = (target_datetime - df[datetime_column]).dt.days
        df["recency_weight"] = self.recency_decay ** (days_ago / 30)  # Monthly decay
        
        # Load similarity weight (closer = higher weight)
        if target_load > 0:
            load_diff = np.abs(df[load_column] - target_load) / target_load
            df["load_weight"] = 1 - load_diff  # Linear decay
        else:
            df["load_weight"] = 1.0
        
        # Combined weight
        df["weight"] = df["recency_weight"] * df["load_weight"]
        df["weight"] = df["weight"] / df["weight"].sum()  # Normalize
        
        return df
    
    def forecast_hour(
        self,
        target_datetime: datetime,
        target_load: float,
        zone: str,
        historical_df: pd.DataFrame,
        price_column: str = "total_lmp_rt"
    ) -> HourlyForecast:
        """
        Generate forecast for a single hour
        
        Args:
            target_datetime: Future datetime
            target_load: Forecasted load (from PJM 7-day forecast)
            zone: Zone code
            historical_df: Historical merged load/price data
        
        Returns:
            HourlyForecast object
        """
        similar_hours = self.find_similar_hours(
            target_datetime, target_load, zone, historical_df
        )
        
        if similar_hours.empty or len(similar_hours) < 5:
            # Not enough data for reliable forecast
            return HourlyForecast(
                target_datetime=target_datetime,
                zone=zone,
                predicted_price=np.nan,
                price_lower=np.nan,
                price_upper=np.nan,
                predicted_load=target_load,
                is_predicted_price_peak=False,
                is_predicted_load_peak=False,
                confidence_score=0.0,
                similar_hours_count=len(similar_hours)
            )
        
        prices = similar_hours[price_column]
        weights = similar_hours["weight"]
        
        # Weighted average prediction
        predicted_price = np.average(prices, weights=weights)
        
        # Confidence interval (weighted percentiles)
        sorted_idx = prices.argsort()
        sorted_prices = prices.iloc[sorted_idx]
        sorted_weights = weights.iloc[sorted_idx]
        cumsum = sorted_weights.cumsum()
        
        alpha = (1 - FORECAST_CONFIDENCE_LEVEL) / 2
        lower_idx = (cumsum >= alpha).idxmax()
        upper_idx = (cumsum >= (1 - alpha)).idxmax()
        
        price_lower = sorted_prices[lower_idx]
        price_upper = sorted_prices[upper_idx]
        
        # Peak classification
        is_price_peak = (
            predicted_price >= self._price_threshold.get(zone, float('inf'))
        )
        is_load_peak = (
            target_load >= self._load_threshold.get(zone, float('inf'))
        )
        
        # Confidence score based on sample size and variance
        variance = np.average((prices - predicted_price) ** 2, weights=weights)
        cv = np.sqrt(variance) / predicted_price if predicted_price > 0 else 1.0
        confidence_score = min(1.0, max(0.0, 1.0 - cv)) * min(1.0, len(similar_hours) / 50)
        
        return HourlyForecast(
            target_datetime=target_datetime,
            zone=zone,
            predicted_price=predicted_price,
            price_lower=price_lower,
            price_upper=price_upper,
            predicted_load=target_load,
            is_predicted_price_peak=is_price_peak,
            is_predicted_load_peak=is_load_peak,
            confidence_score=confidence_score,
            similar_hours_count=len(similar_hours)
        )
    
    def forecast_week(
        self,
        start_datetime: datetime,
        zone: str,
        load_forecast_df: pd.DataFrame,
        historical_df: pd.DataFrame,
        load_column: str = "forecasted_load_mw"
    ) -> List[HourlyForecast]:
        """
        Generate 7-day hourly forecast for a zone
        
        Args:
            start_datetime: First hour to forecast
            zone: Zone code
            load_forecast_df: PJM 7-day load forecast
            historical_df: Historical merged load/price data
        
        Returns:
            List of HourlyForecast objects (168 hours)
        """
        forecasts = []
        
        for hour_offset in range(FORECAST_DAYS * 24):
            target_dt = start_datetime + timedelta(hours=hour_offset)
            
            # Get forecasted load for this hour
            target_load = self._get_forecasted_load(
                target_dt, zone, load_forecast_df, load_column
            )
            
            forecast = self.forecast_hour(
                target_dt, target_load, zone, historical_df
            )
            forecasts.append(forecast)
        
        return forecasts
    
    def _get_forecasted_load(
        self,
        target_datetime: datetime,
        zone: str,
        load_forecast_df: pd.DataFrame,
        load_column: str
    ) -> float:
        """Extract forecasted load for a specific hour and zone"""
        
        if load_forecast_df.empty:
            return 0.0
        
        # Filter to zone and target hour
        mask = (
            (load_forecast_df["zone"] == zone) &
            (load_forecast_df["forecast_datetime_ept"] == target_datetime)
        )
        
        matching = load_forecast_df[mask]
        
        if matching.empty:
            # Try closest hour
            zone_data = load_forecast_df[load_forecast_df["zone"] == zone]
            if zone_data.empty:
                return 0.0
            
            time_diffs = abs(zone_data["forecast_datetime_ept"] - target_datetime)
            closest_idx = time_diffs.idxmin()
            return zone_data.loc[closest_idx, load_column]
        
        return matching.iloc[0][load_column]
    
    def forecast_all_zones(
        self,
        start_datetime: datetime,
        zones: List[str],
        load_forecast_df: pd.DataFrame,
        historical_df: pd.DataFrame
    ) -> Dict[str, List[HourlyForecast]]:
        """
        Generate forecasts for all zones
        
        Args:
            start_datetime: First hour to forecast
            zones: List of zone codes
            load_forecast_df: PJM 7-day load forecast
            historical_df: Historical merged load/price data
        
        Returns:
            Dictionary mapping zone to list of forecasts
        """
        results = {}
        
        for zone in zones:
            logger.info(f"Generating forecast for {zone}")
            forecasts = self.forecast_week(
                start_datetime, zone, load_forecast_df, historical_df
            )
            results[zone] = forecasts
        
        return results


def forecasts_to_dataframe(forecasts: List[HourlyForecast]) -> pd.DataFrame:
    """Convert list of HourlyForecast objects to DataFrame"""
    if not forecasts:
        return pd.DataFrame()
    
    return pd.DataFrame([
        {
            "target_datetime": f.target_datetime,
            "zone": f.zone,
            "predicted_price": f.predicted_price,
            "price_lower": f.price_lower,
            "price_upper": f.price_upper,
            "predicted_load": f.predicted_load,
            "is_predicted_price_peak": f.is_predicted_price_peak,
            "is_predicted_load_peak": f.is_predicted_load_peak,
            "confidence_score": f.confidence_score,
            "similar_hours_count": f.similar_hours_count
        }
        for f in forecasts
    ])


def identify_high_alert_hours(
    forecasts: Dict[str, List[HourlyForecast]]
) -> List[Tuple[str, HourlyForecast]]:
    """
    Identify hours where both load and price peaks are predicted
    
    Args:
        forecasts: Dictionary of zone -> forecast list
    
    Returns:
        List of (zone, forecast) tuples for high-alert hours
    """
    alerts = []
    
    for zone, zone_forecasts in forecasts.items():
        for forecast in zone_forecasts:
            if forecast.is_predicted_price_peak and forecast.is_predicted_load_peak:
                alerts.append((zone, forecast))
    
    # Sort by datetime
    alerts.sort(key=lambda x: x[1].target_datetime)
    
    return alerts


if __name__ == "__main__":
    # Test with synthetic data
    import numpy as np
    from datetime import datetime, timedelta
    
    print("Testing Price Forecaster...")
    
    # Generate synthetic historical data
    np.random.seed(42)
    
    start_date = datetime(2023, 1, 1)
    hours = [start_date + timedelta(hours=i) for i in range(365 * 24)]
    
    historical_data = []
    for h in hours:
        # Synthetic load with daily/seasonal patterns
        base = 10000
        hour_effect = 2000 * np.sin((h.hour - 6) * np.pi / 12) if 6 <= h.hour <= 22 else -1000
        seasonal_effect = 1500 * np.sin((h.month - 1) * np.pi / 6)  # Summer peak
        dow_effect = -500 if h.weekday() >= 5 else 0  # Lower on weekends
        load = base + hour_effect + seasonal_effect + dow_effect + np.random.normal(0, 300)
        
        # Price correlated with load
        price = 30 + 0.003 * (load - 10000) + np.random.normal(0, 15)
        
        historical_data.append({
            "datetime_beginning_ept": h,
            "zone": "TEST",
            "load_mw": max(5000, load),
            "total_lmp_rt": max(10, price)
        })
    
    historical_df = pd.DataFrame(historical_data)
    
    # Initialize forecaster
    forecaster = PriceForecaster()
    forecaster.compute_thresholds(historical_df, historical_df)
    
    # Create mock load forecast
    forecast_start = datetime(2024, 7, 15, 0)
    load_forecast_data = []
    for i in range(7 * 24):
        h = forecast_start + timedelta(hours=i)
        forecasted_load = 10000 + 2000 * np.sin((h.hour - 6) * np.pi / 12)
        load_forecast_data.append({
            "forecast_datetime_ept": h,
            "zone": "TEST",
            "forecasted_load_mw": forecasted_load
        })
    
    load_forecast_df = pd.DataFrame(load_forecast_data)
    
    # Generate forecast
    forecasts = forecaster.forecast_week(
        forecast_start, "TEST", load_forecast_df, historical_df
    )
    
    print(f"\nGenerated {len(forecasts)} hourly forecasts")
    
    # Show sample
    print("\nSample forecasts (first 24 hours):")
    for f in forecasts[:24]:
        peak_indicator = ""
        if f.is_predicted_price_peak and f.is_predicted_load_peak:
            peak_indicator = " ⚠️ BOTH PEAKS"
        elif f.is_predicted_price_peak:
            peak_indicator = " 💰 Price Peak"
        elif f.is_predicted_load_peak:
            peak_indicator = " ⚡ Load Peak"
        
        print(
            f"  {f.target_datetime.strftime('%Y-%m-%d %H:%M')} | "
            f"Price: ${f.predicted_price:5.1f} [{f.price_lower:.0f}-{f.price_upper:.0f}] | "
            f"Load: {f.predicted_load:,.0f} MW | "
            f"Conf: {f.confidence_score:.0%}{peak_indicator}"
        )
    
    # Find high alert hours
    print("\nHigh Alert Hours (both price and load peaks predicted):")
    alerts = identify_high_alert_hours({"TEST": forecasts})
    for zone, f in alerts[:10]:
        print(
            f"  {f.target_datetime.strftime('%Y-%m-%d %H:%M')} | "
            f"${f.predicted_price:.1f}/MWh | {f.predicted_load:,.0f} MW"
        )
