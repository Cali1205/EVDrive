# improved_code/config.py
import os
from pathlib import Path

from dotenv import load_dotenv


# Load environment variables from a local .env file in the repository root.
# This keeps local debugging stable even when scripts are executed from another
# current working directory.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_ENV_FILE = _REPO_ROOT / ".env"
if _ENV_FILE.exists():
    load_dotenv(dotenv_path=_ENV_FILE)
else:
    load_dotenv()

# --- InfluxDB Configuration ---
INFLUXDB_URL = os.getenv("INFLUXDB_URL")
INFLUXDB_TOKEN = os.getenv("INFLUXDB_TOKEN")
INFLUXDB_ORG = os.getenv("INFLUXDB_ORG")
INFLUXDB_BUCKET = os.getenv("INFLUXDB_BUCKET")

# --- Database Configuration ---
DATABASE_NAME = "ev_drives.db"

# --- Geocoding Configuration ---
GEOCODING_SERVICE = os.getenv("GEOCODING_SERVICE", "nominatim")
OPENCAGE_API_KEY = os.getenv("OPENCAGE_API_KEY")
NOMINATIM_URL = os.getenv("NOMINATIM_URL")

# --- Application-specific Constants ---
_home_location_str = os.getenv("HOME_LOCATION", "0.0,0.0")
HOME_LOCATION = tuple(map(float, _home_location_str.split(',')))
HOME_RADIUS_KM = float(os.getenv("HOME_RADIUS_KM", "0.5"))
VEHICLE_BATTERY_CAPACITY_KWH = float(os.getenv("VEHICLE_BATTERY_CAPACITY_KWH", "82.0"))

# --- Logging Configuration ---
LOGGING_LEVEL = "INFO"
LOGGING_FORMAT = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
