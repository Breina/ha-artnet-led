"""Disabling a universe's output has to silence it, so that another controller can take over (#74)."""

import asyncio
import datetime
from unittest.mock import MagicMock, patch

import pytest

from custom_components.dmx.io.dmx_io import DmxUniverse
from custom_components.dmx.server import PortAddress
from custom_components.dmx.server.artnet_server import ArtNetServer, ManualNode, Node

MODULE = "custom_components.dmx.server.artnet_server"
ADDRESS = PortAddress(0, 0, 0)
NODE_IP = "192.0.2.3"
REFRESH_MS = 5


@pytest.fixture
def sendto():
    with patch(f"{MODULE}.socket") as socket_class:
        yield socket_class.return_value.__enter__.return_value.sendto


@pytest.fixture
async def server(sendto):
    tasks = []

    def create_background_task(coro, _name):
        tasks.append(asyncio.ensure_future(coro))
        return tasks[-1]

    hass = MagicMock()
    hass.async_create_background_task = create_background_task
    with patch(f"{MODULE}.get_private_ip", return_value="192.0.2.2"):
        server = ArtNetServer(hass, retransmit_time_ms=REFRESH_MS)
    server.startup_time = datetime.datetime.now() - datetime.timedelta(seconds=60)
    server.add_port(ADDRESS)
    yield server
    for task in tasks:
        task.cancel()


@pytest.fixture
def universe(server):
    return DmxUniverse(ADDRESS, server)


def discover_node(server):
    node = Node("node", bytes(map(int, NODE_IP.split("."))), 1, bytes(6), MagicMock())
    server.add_node_by_port_address(ADDRESS, node)
    return node


async def frames_sent(sendto):
    sendto.reset_mock()
    await asyncio.sleep(REFRESH_MS * 10 / 1000)
    return sendto.call_count


async def test_disabling_stops_the_refreshes(server, universe, sendto):
    discover_node(server)
    await universe.update_value(1, 255, send_immediately=True)
    assert await frames_sent(sendto) > 1

    universe.set_output_enabled(False)

    assert await frames_sent(sendto) == 0
    assert not server.own_port_addresses[ADDRESS].port.good_output_a.data_being_transmitted


async def test_disabling_stops_the_refreshes_to_a_manual_node(server, universe, sendto):
    server.add_manual_node(ManualNode(ADDRESS, NODE_IP))
    await universe.update_value(1, 255, send_immediately=True)
    assert await frames_sent(sendto) > 1

    universe.set_output_enabled(False)

    assert await frames_sent(sendto) == 0


async def test_node_that_returns_while_disabled_gets_nothing(server, universe, sendto):
    node = discover_node(server)
    await universe.update_value(1, 255, send_immediately=True)
    assert await frames_sent(sendto) > 1
    universe.set_output_enabled(False)

    server.remove_node_by_port_address(ADDRESS, node)
    discover_node(server)

    assert await frames_sent(sendto) == 0


async def test_enabling_resumes_with_the_latest_values(server, universe, sendto):
    discover_node(server)
    await universe.update_value(1, 255, send_immediately=True)
    universe.set_output_enabled(False)
    await universe.update_value(1, 100, send_immediately=True)
    assert await frames_sent(sendto) == 0

    universe.set_output_enabled(True)
    universe.send_universe_data()

    assert await frames_sent(sendto) > 1
    assert sendto.call_args.args[0][18] == 100
