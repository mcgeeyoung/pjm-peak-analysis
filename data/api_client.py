"""
PJM Data Miner API Client

Handles all interactions with the PJM Data Miner 2 API including:
- Authentication
- Rate limiting
- Data fetching for load, LMP, and forecast feeds
- Pagination for large result sets
"""

import time
import requests
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Generator
import pandas as pd
from loguru import logger

import sys
sys.path.append('..')
from config.settings import (
    PJM_API_BASE_URL,
    PJM_SUBSCRIPTION_KEY,
    MEMBER_RATE_LIMIT,
    PJM_ZONES,
    ZONE_PNODE_NAMES,
)


class PJMApiError(Exception):
    """Custom exception for PJM API errors"""
    pass


class RateLimiter:
    """Simple rate limiter for API calls"""
    
    def __init__(self, calls_per_minute: int = MEMBER_RATE_LIMIT):
        self.calls_per_minute = calls_per_minute
        self.min_interval = 60.0 / calls_per_minute
        self.last_call_time = 0
    
    def wait(self):
        """Wait if necessary to respect rate limit"""
        elapsed = time.time() - self.last_call_time
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self.last_call_time = time.time()


class PJMDataMinerClient:
    """
    Client for PJM Data Miner 2 API
    
    Usage:
        client = PJMDataMinerClient(subscription_key="your_key")
        
        # Fetch hourly load for a zone
        load_data = client.fetch_hourly_load(
            zone="PECO",
            start_date="2024-01-01",
            end_date="2024-01-31"
        )
        
        # Fetch hourly LMPs
        lmp_data = client.fetch_hourly_lmp(
            pnode_name="PECO",
            start_date="2024-01-01",
            end_date="2024-01-31"
        )
    """
    
    def __init__(self, subscription_key: Optional[str] = None):
        self.base_url = PJM_API_BASE_URL
        self.subscription_key = subscription_key or PJM_SUBSCRIPTION_KEY
        
        if not self.subscription_key:
            raise ValueError(
                "PJM subscription key required. Set PJM_SUBSCRIPTION_KEY "
                "environment variable or pass to constructor."
            )
        
        self.session = requests.Session()
        self.session.headers.update({
            "Ocp-Apim-Subscription-Key": self.subscription_key,
            "Accept": "application/json"
        })
        
        self.rate_limiter = RateLimiter()
        
        # Cache for pricing node IDs
        self._pnode_cache: Dict[str, int] = {}
    
    def _make_request(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Make a rate-limited request to the PJM API
        
        Args:
            endpoint: API endpoint (e.g., 'hrl_load_metered')
            params: Query parameters
        
        Returns:
            JSON response as dictionary
        """
        self.rate_limiter.wait()
        
        url = f"{self.base_url}/{endpoint}"
        
        try:
            response = self.session.get(url, params=params, timeout=60)
            response.raise_for_status()
            return response.json()
        
        except requests.exceptions.HTTPError as e:
            logger.error(f"HTTP error for {endpoint}: {e}")
            logger.error(f"Response: {response.text}")
            raise PJMApiError(f"API request failed: {e}")
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Request error for {endpoint}: {e}")
            raise PJMApiError(f"Request failed: {e}")
    
    def _fetch_paginated(
        self,
        endpoint: str,
        params: Dict[str, Any],
        max_rows: int = 50000
    ) -> Generator[Dict[str, Any], None, None]:
        """
        Fetch data with pagination support
        
        Args:
            endpoint: API endpoint
            params: Base query parameters
            max_rows: Maximum rows per request
        
        Yields:
            Individual records from the API
        """
        params = params.copy()
        params["startRow"] = 1
        params["rowCount"] = max_rows
        
        total_fetched = 0
        
        while True:
            response = self._make_request(endpoint, params)
            
            items = response.get("items", [])
            if not items:
                break
            
            for item in items:
                yield item
                total_fetched += 1
            
            # Check if there are more rows
            total_rows = response.get("totalRows", 0)
            if total_fetched >= total_rows:
                break
            
            params["startRow"] = total_fetched + 1
            logger.debug(f"Fetched {total_fetched}/{total_rows} rows from {endpoint}")
    
    # =========================================================================
    # Pricing Node Methods
    # =========================================================================
    
    def get_pnode_id(self, pnode_name: str) -> Optional[int]:
        """
        Get the pricing node ID for a given pnode name
        
        Args:
            pnode_name: Pricing node name (e.g., 'PECO', 'AEP')
        
        Returns:
            Pricing node ID or None if not found
        """
        if pnode_name in self._pnode_cache:
            return self._pnode_cache[pnode_name]
        
        # Search for the pnode
        params = {
            "pnode_name": pnode_name,
            "rowCount": 100
        }
        
        response = self._make_request("pnode", params)
        items = response.get("items", [])
        
        # Look for aggregate zone node
        for item in items:
            if item.get("pnode_name") == pnode_name:
                pnode_id = item.get("pnode_id")
                self._pnode_cache[pnode_name] = pnode_id
                return pnode_id
        
        logger.warning(f"Pricing node not found: {pnode_name}")
        return None
    
    def get_zone_pnode_ids(self) -> Dict[str, int]:
        """
        Get pricing node IDs for all PJM zones
        
        Returns:
            Dictionary mapping zone names to pnode IDs
        """
        zone_pnodes = {}
        
        for zone, pnode_name in ZONE_PNODE_NAMES.items():
            pnode_id = self.get_pnode_id(pnode_name)
            if pnode_id:
                zone_pnodes[zone] = pnode_id
            else:
                logger.warning(f"Could not find pnode for zone: {zone}")
        
        return zone_pnodes
    
    # =========================================================================
    # Load Data Methods
    # =========================================================================
    
    def fetch_hourly_load(
        self,
        zone: str,
        start_date: str,
        end_date: str
    ) -> pd.DataFrame:
        """
        Fetch hourly metered load for a zone
        
        Args:
            zone: PJM zone code (e.g., 'PECO', 'AEP', 'RTO')
            start_date: Start date (YYYY-MM-DD)
            end_date: End date (YYYY-MM-DD)
        
        Returns:
            DataFrame with columns: datetime_beginning_ept, zone, load_mw, is_verified
        """
        logger.info(f"Fetching hourly load for {zone} from {start_date} to {end_date}")
        
        # Map 'RTO' to the appropriate area name for the API
        area = zone if zone != 'RTO' else 'RTO_COMBINED'
        
        params = {
            "datetime_beginning_ept": f"{start_date}to{end_date}",
        }
        
        # The API may use different field names for filtering by area
        if zone != 'RTO':
            params["area"] = zone
        
        records = list(self._fetch_paginated("hrl_load_metered", params))
        
        if not records:
            logger.warning(f"No load data returned for {zone}")
            return pd.DataFrame()
        
        df = pd.DataFrame(records)
        
        # Standardize column names
        df = df.rename(columns={
            "datetime_beginning_ept": "datetime_beginning_ept",
            "area": "zone",
            "mw": "load_mw",
            "is_verified": "is_verified"
        })
        
        # Filter to specific zone if we got multiple
        if "zone" in df.columns and zone != 'RTO':
            df = df[df["zone"] == zone]
        
        # Convert datetime
        df["datetime_beginning_ept"] = pd.to_datetime(df["datetime_beginning_ept"])
        
        # Sort by datetime
        df = df.sort_values("datetime_beginning_ept").reset_index(drop=True)
        
        logger.info(f"Retrieved {len(df)} hourly load records for {zone}")
        return df
    
    def fetch_hourly_load_all_zones(
        self,
        start_date: str,
        end_date: str
    ) -> pd.DataFrame:
        """
        Fetch hourly load for all zones in a single optimized call
        
        Args:
            start_date: Start date (YYYY-MM-DD)
            end_date: End date (YYYY-MM-DD)
        
        Returns:
            DataFrame with load data for all zones
        """
        logger.info(f"Fetching hourly load for all zones from {start_date} to {end_date}")
        
        params = {
            "datetime_beginning_ept": f"{start_date}to{end_date}",
        }
        
        records = list(self._fetch_paginated("hrl_load_metered", params))
        
        if not records:
            logger.warning("No load data returned")
            return pd.DataFrame()
        
        df = pd.DataFrame(records)
        df["datetime_beginning_ept"] = pd.to_datetime(df["datetime_beginning_ept"])
        df = df.sort_values(["area", "datetime_beginning_ept"]).reset_index(drop=True)
        
        logger.info(f"Retrieved {len(df)} total hourly load records")
        return df
    
    # =========================================================================
    # LMP Data Methods
    # =========================================================================
    
    def fetch_hourly_lmp(
        self,
        pnode_name: str,
        start_date: str,
        end_date: str,
        market: str = "rt"  # 'rt' for real-time, 'da' for day-ahead
    ) -> pd.DataFrame:
        """
        Fetch hourly LMPs for a pricing node
        
        Args:
            pnode_name: Pricing node name (e.g., 'PECO', 'AEP')
            start_date: Start date (YYYY-MM-DD)
            end_date: End date (YYYY-MM-DD)
            market: 'rt' for real-time or 'da' for day-ahead
        
        Returns:
            DataFrame with LMP data
        """
        logger.info(f"Fetching {market.upper()} hourly LMPs for {pnode_name}")
        
        endpoint = "rt_hrl_lmps" if market == "rt" else "da_hrl_lmps"
        
        params = {
            "datetime_beginning_ept": f"{start_date}to{end_date}",
            "pnode_name": pnode_name,
        }
        
        records = list(self._fetch_paginated(endpoint, params))
        
        if not records:
            logger.warning(f"No LMP data returned for {pnode_name}")
            return pd.DataFrame()
        
        df = pd.DataFrame(records)
        df["datetime_beginning_ept"] = pd.to_datetime(df["datetime_beginning_ept"])
        df = df.sort_values("datetime_beginning_ept").reset_index(drop=True)
        
        logger.info(f"Retrieved {len(df)} hourly LMP records for {pnode_name}")
        return df
    
    def fetch_hourly_lmp_all_zones(
        self,
        start_date: str,
        end_date: str,
        market: str = "rt"
    ) -> pd.DataFrame:
        """
        Fetch hourly LMPs for all zone aggregate nodes
        
        Note: This makes multiple API calls, one per zone.
        
        Args:
            start_date: Start date (YYYY-MM-DD)
            end_date: End date (YYYY-MM-DD)
            market: 'rt' for real-time or 'da' for day-ahead
        
        Returns:
            DataFrame with LMP data for all zones
        """
        all_data = []
        
        for zone, pnode_name in ZONE_PNODE_NAMES.items():
            try:
                df = self.fetch_hourly_lmp(pnode_name, start_date, end_date, market)
                if not df.empty:
                    df["zone"] = zone
                    all_data.append(df)
            except PJMApiError as e:
                logger.error(f"Failed to fetch LMP for {zone}: {e}")
                continue
        
        if not all_data:
            return pd.DataFrame()
        
        combined = pd.concat(all_data, ignore_index=True)
        combined = combined.sort_values(
            ["zone", "datetime_beginning_ept"]
        ).reset_index(drop=True)
        
        return combined
    
    # =========================================================================
    # Forecast Data Methods
    # =========================================================================
    
    def fetch_load_forecast(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None
    ) -> pd.DataFrame:
        """
        Fetch 7-day load forecast
        
        Args:
            start_date: Optional start date filter
            end_date: Optional end date filter
        
        Returns:
            DataFrame with forecast data by zone
        """
        logger.info("Fetching 7-day load forecast")
        
        params = {}
        if start_date and end_date:
            params["evaluated_at_ept"] = f"{start_date}to{end_date}"
        
        records = list(self._fetch_paginated("load_frcstd_7_day", params))
        
        if not records:
            logger.warning("No forecast data returned")
            return pd.DataFrame()
        
        df = pd.DataFrame(records)
        
        # Convert datetime columns
        for col in df.columns:
            if "datetime" in col.lower() or "ept" in col.lower():
                df[col] = pd.to_datetime(df[col])
        
        logger.info(f"Retrieved {len(df)} forecast records")
        return df
    
    # =========================================================================
    # Ancillary Data Methods
    # =========================================================================
    
    def fetch_generation_by_fuel(
        self,
        start_date: str,
        end_date: str
    ) -> pd.DataFrame:
        """
        Fetch generation by fuel type
        
        Args:
            start_date: Start date (YYYY-MM-DD)
            end_date: End date (YYYY-MM-DD)
        
        Returns:
            DataFrame with generation by fuel type
        """
        logger.info(f"Fetching generation by fuel type from {start_date} to {end_date}")
        
        params = {
            "datetime_beginning_ept": f"{start_date}to{end_date}",
        }
        
        records = list(self._fetch_paginated("gen_by_fuel", params))
        
        if not records:
            return pd.DataFrame()
        
        df = pd.DataFrame(records)
        df["datetime_beginning_ept"] = pd.to_datetime(df["datetime_beginning_ept"])
        
        return df
    
    def fetch_daily_generation_capacity(
        self,
        start_date: str,
        end_date: str
    ) -> pd.DataFrame:
        """
        Fetch daily generation capacity data
        
        Args:
            start_date: Start date (YYYY-MM-DD)
            end_date: End date (YYYY-MM-DD)
        
        Returns:
            DataFrame with daily capacity data
        """
        logger.info(f"Fetching daily generation capacity from {start_date} to {end_date}")
        
        params = {
            "datetime_beginning_ept": f"{start_date}to{end_date}",
        }
        
        records = list(self._fetch_paginated("day_gen_capacity", params))
        
        if not records:
            return pd.DataFrame()
        
        df = pd.DataFrame(records)
        df["datetime_beginning_ept"] = pd.to_datetime(df["datetime_beginning_ept"])
        
        return df


# =============================================================================
# Convenience Functions
# =============================================================================

def create_client(subscription_key: Optional[str] = None) -> PJMDataMinerClient:
    """Create a PJM API client instance"""
    return PJMDataMinerClient(subscription_key=subscription_key)


def test_connection(client: Optional[PJMDataMinerClient] = None) -> bool:
    """
    Test API connection by fetching a small amount of data
    
    Returns:
        True if connection successful, False otherwise
    """
    try:
        if client is None:
            client = create_client()
        
        # Try to fetch pricing nodes as a simple test
        response = client._make_request("pnode", {"rowCount": 1})
        return "items" in response
    
    except Exception as e:
        logger.error(f"Connection test failed: {e}")
        return False


if __name__ == "__main__":
    # Quick test
    from datetime import datetime, timedelta
    
    print("Testing PJM Data Miner API Client...")
    
    try:
        client = create_client()
        
        if test_connection(client):
            print("✓ Connection successful")
            
            # Test fetching some data
            end_date = datetime.now().strftime("%Y-%m-%d")
            start_date = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
            
            print(f"\nFetching sample load data ({start_date} to {end_date})...")
            load_df = client.fetch_hourly_load("PECO", start_date, end_date)
            print(f"✓ Retrieved {len(load_df)} load records")
            
            if not load_df.empty:
                print(f"  Sample: {load_df.iloc[0].to_dict()}")
        else:
            print("✗ Connection failed")
    
    except Exception as e:
        print(f"✗ Error: {e}")
