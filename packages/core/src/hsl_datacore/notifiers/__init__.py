# src/hsl_datacore/notifiers/__init__.py
"""
Notifiers deliver `hsl-datacore run` reports (failures by default) to people.

Plugins in the `hsl_datacore.notifiers` entry-point group, keyed by the `type` of a
client.yml `notifications` entry. Channel options are the entry's extra keys,
validated by the notifier's `Config`; credentials come from its `secret`.
"""
from __future__ import annotations

from typing import ClassVar, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic.alias_generators import to_camel

from hsl_datacore.clients.config import NotificationConfig
from hsl_datacore.registry import NOTIFIERS_GROUP, plugin_class
from hsl_datacore.secrets import SecretsProvider


class NotifyError(RuntimeError):
    """A report couldn't be delivered. Messages never contain secret values."""


class NotifierConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel, populate_by_name=True)


@runtime_checkable
class Notifier(Protocol):
    name: str
    Config: ClassVar[type[NotifierConfig]]
    requires_secret: ClassVar[bool]

    def __init__(self, notification: NotificationConfig, secrets: SecretsProvider | None): ...

    def send(self, subject: str, body: str) -> None: ...


def notifier_for(notification: NotificationConfig, secrets: SecretsProvider | None) -> Notifier:
    notifier = plugin_class(NOTIFIERS_GROUP, notification.type)(notification, secrets)
    if not isinstance(notifier, Notifier):
        raise TypeError(f"Notifier plugin '{notification.type}' does not implement the Notifier protocol")
    return notifier


def notification_config_errors(notification: NotificationConfig) -> list[str]:
    """Problems with a notifications entry, without sending anything (used by `validate`)."""
    try:
        cls = plugin_class(NOTIFIERS_GROUP, notification.type)
    except ValueError as e:
        return [str(e)]
    errors = []
    if cls.requires_secret and not notification.secret:
        errors.append("secret: required for this notification type")
    try:
        cls.Config.model_validate(notification.model_extra or {})
    except ValidationError as e:
        errors.extend(
            f"{'/'.join(map(str, err['loc'])) or '<root>'}: {err['msg'].removeprefix('Value error, ')}"
            for err in e.errors()
        )
    return errors
