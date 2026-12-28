import asyncio
import logging
import ssl

import aiomqtt

from qtoggleserver.conf import metadata
from qtoggleserver.core import events as core_events
from qtoggleserver.core.device import attrs as core_device_attrs
from qtoggleserver.lib.template_notifications import TemplateNotificationsHandler
from qtoggleserver.utils import json as json_utils
from qtoggleserver.utils import template as template_utils

from . import logger


class MQTTEventHandler(TemplateNotificationsHandler):
    DEFAULT_PORT = 1883
    DEFAULT_RECONNECT_INTERVAL = 5  # seconds
    DEFAULT_TOPIC = "{{device_attrs.name}}"
    DEFAULT_CLIENT_ID = "{{device_attrs.name}}"
    DEFAULT_QOS = 0

    DEFAULT_TEMPLATES = {
        "value-change": None,
        "port-update": None,
        "port-add": None,
        "port-remove": None,
        "device-update": None,
        "full-update": None,
        "slave-device-update": None,
        "slave-device-add": None,
        "slave-device-remove": None,
    }

    DISPLAY_NAME = "MQTT Publisher"
    DESCRIPTION = "Publishes events to an MQTT broker."
    PARAMS = {
        "server": {
            "min": 1,
            "display_name": "Server",
            "description": "The host name or the IP address of the MQTT broker.",
            "group": "Connection",
            "order": 10,
        },
        "port": {"min": 1, "max": 65535, "display_name": "Port", "group": "Connection", "order": 20},
        "username": {
            "display_name": "Username",
            "description": "A template that may use the attributes of this device.",
            "group": "Connection",
            "order": 30,
        },
        "password": {
            "display_name": "Password",
            "description": "A template that may use the attributes of this device.",
            "sensitive": True,
            "group": "Connection",
            "order": 40,
        },
        "client_id": {
            "display_name": "Client ID",
            "description": "A template that may use the attributes of this device.",
            "group": "Connection",
            "order": 50,
        },
        "reconnect_interval": {
            "min": 1,
            "unit": "s",
            "display_name": "Reconnect Interval",
            "description": "How long to wait before connecting again after an error.",
            "group": "Connection",
            "order": 60,
        },
        "client_logging": {
            "display_name": "Client Logging",
            "description": "Add the logs of the MQTT client to those of the server.",
            "group": "Connection",
            "order": 70,
        },
        "tls_enable": {"display_name": "Use TLS", "group": "TLS", "order": 100},
        "tls_verify": {
            "display_name": "Verify Certificate",
            "description": "Without it, the connection is encrypted, but the server could be a false one.",
            "group": "TLS",
            "order": 110,
        },
        "tls_ca": {
            "display_name": "CA File",
            "description": "The full path to a CA file, for certificates that are self-signed.",
            "group": "TLS",
            "order": 120,
        },
        "tls_cert": {
            "display_name": "Client Certificate File",
            "description": "The full path to a certificate, for servers that ask clients for one.",
            "group": "TLS",
            "order": 130,
        },
        "tls_key": {
            "display_name": "Client Key File",
            "description": "The full path to the key of the client certificate.",
            "group": "TLS",
            "order": 140,
        },
        "topic": {
            "min": 1,
            "display_name": "Topic",
            "description": "A template that may use the same fields as those of messages.",
            "group": "Messages",
            "order": 200,
        },
        "qos": {
            "choices": [
                {"value": 0, "display_name": "At Most Once"},
                {"value": 1, "display_name": "At Least Once"},
                {"value": 2, "display_name": "Exactly Once"},
            ],
            "display_name": "Quality of Service",
            "group": "Messages",
            "order": 210,
        },
        "template": {
            "type": "string",
            "display_name": "Template",
            "description": "The template of all messages. Without any template, messages hold the event as JSON.",
            "group": "Messages",
            "order": 220,
        },
        "templates": {
            "values": {"type": "string", "nullable": True},
            "description": (
                "The templates of messages, by event type. Ignored when there is a template for all messages."
            ),
            "group": "Messages",
            "order": 230,
        },
        "json_context_fields": {
            "display_name": "JSON Fields",
            "description": "The fields to keep in messages without a template. All of them, if left empty.",
            "group": "Messages",
            "order": 240,
        },
        "skip_startup": {"group": "Events", "order": 300},
        "filter": {"group": "Events", "order": 310},
    }

    logger = logger

    def __init__(
        self,
        *,
        server: str,
        port: int = DEFAULT_PORT,
        tls_enable: bool = False,
        tls_verify: bool = True,
        tls_ca: str | None = None,
        tls_cert: str | None = None,
        tls_key: str | None = None,
        username: str | None = None,
        password: str | None = None,
        client_id: str = DEFAULT_CLIENT_ID,
        reconnect_interval: int = DEFAULT_RECONNECT_INTERVAL,
        topic: str = DEFAULT_TOPIC,
        json_context_fields: list[str] | None = None,
        qos: int = DEFAULT_QOS,
        client_logging: bool = False,
        **kwargs,
    ) -> None:
        self.server: str = server
        self.port: int = port
        self.tls_enable: bool = tls_enable
        self.tls_verify: bool = tls_verify
        self.tls_ca: str | None = tls_ca
        self.tls_cert: str | None = tls_cert
        self.tls_key: str | None = tls_key
        self.username: str | None = username
        self.password: str | None = password
        self.client_id: str = client_id
        self.reconnect_interval: int = reconnect_interval
        self.topic: str = topic
        self.json_context_fields: set[str] | None = set(json_context_fields) if json_context_fields else None
        self.qos: int = qos
        self.client_logging: bool = client_logging

        self._mqtt_client: aiomqtt.Client | None = None
        self._client_task: asyncio.Task | None = None

        super().__init__(**kwargs)
        self._topic_template: template_utils.Template = template_utils.make(self.topic)
        self._username_template: template_utils.Template | None = None
        self._password_template: template_utils.Template | None = None
        self._client_id_template: template_utils.Template = template_utils.make(self.client_id)
        if self.username:
            self._username_template = template_utils.make(self.username)
        if self.password:
            self._password_template = template_utils.make(self.password)

        self.client_logger: logging.Logger = self.logger.getChild("client")
        if not self.client_logging:
            self.client_logger.setLevel(logging.CRITICAL)

        self._start_client_task()

    async def _client_loop(self) -> None:
        while True:
            try:
                if self.tls_enable:
                    tls_context = ssl.create_default_context(cafile=self.tls_ca)
                    if not self.tls_verify:
                        tls_context.check_hostname = False
                        tls_context.verify_mode = ssl.CERT_NONE
                    if self.tls_cert:
                        tls_context.load_cert_chain(self.tls_cert, self.tls_key)
                else:
                    tls_context = None

                template_context = {
                    "device_attrs": await core_device_attrs.to_json(),
                    "metadata": metadata.get_all(),
                }
                client_id = await self._client_id_template.render_async(template_context)
                username = None
                if self._username_template:
                    username = await self._username_template.render_async(template_context)
                password = None
                if self._password_template:
                    password = await self._password_template.render_async(template_context)
                async with aiomqtt.Client(
                    hostname=self.server,
                    port=self.port,
                    tls_context=tls_context,
                    username=username,
                    password=password,
                    identifier=client_id,
                    logger=self.client_logger,
                    timeout=self.reconnect_interval,
                ) as client:
                    self._mqtt_client = client
                    async for _ in client.messages:
                        # We don't really expect any message since we don't subscribe to any topic
                        await asyncio.sleep(1)
            except asyncio.CancelledError:
                self.debug("client task cancelled")
                self._mqtt_client = None
                break
            except Exception:
                self.error("MQTT client error; reconnecting in %s seconds", self.reconnect_interval, exc_info=True)
                self._mqtt_client = None
                await asyncio.sleep(self.reconnect_interval)

    def _start_client_task(self) -> None:
        self._client_task = asyncio.create_task(self._client_loop())

    async def _stop_client_task(self) -> None:
        self._client_task.cancel()
        try:
            await self._client_task
        except asyncio.CancelledError:
            pass
        self._client_task = None

    async def cleanup(self) -> None:
        if self._client_task:
            await self._stop_client_task()

    async def push_template_message(self, event: core_events.Event, context: dict) -> None:
        if not self._mqtt_client:
            self.warning("cannot publish message, client is not currently connected")
            return

        payload = await self.render(event.get_type(), context)
        if not payload:
            # If no template is specified, dump the context as JSON
            payload_context = self._prepare_payload_context(context)
            payload = json_utils.dumps(payload_context, extra_types=json_utils.ExtraTypes.ISO)

        topic = await self._topic_template.render_async(context)
        await self._mqtt_client.publish(topic, payload, self.qos)

        self.debug('message published to topic "%s"', topic)

    def _prepare_payload_context(self, context: dict) -> dict:
        context = context.copy()

        if self.json_context_fields is not None:
            for name in list(context):
                if name not in self.json_context_fields:
                    context.pop(name)

        # Remove references to objects
        context.pop("event", None)
        context.pop("port", None)
        context.pop("device", None)
        context.pop("slave", None)
        context.pop("peripheral", None)

        return context
