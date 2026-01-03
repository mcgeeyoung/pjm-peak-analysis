"""
Peak Hour Analysis Module

Identifies top N peak hours for load and price, calculates overlap metrics,
and performs historical pattern analysis.
"""

from typing import Dict, List, Tuple, Optional
from datetime import datetime
import pandas as pd
import numpy as np
from dataclasses import dataclass
from loguru import logger

import sys
sys.path.append('..')
from config.settings import PEAK_COUNT, NEAR_MATCH_HOURS


@dataclass
class PeakHour:
    """Represents a single peak hour"""
    datetime: datetime
    value: float
    rank: int
    zone: str
    peak_type: str  # 'load' or 'price'


@dataclass
class OverlapMetrics:
    """Metrics quantifying load/price peak overlap"""
    exact_overlap_count: int
    exact_overlap_rate: float
    near_overlap_count: int
    near_overlap_rate: float
    same_day_overlap_count: int
    same_day_overlap_rate: float
    hourly_correlation: float
    avg_hour_proximity: float


class PeakAnalyzer:
    """
    Analyzes peak load and price hours
    
    Usage:
        analyzer = PeakAnalyzer()
        
        # Identify peaks for a month
        load_peaks, price_peaks = analyzer.identify_monthly_peaks(
            load_df, lmp_df, zone="PECO", year_month="2024-07"
        )
        
        # Calculate overlap
        overlap = analyzer.calculate_overlap(load_peaks, price_peaks)
    """
    
    def __init__(self, peak_count: int = PEAK_COUNT):
        self.peak_count = peak_count
    
    def identify_peak_hours(
        self,
        df: pd.DataFrame,
        value_column: str,
        datetime_column: str = "datetime_beginning_ept",
        n: Optional[int] = None
    ) -> List[PeakHour]:
        """
        Identify top N peak hours from a DataFrame
        
        Args:
            df: DataFrame with hourly data
            value_column: Column containing values to rank (load_mw, total_lmp_rt, etc.)
            datetime_column: Column containing timestamps
            n: Number of peaks (defaults to self.peak_count)
        
        Returns:
            List of PeakHour objects, ranked 1 to N
        """
        n = n or self.peak_count
        
        if df.empty:
            return []
        
        # Sort by value descending and take top N
        sorted_df = df.nlargest(n, value_column)
        
        peaks = []
        for rank, (_, row) in enumerate(sorted_df.iterrows(), start=1):
            peak = PeakHour(
                datetime=row[datetime_column],
                value=row[value_column],
                rank=rank,
                zone=row.get("zone", "unknown"),
                peak_type="unknown"  # Will be set by caller
            )
            peaks.append(peak)
        
        return peaks
    
    def identify_monthly_peaks(
        self,
        load_df: pd.DataFrame,
        lmp_df: pd.DataFrame,
        zone: str,
        year_month: str,
        load_column: str = "load_mw",
        price_column: str = "total_lmp_rt"
    ) -> Tuple[List[PeakHour], List[PeakHour]]:
        """
        Identify peak load and price hours for a specific month and zone
        
        Args:
            load_df: DataFrame with hourly load data
            lmp_df: DataFrame with hourly LMP data
            zone: Zone code
            year_month: Month in 'YYYY-MM' format
            load_column: Column name for load values
            price_column: Column name for price values
        
        Returns:
            Tuple of (load_peaks, price_peaks)
        """
        # Filter to the specified month
        year, month = map(int, year_month.split("-"))
        
        # Filter load data
        load_monthly = load_df[
            (load_df["datetime_beginning_ept"].dt.year == year) &
            (load_df["datetime_beginning_ept"].dt.month == month)
        ].copy()
        
        if "zone" in load_monthly.columns:
            load_monthly = load_monthly[load_monthly["zone"] == zone]
        
        # Filter LMP data
        lmp_monthly = lmp_df[
            (lmp_df["datetime_beginning_ept"].dt.year == year) &
            (lmp_df["datetime_beginning_ept"].dt.month == month)
        ].copy()
        
        if "zone" in lmp_monthly.columns:
            lmp_monthly = lmp_monthly[lmp_monthly["zone"] == zone]
        
        # Identify load peaks
        load_peaks = self.identify_peak_hours(load_monthly, load_column)
        for peak in load_peaks:
            peak.zone = zone
            peak.peak_type = "load"
        
        # Identify price peaks
        price_peaks = self.identify_peak_hours(lmp_monthly, price_column)
        for peak in price_peaks:
            peak.zone = zone
            peak.peak_type = "price"
        
        return load_peaks, price_peaks
    
    def calculate_overlap(
        self,
        load_peaks: List[PeakHour],
        price_peaks: List[PeakHour],
        load_df: Optional[pd.DataFrame] = None,
        lmp_df: Optional[pd.DataFrame] = None
    ) -> OverlapMetrics:
        """
        Calculate overlap metrics between load and price peaks
        
        Args:
            load_peaks: List of peak load hours
            price_peaks: List of peak price hours
            load_df: Full load DataFrame (for correlation calculation)
            lmp_df: Full LMP DataFrame (for correlation calculation)
        
        Returns:
            OverlapMetrics object
        """
        if not load_peaks or not price_peaks:
            return OverlapMetrics(
                exact_overlap_count=0,
                exact_overlap_rate=0.0,
                near_overlap_count=0,
                near_overlap_rate=0.0,
                same_day_overlap_count=0,
                same_day_overlap_rate=0.0,
                hourly_correlation=0.0,
                avg_hour_proximity=float('inf')
            )
        
        load_datetimes = {p.datetime for p in load_peaks}
        price_datetimes = {p.datetime for p in price_peaks}
        
        # Exact overlap
        exact_overlap = load_datetimes & price_datetimes
        exact_overlap_count = len(exact_overlap)
        
        # Near overlap (within +/- NEAR_MATCH_HOURS)
        near_overlap_count = 0
        for load_dt in load_datetimes:
            for price_dt in price_datetimes:
                hour_diff = abs((load_dt - price_dt).total_seconds() / 3600)
                if 0 < hour_diff <= NEAR_MATCH_HOURS:
                    near_overlap_count += 1
                    break  # Count each load hour only once
        
        # Same day overlap
        load_dates = {p.datetime.date() for p in load_peaks}
        price_dates = {p.datetime.date() for p in price_peaks}
        same_day_overlap = load_dates & price_dates
        same_day_overlap_count = len(same_day_overlap)
        
        # Average hour proximity
        proximities = []
        for load_peak in load_peaks:
            min_diff = min(
                abs((load_peak.datetime - price_peak.datetime).total_seconds() / 3600)
                for price_peak in price_peaks
            )
            proximities.append(min_diff)
        avg_hour_proximity = np.mean(proximities) if proximities else float('inf')
        
        # Hourly correlation (if full data provided)
        hourly_correlation = 0.0
        if load_df is not None and lmp_df is not None:
            hourly_correlation = self._calculate_hourly_correlation(load_df, lmp_df)
        
        n = len(load_peaks)
        
        return OverlapMetrics(
            exact_overlap_count=exact_overlap_count,
            exact_overlap_rate=exact_overlap_count / n if n > 0 else 0.0,
            near_overlap_count=near_overlap_count,
            near_overlap_rate=near_overlap_count / n if n > 0 else 0.0,
            same_day_overlap_count=same_day_overlap_count,
            same_day_overlap_rate=same_day_overlap_count / n if n > 0 else 0.0,
            hourly_correlation=hourly_correlation,
            avg_hour_proximity=avg_hour_proximity
        )
    
    def _calculate_hourly_correlation(
        self,
        load_df: pd.DataFrame,
        lmp_df: pd.DataFrame,
        load_column: str = "load_mw",
        price_column: str = "total_lmp_rt"
    ) -> float:
        """Calculate Pearson correlation between hourly load and price"""
        
        # Merge on datetime
        merged = pd.merge(
            load_df[["datetime_beginning_ept", load_column]],
            lmp_df[["datetime_beginning_ept", price_column]],
            on="datetime_beginning_ept",
            how="inner"
        )
        
        if len(merged) < 10:
            return 0.0
        
        correlation = merged[load_column].corr(merged[price_column])
        return correlation if not np.isnan(correlation) else 0.0
    
    def analyze_hour_of_day_distribution(
        self,
        peaks: List[PeakHour]
    ) -> Dict[int, int]:
        """
        Analyze which hours of day peaks tend to occur
        
        Args:
            peaks: List of peak hours
        
        Returns:
            Dictionary mapping hour (0-23) to count
        """
        distribution = {hour: 0 for hour in range(24)}
        
        for peak in peaks:
            hour = peak.datetime.hour
            distribution[hour] += 1
        
        return distribution
    
    def analyze_day_of_week_distribution(
        self,
        peaks: List[PeakHour]
    ) -> Dict[str, int]:
        """
        Analyze which days of week peaks tend to occur
        
        Args:
            peaks: List of peak hours
        
        Returns:
            Dictionary mapping day name to count
        """
        days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        distribution = {day: 0 for day in days}
        
        for peak in peaks:
            day_name = days[peak.datetime.weekday()]
            distribution[day_name] += 1
        
        return distribution


def analyze_zone_for_period(
    load_df: pd.DataFrame,
    lmp_df: pd.DataFrame,
    zone: str,
    start_month: str,
    end_month: str,
    peak_count: int = PEAK_COUNT
) -> Dict[str, Dict]:
    """
    Comprehensive peak analysis for a zone over multiple months
    
    Args:
        load_df: Full load DataFrame
        lmp_df: Full LMP DataFrame  
        zone: Zone code
        start_month: Start month (YYYY-MM)
        end_month: End month (YYYY-MM)
        peak_count: Number of peaks per month
    
    Returns:
        Dictionary with analysis results by month
    """
    analyzer = PeakAnalyzer(peak_count=peak_count)
    results = {}
    
    # Generate month range
    start = pd.Timestamp(start_month + "-01")
    end = pd.Timestamp(end_month + "-01")
    months = pd.date_range(start, end, freq="MS")
    
    for month in months:
        year_month = month.strftime("%Y-%m")
        
        load_peaks, price_peaks = analyzer.identify_monthly_peaks(
            load_df, lmp_df, zone, year_month
        )
        
        # Calculate overlap metrics
        month_load_df = load_df[
            (load_df["datetime_beginning_ept"].dt.to_period("M") == month.to_period("M"))
        ]
        month_lmp_df = lmp_df[
            (lmp_df["datetime_beginning_ept"].dt.to_period("M") == month.to_period("M"))
        ]
        
        overlap = analyzer.calculate_overlap(
            load_peaks, price_peaks, month_load_df, month_lmp_df
        )
        
        results[year_month] = {
            "load_peaks": load_peaks,
            "price_peaks": price_peaks,
            "overlap_metrics": overlap,
            "load_hour_distribution": analyzer.analyze_hour_of_day_distribution(load_peaks),
            "price_hour_distribution": analyzer.analyze_hour_of_day_distribution(price_peaks),
        }
    
    return results


def peaks_to_dataframe(peaks: List[PeakHour]) -> pd.DataFrame:
    """Convert list of PeakHour objects to a DataFrame"""
    if not peaks:
        return pd.DataFrame()
    
    return pd.DataFrame([
        {
            "datetime": p.datetime,
            "value": p.value,
            "rank": p.rank,
            "zone": p.zone,
            "peak_type": p.peak_type
        }
        for p in peaks
    ])


if __name__ == "__main__":
    # Example usage with synthetic data
    import numpy as np
    from datetime import datetime, timedelta
    
    print("Testing Peak Analysis Module...")
    
    # Generate synthetic data for testing
    np.random.seed(42)
    
    start_date = datetime(2024, 7, 1)
    hours = [start_date + timedelta(hours=i) for i in range(24 * 31)]
    
    # Synthetic load data (higher during afternoon hours)
    load_values = []
    for h in hours:
        base = 10000
        hour_effect = 2000 * np.sin((h.hour - 6) * np.pi / 12) if 6 <= h.hour <= 22 else -1000
        random_effect = np.random.normal(0, 500)
        load_values.append(max(5000, base + hour_effect + random_effect))
    
    load_df = pd.DataFrame({
        "datetime_beginning_ept": hours,
        "zone": "TEST",
        "load_mw": load_values
    })
    
    # Synthetic LMP data (correlated with load but with more variance)
    lmp_values = [
        max(10, 30 + 0.003 * (load - 10000) + np.random.normal(0, 20))
        for load in load_values
    ]
    
    lmp_df = pd.DataFrame({
        "datetime_beginning_ept": hours,
        "zone": "TEST", 
        "total_lmp_rt": lmp_values
    })
    
    # Run analysis
    analyzer = PeakAnalyzer(peak_count=5)
    
    load_peaks, price_peaks = analyzer.identify_monthly_peaks(
        load_df, lmp_df, "TEST", "2024-07"
    )
    
    print("\nTop 5 Load Peaks:")
    for peak in load_peaks:
        print(f"  Rank {peak.rank}: {peak.datetime} - {peak.value:.1f} MW")
    
    print("\nTop 5 Price Peaks:")
    for peak in price_peaks:
        print(f"  Rank {peak.rank}: {peak.datetime} - ${peak.value:.2f}/MWh")
    
    # Calculate overlap
    overlap = analyzer.calculate_overlap(load_peaks, price_peaks, load_df, lmp_df)
    
    print(f"\nOverlap Metrics:")
    print(f"  Exact overlap: {overlap.exact_overlap_count}/5 ({overlap.exact_overlap_rate:.0%})")
    print(f"  Near overlap (±1hr): {overlap.near_overlap_count}/5")
    print(f"  Same day overlap: {overlap.same_day_overlap_count}/5")
    print(f"  Hourly correlation: {overlap.hourly_correlation:.3f}")
    print(f"  Avg hour proximity: {overlap.avg_hour_proximity:.1f} hours")
    
    # Hour distribution
    print("\nPeak Load Hour Distribution:")
    hour_dist = analyzer.analyze_hour_of_day_distribution(load_peaks)
    for hour, count in hour_dist.items():
        if count > 0:
            print(f"  Hour {hour:02d}: {'█' * count} ({count})")
