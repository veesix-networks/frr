#!/usr/bin/env python
# SPDX-License-Identifier: ISC
#
# Copyright (c) 2026 The osvbng Authors
#
"""
Test that bfdd's session-state-change notification reaches mgmtd's front-end
clients: for each way a session is lost, to several clients at once, with the VRF
of the session, and again after mgmtd was restarted.
"""

import json
import signal

import pytest
from lib import topotest
from lib.mgmt_notif import Listeners
from lib.topogen import Topogen

pytestmark = [pytest.mark.bfdd, pytest.mark.staticd, pytest.mark.mgmtd]

NOTIF = "frr-bfdd:session-state-change"

# A configured session, one that a static route asked for and one in a VRF.
SESSIONS = [
    ("r1-eth0", "default", "10.0.1.2"),
    ("r1-eth1", "default", "10.0.2.2"),
    ("r1-eth2", "red", "10.0.3.2"),
]
IDS = ["configured", "static-route", "vrf"]


@pytest.fixture(scope="module")
def tgen(request):
    "Two routers with a session over each of three links"

    topodef = {"s1": ("r1", "r2"), "s2": ("r1", "r2"), "s3": ("r1", "r2")}
    tgen = Topogen(topodef, request.module.__name__)
    tgen.start_topology()

    for name, router in tgen.routers().items():
        router.net.cmd_raises("ip link add red type vrf table 100")
        router.net.cmd_raises("ip link set red up")
        router.net.cmd_raises("ip link set {}-eth2 master red".format(name))
        router.load_frr_config()

    tgen.start_router()
    yield tgen
    tgen.stop_topology()


@pytest.fixture(autouse=True)
def converged(tgen):
    "Every test starts with every session up"
    if tgen.routers_have_failure():
        pytest.skip(tgen.errors)
    expect_up(tgen)


def expect_up(tgen):
    for router in tgen.routers().values():

        def _up():
            peers = json.loads(router.vtysh_cmd("show bfd peers json"))
            return sum(1 for peer in peers if peer["status"] == "up")

        _, result = topotest.run_and_expect(_up, len(SESSIONS), count=20, wait=3)
        assert result == len(SESSIONS), router.vtysh_cmd("show bfd peers brief")


def of_session(notifs, vrf, peer):
    return [
        (n["state"], n["diagnostic"])
        for n in notifs
        if n["vrf"] == vrf and n["dest-addr"] == peer
    ]


@pytest.mark.parametrize("ifname,vrf,peer", SESSIONS, ids=IDS)
def test_link_down(tgen, ifname, vrf, peer):
    r1 = tgen.gears["r1"]
    listeners = Listeners(r1, NOTIF, 1)
    r1.net.cmd_raises("ip link set {} down".format(ifname))
    try:
        notifs = listeners.notifications()
    finally:
        r1.net.cmd_raises("ip link set {} up".format(ifname))
    got = of_session(notifs, vrf, peer)
    assert len(notifs) == 1 and [state for state, _ in got] == ["down"], notifs
    assert not notifs[0]["multi-hop"]


def test_peer_silent(tgen):
    "The peer stops without a word and the detection time runs out"
    r1, r2 = tgen.gears["r1"], tgen.gears["r2"]
    listeners = Listeners(r1, NOTIF, len(SESSIONS))
    pid = int(r2.net.cmd_raises("cat /var/run/frr/bfdd.pid"))
    r2.net.cmd_raises("kill -{} {}".format(int(signal.SIGSTOP), pid))
    try:
        notifs = listeners.notifications()
    finally:
        r2.net.cmd_raises("kill -{} {}".format(int(signal.SIGCONT), pid))
    for _, vrf, peer in SESSIONS:
        assert of_session(notifs, vrf, peer) == [("down", "control-expired")], notifs


@pytest.mark.parametrize("name,peer", [("r1", "10.0.1.2"), ("r2", "10.0.1.1")], ids=["local", "remote"])
def test_shutdown(tgen, name, peer):
    "Either end is administratively down, and the session comes back after"
    router = tgen.gears[name]
    config = "configure terminal\nbfd\npeer {} interface {}-eth0\n{}\n"
    listeners = Listeners(tgen.gears["r1"], NOTIF, 0)
    router.vtysh_multicmd(config.format(peer, name, "shutdown"))
    topotest.sleep(2, "for the session to go down")
    router.vtysh_multicmd(config.format(peer, name, "no shutdown"))
    expect_up(tgen)
    states = [s for s, _ in of_session(listeners.notifications(timeout=1), "default", "10.0.1.2")]
    assert states[0] == "admin-down" and states[-1] == "up", states


def test_last_client_leaves(tgen):
    "The route that asked for the session is removed, and the session with it"
    r1 = tgen.gears["r1"]
    config = "configure terminal\n{}ip route 10.9.0.0/24 10.0.2.2 bfd\n"
    listeners = Listeners(r1, NOTIF, 1)
    r1.vtysh_multicmd(config.format("no "))
    try:
        notifs = listeners.notifications()
    finally:
        r1.vtysh_multicmd(config.format(""))
    assert [s for s, _ in of_session(notifs, "default", "10.0.2.2")] == ["down"], notifs


def test_mgmtd_restart(tgen):
    "bfdd connects to a new mgmtd and its notifications reach clients again"
    r1 = tgen.gears["r1"]
    r1.net.killRouterDaemons(["mgmtd"])
    r1.net.startRouterDaemons(["mgmtd"])

    def _registered():
        return "bfdd" in r1.vtysh_cmd("show mgmt backend-adapter all")

    _, ok = topotest.run_and_expect(_registered, True, count=20, wait=3)
    assert ok, "bfdd did not connect to the new mgmtd"
    test_link_down(tgen, *SESSIONS[0])
