"""
PJM Peak Analysis Tool - Configuration Settings
"""

import os
from dotenv import load_dotenv

load_dotenv()

# =============================================================================
# PJM API Configuration
# =============================================================================

PJM_API_BASE_URL = "https://api.pjm.com/api/v1"
PJM_SUBSCRIPTION_KEY = os.getenv("PJM_SUBSCRIPTION_KEY")

# Rate limiting (requests per minute)
MEMBER_RATE_LIMIT = 600
NON_MEMBER_RATE_LIMIT = 6

# =============================================================================
# Zone Configuration
# =============================================================================

PJM_ZONES = [
    'AEP',      # American Electric Power
    'APS',      # Allegheny Power Systems
    'ATSI',     # FirstEnergy Ohio
    'BGE',      # Baltimore Gas & Electric
    'COMED',    # Commonwealth Edison
    'DAY',      # Dayton Power & Light
    'DEOK',     # Duke Energy Ohio/Kentucky
    'DOM',      # Dominion Virginia Power
    'DPL',      # Delmarva Power & Light
    'DUQ',      # Duquesne Light
    'EKPC',     # East Kentucky Power Cooperative
    'JCPL',     # Jersey Central Power & Light
    'METED',    # Metropolitan Edison
    'PECO',     # PECO Energy
    'PENELEC',  # Pennsylvania Electric
    'PEPCO',    # Potomac Electric Power
    'PPL',      # PPL Electric Utilities
    'PSEG',     # Public Service Electric & Gas
    'RECO',     # Rockland Electric
]

# Zone to pricing node name mapping (for LMP queries)
# These are the aggregate zonal pricing nodes
ZONE_PNODE_NAMES = {zone: f"{zone}" for zone in PJM_ZONES}
ZONE_PNODE_NAMES['RTO'] = 'PJM-RTO'

# Full list including RTO aggregate
ALL_ZONES = PJM_ZONES + ['RTO']

# Zone display names for reports
ZONE_DISPLAY_NAMES = {
    'AEP': 'American Electric Power',
    'APS': 'Allegheny Power Systems',
    'ATSI': 'FirstEnergy Ohio',
    'BGE': 'Baltimore Gas & Electric',
    'COMED': 'Commonwealth Edison',
    'DAY': 'Dayton Power & Light',
    'DEOK': 'Duke Energy Ohio/Kentucky',
    'DOM': 'Dominion Virginia Power',
    'DPL': 'Delmarva Power & Light',
    'DUQ': 'Duquesne Light',
    'EKPC': 'East Kentucky Power Cooperative',
    'JCPL': 'Jersey Central Power & Light',
    'METED': 'Metropolitan Edison',
    'PECO': 'PECO Energy',
    'PENELEC': 'Pennsylvania Electric',
    'PEPCO': 'Potomac Electric Power',
    'PPL': 'PPL Electric Utilities',
    'PSEG': 'Public Service Electric & Gas',
    'RECO': 'Rockland Electric',
    'RTO': 'PJM RTO (System-Wide)',
}

# =============================================================================
# Analysis Parameters
# =============================================================================

# Peak identification
PEAK_COUNT = 5  # Top N hours per month to identify
HISTORICAL_MONTHS = 12  # Rolling lookback period for analysis

# Overlap analysis
NEAR_MATCH_HOURS = 1  # Hours +/- for "near match" overlap calculation

# =============================================================================
# Forecast Parameters
# =============================================================================

FORECAST_DAYS = 7  # Days to forecast ahead
FORECAST_LOOKBACK_YEARS = 2  # Historical data for pattern matching
LOAD_SIMILARITY_BAND = 0.10  # +/- 10% for similar load matching
RECENCY_DECAY = 0.95  # Weight decay per month for older observations

# Percentile thresholds for peak flagging
PEAK_PRICE_PERCENTILE = 90
PEAK_LOAD_PERCENTILE = 90

# Confidence interval
FORECAST_CONFIDENCE_LEVEL = 0.80  # 80% confidence interval

# =============================================================================
# Output Configuration
# =============================================================================

# Directories
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUTS_DIR = os.path.join(BASE_DIR, "outputs")
REPORTS_DIR = os.path.join(OUTPUTS_DIR, "reports")
CHARTS_DIR = os.path.join(OUTPUTS_DIR, "charts")
DATA_DIR = os.path.join(OUTPUTS_DIR, "data")

# Database
DATABASE_PATH = os.path.join(BASE_DIR, "data", "pjm_peaks.db")

# Report settings
REPORT_TIMEZONE = "US/Eastern"

# =============================================================================
# Dashboard Configuration
# =============================================================================

DASHBOARD_HOST = "0.0.0.0"
DASHBOARD_PORT = 8050
DASHBOARD_DEBUG = os.getenv("DASHBOARD_DEBUG", "false").lower() == "true"

# =============================================================================
# Logging
# =============================================================================

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FILE = os.path.join(BASE_DIR, "logs", "pjm_peaks.log")
