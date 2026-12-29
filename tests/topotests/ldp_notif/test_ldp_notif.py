#!/usr/bin/env python
# SPDX-License-Identifier: ISC
#
# Copyright (c) 2026 The osvbng Authors
#
"""
Test that ldpd's nbr-state-change notification reaches mgmtd's front-end
clients: for each way a session is lost, to several clients at once, and again
after mgmtd was restarted.
"""

import json

import pytest
from lib import topotest
from lib.mgmt_notif import Listeners
from lib.topogen import Topogen

pytestmark = [pytest.mark.ldpd, pytest.mark.staticd, pytest.mark.mgmtd]

NOTIF = "frr-ldp-notif:nbr-state-change"
R2, R3 = "10.255.0.2", "10.255.0.3"


@pytest.fixture(scope="module")
def tgen(request):
    "r1 has a session with r2 and one with r3, each over a link of its own"

    topodef = {"s1": ("r1", "r2"), "s2": ("r1", "r3")}
    tgen = Topogen(topodef, request.module.__name__)
    if not tgen.hasmpls:
        pytest.skip("MPLS not supported by the kernel")
    tgen.start_topology()

    for router in tgen.routers().values():
        router.load_frr_config()

    tgen.start_router()
    yield tgen
    tgen.stop_topology()


@pytest.fixture(autouse=True)
def converged(tgen):
    "Every test starts with both sessions operational"
    if tgen.routers_have_failure():
        pytest.skip(tgen.errors)
    expect_operational(tgen)


def expect_operational(tgen):
    r1 = tgen.gears["r1"]

    def _operational():
        output = json.loads(r1.vtysh_cmd("show mpls ldp neighbor json"))
        return sorted(
            n["neighborId"] for n in output.get("neighbors", []) if n["state"] == "OPERATIONAL"
        )

    _, result = topotest.run_and_expect(_operational, [R2, R3], count=30, wait=3)
    assert result == [R2, R3], r1.vtysh_cmd("show mpls ldp neighbor")


def states(notifs, lsr_id):
    return [n["state"] for n in notifs if n["lsr-id"] == lsr_id]


def check_lost(notifs, lsr_id):
    assert notifs == [
        {"lsr-id": lsr_id, "remote-address": lsr_id, "state": "non-existent"}
    ]


def test_link_down(tgen):
    r1 = tgen.gears["r1"]
    listeners = Listeners(r1, NOTIF, 1)
    r1.net.cmd_raises("ip link set r1-eth0 down")
    try:
        check_lost(listeners.notifications(), R2)
    finally:
        r1.net.cmd_raises("ip link set r1-eth0 up")


def test_peer_silent(tgen):
    "The peer is cut off behind the switch and the hello hold time runs out"
    r1, r3 = tgen.gears["r1"], tgen.gears["r3"]
    listeners = Listeners(r1, NOTIF, 1)
    r3.net.cmd_raises("ip link set r3-eth0 down")
    try:
        check_lost(listeners.notifications(), R3)
    finally:
        r3.net.cmd_raises("ip link set r3-eth0 up")


def test_cleared(tgen):
    "The session goes down and comes back"
    r1 = tgen.gears["r1"]
    listeners = Listeners(r1, NOTIF, 0)
    r1.vtysh_cmd("clear mpls ldp neighbor {}".format(R2))
    topotest.sleep(1, "for the session to be closed")
    expect_operational(tgen)
    got = states(listeners.notifications(timeout=1), R2)
    assert got[0] == "non-existent" and got[-1] == "operational", got


def test_interface_unconfigured(tgen):
    r1 = tgen.gears["r1"]
    config = "configure terminal\nmpls ldp\naddress-family ipv4\n{}interface r1-eth0\n"
    listeners = Listeners(r1, NOTIF, 1)
    r1.vtysh_multicmd(config.format("no "))
    try:
        check_lost(listeners.notifications(), R2)
    finally:
        r1.vtysh_multicmd(config.format(""))


def test_mgmtd_restart(tgen):
    "ldpd connects to a new mgmtd and its notifications reach clients again"
    r1 = tgen.gears["r1"]
    r1.net.killRouterDaemons(["mgmtd"])
    r1.net.startRouterDaemons(["mgmtd"])

    def _registered():
        return "ldpd" in r1.vtysh_cmd("show mgmt backend-adapter all")

    _, ok = topotest.run_and_expect(_registered, True, count=20, wait=3)
    assert ok, "ldpd did not connect to the new mgmtd"
    test_link_down(tgen)
