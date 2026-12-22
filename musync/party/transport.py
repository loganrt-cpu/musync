"""Carries sealed party messages through an MQTT relay over TLS."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Callable

import paho.mqtt.client as mqtt


class MqttTransport:
    def __init__(
        self,
        broker: str,
        topic: str,
        on_message: Callable[[bytes], None],
        on_connected: Callable[[bool], None],
    ) -> None:
        host, _, port = broker.partition(":")
        self._topic = topic
        self._on_message = on_message
        self._on_connected = on_connected
        self._last: mqtt.MQTTMessageInfo | None = None
        self._asyncio = asyncio.get_running_loop()
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id="rlmo-" + secrets.token_hex(8)
        )
        self._client.tls_set()
        self._client.reconnect_delay_set(1, 15)
        self._client.on_connect = self._connected
        self._client.on_disconnect = self._disconnected
        self._client.on_message = self._message
        self._client.connect_async(host, int(port or 8883), keepalive=30)
        self._client.loop_start()

    def send(self, payload: bytes) -> None:
        if self._client.is_connected():
            self._last = self._client.publish(self._topic, payload, qos=1)

    async def close(self) -> None:
        if self._last:  # let the goodbye message get out
            try:
                await asyncio.to_thread(self._last.wait_for_publish, 1)
            except (RuntimeError, ValueError):
                pass
        self._client.disconnect()
        await asyncio.to_thread(self._client.loop_stop)

    # Called on paho's own thread.

    def _post(self, callback, *args) -> None:
        try:
            self._asyncio.call_soon_threadsafe(callback, *args)
        except RuntimeError:
            pass  # app is shutting down

    def _connected(self, client, _userdata, _flags, reason, _properties) -> None:
        if not reason.is_failure:
            client.subscribe(self._topic, qos=1)
        self._post(self._on_connected, not reason.is_failure)

    def _disconnected(self, *_args) -> None:
        self._post(self._on_connected, False)

    def _message(self, _client, _userdata, message) -> None:
        self._post(self._on_message, message.payload)
