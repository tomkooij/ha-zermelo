"""Instellen via de interface."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
import logging
from typing import Any

from aiohttp import DummyCookieJar
import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import dt as dt_util

from .api import (
    ZermeloAuthError,
    ZermeloClient,
    ZermeloError,
    ZermeloNotFoundError,
    ZermeloPermissionError,
    normalize_school,
)
from .const import (
    APPOINTMENT_TYPES,
    CONF_CREDENTIAL,
    CONF_OWN_CODE,
    CONF_SCHOOL,
    CONF_SHOW_CANCELLED,
    CONF_TYPES,
    CONF_USER,
    DOMAIN,
    ME,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_SCHOOL): TextSelector(),
        vol.Required(CONF_CREDENTIAL): PASSWORD,
        vol.Optional(CONF_USER): TextSelector(),
    }
)
REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_CREDENTIAL): PASSWORD})


class ZermeloConfigFlow(ConfigFlow, domain=DOMAIN):
    """Vraagt school en koppelcode."""

    def __init__(self) -> None:
        # Een koppelcode werkt maar één keer: bewaar het token voor een nieuwe poging
        # na een fout in een ander veld.
        self._tokens: dict[tuple[str, str], str] = {}

    async def _async_connect(
        self, school: str, credential: str, user: str
    ) -> tuple[dict[str, str], str, str]:
        """Test de gegevens; geeft (fouten, token, eigen gebruikerscode)."""
        credential = "".join(credential.split())
        client = ZermeloClient(
            async_create_clientsession(self.hass, cookie_jar=DummyCookieJar()), school
        )
        try:
            # Een koppelcode is 12 cijfers, een token bevat ook letters.
            if len(credential) == 12 and credential.isdigit():
                key = (school, credential)
                if key not in self._tokens:
                    self._tokens[key] = await client.exchange_code(credential)
                client.token = self._tokens[key]
            else:
                client.token = credential
            own_code = await client.own_code()
            if not own_code:
                return {"base": "cannot_connect"}, "", ""
        except ZermeloAuthError:
            return {CONF_CREDENTIAL: "invalid_auth"}, "", ""
        except ZermeloNotFoundError:
            return {"base": "unknown_school"}, "", ""
        except ZermeloPermissionError:
            return {"base": "no_permission"}, "", ""
        except ZermeloError as err:
            _LOGGER.debug("Verbinden mislukt: %s", err)
            return {"base": "cannot_connect"}, "", ""

        now = dt_util.utcnow()
        try:
            await client.appointments(user, now, now + timedelta(days=1))
        except (ZermeloPermissionError, ZermeloNotFoundError):
            return {"base": "no_permission"}, "", ""
        except ZermeloError as err:
            _LOGGER.debug("Rooster ophalen mislukt: %s", err)
            return {"base": "cannot_connect"}, "", ""
        return {}, client.token, own_code

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Eerste keer instellen."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user = user_input.get(CONF_USER, "").strip() or ME
            if (school := normalize_school(user_input[CONF_SCHOOL])) is None:
                errors[CONF_SCHOOL] = "invalid_school"
            else:
                errors, token, own_code = await self._async_connect(
                    school, user_input[CONF_CREDENTIAL], user
                )
                if not errors:
                    code = own_code if user == ME else user
                    await self.async_set_unique_id(f"{school}_{code}".lower())
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=f"Rooster {code}",
                        data={
                            CONF_SCHOOL: school,
                            CONF_TOKEN: token,
                            CONF_USER: user,
                            # bepaalt of titels de groep of de docent tonen
                            CONF_OWN_CODE: code,
                        },
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Het token werkt niet meer."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Vraag een nieuwe koppelcode."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            user = entry.data[CONF_USER]
            errors, token, own_code = await self._async_connect(
                entry.data[CONF_SCHOOL], user_input[CONF_CREDENTIAL], user
            )
            if not errors:
                code = own_code if user == ME else user
                await self.async_set_unique_id(
                    f"{entry.data[CONF_SCHOOL]}_{code}".lower()
                )
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: token}
                )
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=REAUTH_SCHEMA, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ZermeloOptionsFlow:
        """Opties."""
        return ZermeloOptionsFlow()


class ZermeloOptionsFlow(OptionsFlowWithReload):
    """Welke afspraken tellen mee."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Toon de opties."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SHOW_CANCELLED,
                        default=options.get(CONF_SHOW_CANCELLED, False),
                    ): BooleanSelector(),
                    vol.Required(
                        CONF_TYPES, default=options.get(CONF_TYPES, APPOINTMENT_TYPES)
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=APPOINTMENT_TYPES,
                            multiple=True,
                            translation_key="types",
                        )
                    ),
                }
            ),
        )
