# improved_code/geocoder_service.py
import logging
from typing import Optional, Tuple
from geopy.exc import GeocoderTimedOut, GeocoderUnavailable
from ratelimit import limits, sleep_and_retry

from app import config

logger = logging.getLogger(__name__)

class Geocoder:
    def __init__(self):
        """Initializes the geocoder based on the service specified in the config."""
        self.service_name = config.GEOCODING_SERVICE
        self.geolocator = None
        try:
            if self.service_name == "opencage":
                from opencage.geocoder import OpenCageGeocode
                if not config.OPENCAGE_API_KEY:
                    raise ValueError("OPENCAGE_API_KEY is not set for the 'opencage' service.")
                self.geolocator = OpenCageGeocode(config.OPENCAGE_API_KEY)

            elif self.service_name in ["nominatim", "nominatim-local"]:
                from geopy.geocoders import Nominatim
                if self.service_name == "nominatim-local":
                    if not config.NOMINATIM_URL:
                        raise ValueError("NOMINATIM_URL is not set for the 'nominatim-local' service.")
                    self.geolocator = Nominatim(
                        domain=config.NOMINATIM_URL.replace('http://', '').replace('https://', ''),
                        scheme='http'
                    )
                else:
                    self.geolocator = Nominatim(user_agent="ev_drive_analysis_app")
            else:
                raise ValueError(f"Unsupported geocoding service specified: {self.service_name}")

            logger.info(f"Geocoder initialized successfully with service: {self.service_name}")

        except (ImportError, ValueError) as e:
            logger.error(f"Failed to initialize geocoder: {e}", exc_info=True)
            # The application can't run without a geocoder, so we re-raise the exception.
            raise

    @sleep_and_retry
    @limits(calls=1, period=1.1) # General rate limit to be safe
    def _reverse_geocode_single(self, lat: float, lon: float) -> Optional[any]:
        """Internal method to perform a single, rate-limited reverse geocode request."""
        try:
            if not self.geolocator:
                raise RuntimeError("Geolocator is not initialized.")

            if self.service_name == "opencage":
                return self.geolocator.reverse_geocode(lat, lon, limit=1)
            else: # For Nominatim and other geopy-compatible services
                return self.geolocator.reverse(f"{lat},{lon}", timeout=10)

        except (GeocoderTimedOut, GeocoderUnavailable) as e:
            logger.warning(f"Geocoding service timed out or is unavailable for ({lat}, {lon}): {e}. Retrying...")
            raise # Re-raise to be caught by @sleep_and_retry
        except Exception as e:
            logger.error(f"An unexpected geocoding error occurred for ({lat}, {lon}): {e}", exc_info=True)
            return None

    def get_location_info(self, lat: float, lon: float) -> Tuple[str, str]:
        """
        Gets a clean, formatted address and a location name for a given lat/lon.
        Handles all exceptions and returns fallback strings.
        """
        if lat is None or lon is None:
            return "Invalid Coordinates", "Unknown"

        try:
            result = self._reverse_geocode_single(lat, lon)
            if not result:
                return "Geocoding Failed", "Unknown"

            # --- PARSING LOGIC ---
            if self.service_name == "opencage":
                address = result[0].get('formatted', 'Unknown Address')
                components = result[0].get('components', {})
                city = components.get('city') or components.get('town') or components.get('village')
                location_name = city or components.get('suburb') or "Unknown Area"
                return address, location_name

            elif self.service_name in ["nominatim", "nominatim-local"]:
                raw_address = result.raw.get('address', {})
                road = raw_address.get('road', '')
                house_number = raw_address.get('house_number', '')
                city = raw_address.get('city') or raw_address.get('town') or raw_address.get('village')
                suburb = raw_address.get('suburb')

                location_name = city or suburb or "Unknown Area"
                street_part = f"{road} {house_number}".strip()
                formatted_address = f"{street_part}, {location_name}" if street_part else location_name
                return formatted_address, location_name

        except (AttributeError, IndexError, KeyError, TypeError) as e:
            logger.error(f"Failed to parse geocoding response for ({lat}, {lon}): {e}", exc_info=True)
            return "Response Parsing Failed", "Unknown"

        return "Geocoding Failed", "Unknown"