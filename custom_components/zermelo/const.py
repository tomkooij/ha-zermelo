"""Constanten voor de Zermelo-integratie."""

from datetime import timedelta

DOMAIN = "zermelo"

CONF_SCHOOL = "school"
CONF_CREDENTIAL = "credential"
CONF_USER = "user"
CONF_OWN_CODE = "own_code"
CONF_SHOW_CANCELLED = "show_cancelled"
CONF_TYPES = "types"

ME = "~me"

APPOINTMENT_TYPES = ["lesson", "exam", "activity", "choice", "talk", "other"]

SCAN_INTERVAL = timedelta(minutes=15)
TOKEN_CHECK_INTERVAL = timedelta(days=1)
# Ruim genoeg om over een vakantie van twee weken heen te kijken.
DAYS_AHEAD = 21
