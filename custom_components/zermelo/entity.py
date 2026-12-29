"""Gedeelde basis voor de entiteiten."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_SCHOOL, DOMAIN
from .coordinator import ZermeloCoordinator


class ZermeloEntity(CoordinatorEntity[ZermeloCoordinator]):
    """Hoort bij het rooster van één gebruiker."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ZermeloCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Zermelo",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"https://{entry.data[CONF_SCHOOL]}.zportal.nl",
        )
