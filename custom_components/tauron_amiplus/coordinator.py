"""Update coordinator for TAURON sensors."""
import datetime
import logging

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .connector import (TauronAmiplusConnector, TauronAmiplusRawData, TauronAmiplusServiceUnavailableError,
                        TauronAmiplusTooManyLoginsError)
from .const import (DEFAULT_UPDATE_INTERVAL, DOMAIN, RETRY_INTERVAL_BASE)
from .statistics import TauronAmiplusStatisticsUpdater

_LOGGER = logging.getLogger(__name__)


class TauronAmiplusUpdateCoordinator(DataUpdateCoordinator[TauronAmiplusRawData]):

    def __init__(
            self,
            hass: HomeAssistant,
            config_entry_id: str,
            username: str,
            password: str,
            meter_id: str,
            meter_name: str,
            show_generation: bool = False,
            show_12_months: bool = False,
            show_balanced: bool = False,
            show_balanced_year: bool = False,
            show_configurable: bool = False,
            show_configurable_date: datetime.date | None = None,
            store_statistics: bool = False,
    ):
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=DEFAULT_UPDATE_INTERVAL,
                         update_method=self.update_method)
        self.connector = TauronAmiplusConnector(username, password, meter_id, hass, config_entry_id, show_generation, show_12_months,
                                                show_balanced, show_balanced_year, show_configurable,
                                                show_configurable_date)
        self.meter_id = meter_id
        self.meter_name = meter_name
        self.show_generation = show_generation
        self.show_12_months = show_12_months
        self.show_balanced = show_balanced
        self.show_configurable = show_configurable
        self.show_configurable_date = show_configurable_date
        self.store_statistics = store_statistics
        self._failed_updates = 0

    async def _async_update_data(self) -> TauronAmiplusRawData:
        try:
            data = await super()._async_update_data()
        except ConfigEntryAuthFailed:
            raise
        except TauronAmiplusTooManyLoginsError:
            # Retrying sooner would only prolong the login lockout.
            self._failed_updates = 0
            self.update_interval = DEFAULT_UPDATE_INTERVAL
            raise
        except Exception as err:
            self._failed_updates += 1
            retry = RETRY_INTERVAL_BASE * 2 ** min(self._failed_updates - 1, 6)
            self.update_interval = min(retry, DEFAULT_UPDATE_INTERVAL)
            self.log(f"Update failed {self._failed_updates} time(s) in a row, next attempt in {self.update_interval}")
            if isinstance(err, TauronAmiplusServiceUnavailableError):
                # Expected condition: HA logs UpdateFailed once, without a traceback.
                raise UpdateFailed(str(err)) from err
            raise
        self._failed_updates = 0
        self.update_interval = DEFAULT_UPDATE_INTERVAL
        return data

    async def update_method(self) -> TauronAmiplusRawData:
        self.log("Starting data update")
        data = await self._update()
        self.log("Downloaded all data")
        if data is not None and self.store_statistics:
            self.log("Starting statistics update")
            try:
                await self.generate_statistics(data)
            except Exception:  # a statistics failure must not discard freshly downloaded sensor data
                _LOGGER.exception("[%s]: Failed to update statistics", self.meter_id)
            else:
                self.log("Updated all statistics")
        return data

    async def generate_statistics(self, data):
        statistics_updater = TauronAmiplusStatisticsUpdater(self.hass, self.connector, self.meter_id, self.meter_name,
                                                            self.show_generation, self.show_balanced)
        await statistics_updater.update_all(data)

    async def _update(self) -> TauronAmiplusRawData:
        return await self.connector.get_raw_data()

    def log(self, msg):
        _LOGGER.debug(f"[{self.meter_id}]: {msg}")
