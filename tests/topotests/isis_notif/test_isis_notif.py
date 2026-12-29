#!/usr/bin/env python
# SPDX-License-Identifier: ISC
#
# Copyright (c) 2026 The osvbng Authors
#
"""
Test that isisd's adjacency-state-change notification reaches mgmtd's front-end
clients: for each way an adjacency is lost, to several clients at once, with the
VRF of the adjacency, and again after mgmtd was restarted.
"""

import signal

import pytest
from lib import topotest
from lib.mgmt_notif import Listeners
from lib.topogen import Topogen

pytestmark = [pytest.mark.isisd, pytest.mark.mgmtd]

NOTIF = "frr-isisd:adjacency-state-change"


@pytest.fixture(scope="module")
def tgen(request):
    "Two routers with a point-to-point, a broadcast and a VRF adjacency"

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
    "Every test starts with the three adjacencies up"
    if tgen.routers_have_failure():
        pytest.skip(tgen.errors)
    expect_adjacencies(tgen.gears["r1"], 3)


def expect_adjacencies(router, count):
    def _up():
        output = router.vtysh_cmd("show isis vrf all neighbor")
        return sum(1 for line in output.splitlines() if " Up " in line)

    _, result = topotest.run_and_expect(_up, count, count=20, wait=3)
    assert result == count, "{} adjacencies up, not {}".format(result, count)


def check_lost(notifs, ifname, vrf):
    lost = [n for n in notifs if n["interface-name"] == ifname]
    assert len(lost) == 1, notifs
    assert lost[0]["state"] == "down"
    assert lost[0]["routing-instance"] == vrf
    assert lost[0]["neighbor-system-id"] == "0000.0000.0002"


@pytest.mark.parametrize(
    "ifname,vrf",
    [("r1-eth0", "default"), ("r1-eth1", "default"), ("r1-eth2", "red")],
    ids=["point-to-point", "broadcast", "vrf"],
)
def test_link_down(tgen, ifname, vrf):
    r1 = tgen.gears["r1"]
    listeners = Listeners(r1, NOTIF, 1)
    r1.net.cmd_raises("ip link set {} down".format(ifname))
    try:
        check_lost(listeners.notifications(), ifname, vrf)
    finally:
        r1.net.cmd_raises("ip link set {} up".format(ifname))


def test_neighbor_cleared(tgen):
    "Both core adjacencies go down and come back"
    r1 = tgen.gears["r1"]
    listeners = Listeners(r1, NOTIF, 6)
    r1.vtysh_cmd("clear isis neighbor")
    notifs = listeners.notifications()
    for ifname in ("r1-eth0", "r1-eth1"):
        states = [n["state"] for n in notifs if n["interface-name"] == ifname]
        assert states == ["down", "init", "up"], notifs


def test_peer_silent(tgen):
    "The peer stops without a word and the holding time runs out"
    r1, r2 = tgen.gears["r1"], tgen.gears["r2"]
    listeners = Listeners(r1, NOTIF, 3)
    pid = int(r2.net.cmd_raises("cat /var/run/frr/isisd.pid"))
    r2.net.cmd_raises("kill -{} {}".format(int(signal.SIGSTOP), pid))
    try:
        notifs = listeners.notifications()
    finally:
        r2.net.cmd_raises("kill -{} {}".format(int(signal.SIGCONT), pid))
    check_lost(notifs, "r1-eth0", "default")
    check_lost(notifs, "r1-eth1", "default")
    check_lost(notifs, "r1-eth2", "red")


def test_mgmtd_restart(tgen):
    "isisd connects to a new mgmtd and its notifications reach clients again"
    r1 = tgen.gears["r1"]
    r1.net.killRouterDaemons(["mgmtd"])
    r1.net.startRouterDaemons(["mgmtd"])

    def _registered():
        return "isisd" in r1.vtysh_cmd("show mgmt backend-adapter all")

    _, ok = topotest.run_and_expect(_registered, True, count=20, wait=3)
    assert ok, "isisd did not connect to the new mgmtd"
    listeners = Listeners(r1, NOTIF, 1)
    r1.net.cmd_raises("ip link set r1-eth0 down")
    try:
        check_lost(listeners.notifications(), "r1-eth0", "default")
    finally:
        r1.net.cmd_raises("ip link set r1-eth0 up")
