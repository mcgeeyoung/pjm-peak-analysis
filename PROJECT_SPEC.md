# PJM Peak Demand & Pricing Analysis Tool

## Project Overview

A daily reporting system that analyzes peak demand hours and peak pricing hours across all PJM zones, identifies overlap patterns, and provides a 7-day forecast. Outputs include a markdown report and an interactive dashboard.

---

## Objectives

1. **Historical Analysis**: Identify top 5 peak load hours and top 5 peak price hours per month for each PJM zone and RTO-wide
2. **Overlap Analysis**: Quantify how often peak load and peak price hours coincide
3. **Forecasting**: Predict likely peak hours for the next 7 days based on historical patterns
4. **Reporting**: Generate daily markdown reports and an interactive dashboard

---

## Data Sources (PJM Data Miner 2 API)

### Primary Feeds

| Feed | API Endpoint | Purpose | Update Frequency |
|------|--------------|---------|------------------|
| `hrl_load_metered` | `/feed/hrl_load_metered/definition` | Hourly metered load by zone | Daily (with ~90 day adjustments) |
| `rt_hrl_lmps` | `/feed/rt_hrl_lmps/definition` | Real-Time hourly LMPs | Hourly |
| `da_hrl_lmps` | `/feed/da_hrl_lmps/definition` | Day-Ahead hourly LMPs | Daily |
| `load_frcstd_7_day` | `/feed/load_frcstd_7_day/definition` | 7-day load forecast by zone | Every 30 minutes |
| `pnode` | `/feed/pnode/definition` | Pricing node master data | As needed |

### API Base URL
```
https://api.pjm.com/api/v1/
```

### Authentication
- Requires PJM Tools account
- Uses subscription key header: `Ocp-Apim-Subscription-Key`

### Rate Limits
- Members: 600 requests/minute
- Non-members: 6 requests/minute

---

## Zone Configuration

### All PJM Zones (19 zones + RTO aggregate)

```python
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

RTO_AGGREGATE = 'RTO'  # PJM-wide aggregate
```

### Zone to Pricing Node Mapping

Each zone has a corresponding aggregate pricing node for LMP data:
- Format: `{ZONE}_ZONE` (e.g., `PECO_ZONE`, `AEP_ZONE`)
- RTO aggregate: `PJM_RTO`

---

## Analysis Methodology

### 1. Peak Hour Identification

**Monthly Peak Load Hours (Top 5)**
```
For each zone and month:
1. Retrieve all hourly load values
2. Rank hours by load (MW) descending
3. Select top 5 hours
4. Store: datetime, load_mw, rank
```

**Monthly Peak Price Hours (Top 5)**
```
For each zone and month:
1. Retrieve all hourly RT-LMP values for zone aggregate pnode
2. Rank hours by total_lmp_rt ($/MWh) descending
3. Select top 5 hours
4. Store: datetime, lmp, rank
```

### 2. Overlap Analysis

**Metrics to Calculate:**

| Metric | Description | Formula |
|--------|-------------|---------|
| Exact Overlap | Hours appearing in both top 5 lists | Count of hours in both sets |
| Overlap Rate | Percentage of peak load hours that are also peak price hours | (Overlap Count / 5) × 100 |
| Hour Proximity | Average time difference between nearest load/price peaks | Mean of minimum time gaps |
| Correlation | Hourly correlation between load and price | Pearson correlation coefficient |

**Time Window Analysis:**
- Same hour overlap (exact match)
- ±1 hour overlap (near match)
- Same day overlap

### 3. Forecasting Methodology

**7-Day Price Forecast Based on Historical Patterns**

```
For each hour in forecast period:
1. Identify similar historical conditions:
   - Same day of week
   - Same hour of day
   - Similar forecasted load level (±10% band)
   - Same month or adjacent months (seasonality)
   
2. Weight historical observations:
   - Recency weight: More recent data weighted higher
   - Load similarity weight: Closer load matches weighted higher
   - Day-type weight: Weekday/weekend matching
   
3. Calculate predicted price:
   - Weighted average of historical prices under similar conditions
   - Confidence interval based on historical variance
   
4. Flag high-probability peak hours:
   - Hours where predicted price exceeds 90th percentile
   - Hours where forecasted load exceeds 90th percentile
```

**Forecast Features:**
- Use `load_frcstd_7_day` for forward load estimates
- Historical lookback: 2 years (for seasonal patterns)
- Day-type classification: Weekday, Weekend, Holiday
- Temperature correlation (if available from external source)

---

## Data Model

### Database Schema (SQLite for local storage)

```sql
-- Hourly load data by zone
CREATE TABLE hourly_load (
    id INTEGER PRIMARY KEY,
    datetime_beginning_ept TIMESTAMP,
    zone VARCHAR(10),
    load_mw REAL,
    is_verified BOOLEAN,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(datetime_beginning_ept, zone)
);

-- Hourly LMP data by zone
CREATE TABLE hourly_lmp (
    id INTEGER PRIMARY KEY,
    datetime_beginning_ept TIMESTAMP,
    zone VARCHAR(10),
    pnode_id INTEGER,
    total_lmp_rt REAL,
    energy_lmp_rt REAL,
    congestion_lmp_rt REAL,
    marginal_loss_lmp_rt REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(datetime_beginning_ept, zone)
);

-- Monthly peak hours (calculated)
CREATE TABLE monthly_peaks (
    id INTEGER PRIMARY KEY,
    year_month VARCHAR(7),  -- YYYY-MM
    zone VARCHAR(10),
    peak_type VARCHAR(10),  -- 'load' or 'price'
    rank INTEGER,           -- 1-5
    datetime_ept TIMESTAMP,
    value REAL,             -- MW for load, $/MWh for price
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(year_month, zone, peak_type, rank)
);

-- Overlap analysis results
CREATE TABLE overlap_analysis (
    id INTEGER PRIMARY KEY,
    year_month VARCHAR(7),
    zone VARCHAR(10),
    exact_overlap_count INTEGER,
    overlap_rate REAL,
    avg_hour_proximity REAL,
    hourly_correlation REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(year_month, zone)
);

-- 7-day forecasts
CREATE TABLE price_forecast (
    id INTEGER PRIMARY KEY,
    forecast_date DATE,      -- Date forecast was generated
    target_datetime TIMESTAMP,
    zone VARCHAR(10),
    predicted_lmp REAL,
    confidence_lower REAL,
    confidence_upper REAL,
    predicted_load REAL,     -- From PJM forecast
    is_predicted_peak_price BOOLEAN,
    is_predicted_peak_load BOOLEAN,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(forecast_date, target_datetime, zone)
);

-- Load forecasts from PJM
CREATE TABLE load_forecast (
    id INTEGER PRIMARY KEY,
    forecast_datetime TIMESTAMP,  -- When forecast was made
    target_datetime TIMESTAMP,    -- Hour being forecasted
    zone VARCHAR(10),
    forecasted_load_mw REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(forecast_datetime, target_datetime, zone)
);
```

---

## Project Structure

```
pjm-peak-analysis/
├── config/
│   ├── __init__.py
│   ├── settings.py          # API keys, zones, thresholds
│   └── zones.py             # Zone definitions and pnode mappings
│
├── data/
│   ├── __init__.py
│   ├── api_client.py        # PJM Data Miner API wrapper
│   ├── database.py          # SQLite operations
│   └── cache.py             # Data caching logic
│
├── analysis/
│   ├── __init__.py
│   ├── peaks.py             # Peak hour identification
│   ├── overlap.py           # Overlap analysis
│   └── patterns.py          # Historical pattern analysis
│
├── forecast/
│   ├── __init__.py
│   ├── load_forecast.py     # Load forecast retrieval
│   ├── price_predictor.py   # Price prediction model
│   └── peak_predictor.py    # Peak hour prediction
│
├── reports/
│   ├── __init__.py
│   ├── markdown_report.py   # Markdown report generator
│   ├── templates/
│   │   └── daily_report.md  # Jinja2 template
│   └── charts.py            # Matplotlib/Plotly chart generation
│
├── dashboard/
│   ├── app.py               # Dash/Streamlit dashboard
│   ├── layouts.py           # Dashboard layout components
│   └── callbacks.py         # Interactive callbacks
│
├── outputs/
│   ├── reports/             # Generated markdown reports
│   ├── charts/              # Generated chart images
│   └── data/                # Exported data files
│
├── tests/
│   ├── test_api_client.py
│   ├── test_analysis.py
│   └── test_forecast.py
│
├── main.py                  # Daily execution script
├── requirements.txt
├── .env.example             # Environment variable template
└── README.md
```

---

## Report Specification

### Daily Markdown Report Structure

```markdown
# PJM Peak Analysis Report
**Generated:** {timestamp}
**Report Period:** {start_date} to {end_date}

## Executive Summary
- Zones analyzed: 19 + RTO aggregate
- Average load-price peak overlap rate: {avg_overlap}%
- Forecast confidence: {confidence_level}
- Key finding: {key_insight}

## Historical Peak Analysis (Rolling 12 Months)

### RTO-Wide Summary
| Month | Top Load Hour | Load (MW) | Top Price Hour | Price ($/MWh) | Overlap |
|-------|---------------|-----------|----------------|---------------|---------|
| ...   | ...           | ...       | ...            | ...           | ...     |

### Zone-by-Zone Analysis
[Expandable sections for each zone]

#### {ZONE_NAME}
**Peak Load Hours (Top 5)**
| Rank | Date/Time | Load (MW) |
|------|-----------|-----------|

**Peak Price Hours (Top 5)**
| Rank | Date/Time | LMP ($/MWh) |
|------|-----------|-------------|

**Overlap Analysis**
- Exact overlaps: X of 5
- Correlation coefficient: X.XX

### Hour-of-Day Distribution
[Heatmap showing when peaks typically occur]

### Seasonal Patterns
[Chart showing monthly variation in peak timing]

## 7-Day Forecast

### Predicted Peak Hours
| Date | Zone | Hour | Predicted Load (MW) | Predicted Price ($/MWh) | Peak Type | Confidence |
|------|------|------|---------------------|-------------------------|-----------|------------|

### High-Alert Hours
Hours where BOTH load and price peaks are predicted:
[List of flagged hours]

### Forecast Methodology Notes
- Historical lookback period: 2 years
- Similar condition matching criteria: [details]
- Model accuracy (backtested): {accuracy}%

## Demand Response Implications

### Optimal DR Dispatch Windows
Hours with highest combined load + price value:
[Ranked list]

### Capacity Value Hours
Hours most likely to coincide with system peaks:
[Analysis]

---
*Report generated by PJM Peak Analysis Tool v1.0*
```

---

## Dashboard Specification

### Technology Stack
- **Framework**: Dash (Plotly) or Streamlit
- **Charts**: Plotly for interactive visualizations
- **Styling**: Bootstrap components

### Dashboard Pages

#### 1. Overview Dashboard
- RTO-wide metrics cards (today's peak, forecast peak, overlap rate)
- 7-day forecast timeline
- Zone comparison heatmap
- Alerts panel for predicted peaks

#### 2. Historical Analysis
- Date range selector
- Zone multi-select dropdown
- Interactive charts:
  - Peak hours scatter plot (load vs price)
  - Monthly overlap trend line
  - Hour-of-day histogram
  - Seasonal heatmap (month × hour)

#### 3. Zone Deep Dive
- Single zone selector
- Detailed time series of load and price
- Peak hour annotations
- Correlation analysis panel
- Historical pattern matching display

#### 4. Forecast View
- 7-day hourly forecast table
- Confidence interval visualization
- Comparison: forecast vs. actual (when available)
- Model performance metrics

#### 5. Data Export
- Date range and zone selection
- Export formats: CSV, Excel, JSON
- Scheduled report configuration

### Dashboard Wireframe

```
┌─────────────────────────────────────────────────────────────────────┐
│  PJM Peak Analysis Dashboard                    [Zone ▼] [Date ▼]  │
├─────────────────────────────────────────────────────────────────────┤
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐              │
│  │ Today's  │ │ Forecast │ │ Overlap  │ │ Alerts   │              │
│  │ Peak Load│ │ Peak     │ │ Rate     │ │ (3)      │              │
│  │ 145 GW   │ │ 142 GW   │ │ 68%      │ │ ⚠️       │              │
│  └──────────┘ └──────────┘ └──────────┘ └──────────┘              │
├─────────────────────────────────────────────────────────────────────┤
│  7-Day Forecast                                                     │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │ [Interactive timeline chart showing predicted peaks]         │   │
│  │  🔴 High price  🔵 High load  🟣 Both                        │   │
│  └─────────────────────────────────────────────────────────────┘   │
├─────────────────────────────────────────────────────────────────────┤
│  Zone Comparison                    │  Peak Hour Distribution       │
│  ┌─────────────────────────────┐   │  ┌─────────────────────────┐  │
│  │ [Heatmap: zones × months]   │   │  │ [Histogram by hour]     │  │
│  │                             │   │  │                         │  │
│  └─────────────────────────────┘   │  └─────────────────────────┘  │
├─────────────────────────────────────────────────────────────────────┤
│  Alerts & Recommendations                                           │
│  • Tomorrow 4-6 PM: High probability of coincident peak (PECO)     │
│  • Thursday: System-wide load forecast exceeds 140 GW              │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Implementation Phases

### Phase 1: Data Infrastructure (Days 1-2)
- [ ] Set up project structure
- [ ] Implement PJM API client with authentication
- [ ] Create SQLite database and models
- [ ] Build data fetching and caching logic
- [ ] Test API connectivity for all required feeds

### Phase 2: Historical Analysis (Days 3-4)
- [ ] Implement peak hour identification algorithm
- [ ] Build overlap analysis calculations
- [ ] Create historical pattern analysis
- [ ] Backfill 12+ months of historical data
- [ ] Validate calculations against manual spot-checks

### Phase 3: Forecasting (Days 5-6)
- [ ] Implement load forecast retrieval
- [ ] Build price prediction model
- [ ] Create peak probability scoring
- [ ] Backtest forecast accuracy
- [ ] Tune model parameters

### Phase 4: Reporting (Days 7-8)
- [ ] Create markdown report template
- [ ] Build chart generation functions
- [ ] Implement report generator
- [ ] Add PDF export option (optional)
- [ ] Set up daily scheduling

### Phase 5: Dashboard (Days 9-10)
- [ ] Set up Dash/Streamlit application
- [ ] Build overview page
- [ ] Create historical analysis page
- [ ] Implement zone deep-dive
- [ ] Add forecast visualization
- [ ] Deploy dashboard (local or cloud)

### Phase 6: Testing & Refinement (Days 11-12)
- [ ] End-to-end testing
- [ ] Performance optimization
- [ ] Documentation
- [ ] Error handling and logging
- [ ] Deployment automation

---

## Configuration Template

```python
# config/settings.py

import os
from dotenv import load_dotenv

load_dotenv()

# PJM API Configuration
PJM_API_BASE_URL = "https://api.pjm.com/api/v1"
PJM_SUBSCRIPTION_KEY = os.getenv("PJM_SUBSCRIPTION_KEY")

# Analysis Parameters
PEAK_COUNT = 5  # Top N hours per month
HISTORICAL_MONTHS = 12  # Rolling lookback period
FORECAST_DAYS = 7  # Forward forecast period

# Forecast Model Parameters
FORECAST_LOOKBACK_YEARS = 2
LOAD_SIMILARITY_BAND = 0.10  # ±10% for similar load matching
RECENCY_DECAY = 0.95  # Weight decay for older observations

# Percentile Thresholds
PEAK_PRICE_PERCENTILE = 90
PEAK_LOAD_PERCENTILE = 90

# Output Configuration
REPORTS_DIR = "outputs/reports"
CHARTS_DIR = "outputs/charts"
DATA_DIR = "outputs/data"

# Database
DATABASE_PATH = "data/pjm_peaks.db"

# Dashboard
DASHBOARD_HOST = "0.0.0.0"
DASHBOARD_PORT = 8050
```

---

## Environment Variables

```bash
# .env.example

# PJM API Credentials
PJM_SUBSCRIPTION_KEY=your_subscription_key_here

# Optional: External data sources
WEATHER_API_KEY=your_weather_api_key  # For temperature correlation

# Dashboard settings
DASHBOARD_DEBUG=true
```

---

## Dependencies

```
# requirements.txt

# API & Data
requests>=2.28.0
pandas>=2.0.0
numpy>=1.24.0

# Database
sqlalchemy>=2.0.0

# Analysis
scipy>=1.10.0
scikit-learn>=1.2.0

# Visualization
plotly>=5.14.0
matplotlib>=3.7.0

# Dashboard
dash>=2.10.0
dash-bootstrap-components>=1.4.0

# Reporting
jinja2>=3.1.0
markdown>=3.4.0

# Utilities
python-dotenv>=1.0.0
schedule>=1.2.0
loguru>=0.7.0

# Development
pytest>=7.3.0
black>=23.3.0
```

---

## API Usage Examples

### Fetching Hourly Load Data

```python
import requests
from datetime import datetime, timedelta

def fetch_hourly_load(zone: str, start_date: str, end_date: str) -> dict:
    """
    Fetch hourly metered load for a specific zone.
    
    Args:
        zone: PJM zone code (e.g., 'PECO', 'AEP')
        start_date: Start date in 'YYYY-MM-DD' format
        end_date: End date in 'YYYY-MM-DD' format
    
    Returns:
        JSON response with hourly load data
    """
    url = f"{PJM_API_BASE_URL}/hrl_load_metered"
    
    headers = {
        "Ocp-Apim-Subscription-Key": PJM_SUBSCRIPTION_KEY
    }
    
    params = {
        "startRow": 1,
        "rowCount": 50000,
        "datetime_beginning_ept": f"{start_date}to{end_date}",
        "area": zone
    }
    
    response = requests.get(url, headers=headers, params=params)
    response.raise_for_status()
    
    return response.json()
```

### Fetching Hourly LMP Data

```python
def fetch_hourly_lmp(pnode_id: int, start_date: str, end_date: str) -> dict:
    """
    Fetch real-time hourly LMPs for a pricing node.
    
    Args:
        pnode_id: Pricing node ID
        start_date: Start date in 'YYYY-MM-DD' format
        end_date: End date in 'YYYY-MM-DD' format
    
    Returns:
        JSON response with hourly LMP data
    """
    url = f"{PJM_API_BASE_URL}/rt_hrl_lmps"
    
    headers = {
        "Ocp-Apim-Subscription-Key": PJM_SUBSCRIPTION_KEY
    }
    
    params = {
        "startRow": 1,
        "rowCount": 50000,
        "datetime_beginning_ept": f"{start_date}to{end_date}",
        "pnode_id": pnode_id
    }
    
    response = requests.get(url, headers=headers, params=params)
    response.raise_for_status()
    
    return response.json()
```

---

## Notes and Considerations

### Data Quality
- `hrl_load_metered` data can be adjusted up to 90 days after the fact
- Always check the `is_verified` flag when available
- LMP data is generally stable after posting but can be corrected in settlements

### Peak Definition Nuances
- PJM's actual capacity cost allocation uses 5CP (5 Coincident Peak) methodology
- Our top-5 monthly peaks are similar but not identical to 5CP
- Consider adding 5CP-specific analysis as an enhancement

### Timezone Handling
- PJM data uses Eastern Prevailing Time (EPT)
- Be careful with DST transitions (March/November)
- Store timestamps with timezone awareness

### Forecast Accuracy Expectations
- Price forecasting is inherently uncertain
- Target: 70-80% accuracy for identifying peak vs. non-peak hours
- Provide confidence intervals, not point estimates

### Scalability
- 19 zones × 12 months × 8760 hours = substantial data volume
- Use incremental updates rather than full refreshes
- Consider data partitioning by year/month
