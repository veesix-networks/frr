#!/usr/bin/env python
# SPDX-License-Identifier: ISC
#
# Copyright (c) 2026 The osvbng Authors
#
"""
Test that the nbr-state-change notifications of ospfd and ospf6d reach mgmtd's
front-end clients: for each way a neighbor is lost, to several clients at once,
with the VRF of the neighbor, and again after mgmtd was restarted.
"""

import signal

import pytest
from lib import topotest
from lib.mgmt_notif import Listeners
from lib.topogen import Topogen

pytestmark = [pytest.mark.ospfd, pytest.mark.ospf6d, pytest.mark.mgmtd]

NOTIF = "frr-ospf-notif:nbr-state-change"
LINKS = [("r1-eth0", "default"), ("r1-eth1", "default"), ("r1-eth2", "red")]
SHOW = {
    "ospfv2": "show ip ospf vrf all neighbor",
    "ospfv3": "show ipv6 ospf6 vrf all neighbor",
}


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
    "Every test starts with every neighbor in Full"
    if tgen.routers_have_failure():
        pytest.skip(tgen.errors)
    expect_full(tgen)


def expect_full(tgen):
    for router in tgen.routers().values():
        for command in SHOW.values():

            def _full():
                return router.vtysh_cmd(command).count("Full/")

            _, result = topotest.run_and_expect(_full, len(LINKS), count=20, wait=3)
            assert result == len(LINKS), router.vtysh_cmd(command)


def states(notifs, version, ifname):
    return [
        n["state"] for n in notifs if n["version"] == version and n["interface"] == ifname
    ]


def check_lost(notifs, version, ifname, vrf):
    assert states(notifs, version, ifname) == ["down"], notifs
    lost = [n for n in notifs if n["version"] == version and n["interface"] == ifname][0]
    assert lost["vrf"] == vrf
    assert lost["area-id"] == "0.0.0.0"
    assert lost["neighbor-router-id"] == "10.255.0.2"
    if version == "ospfv2":
        assert lost["neighbor-ip-addr"] == "10.0.{}.2".format(int(ifname[-1]) + 1)
    else:
        assert lost["neighbor-ip-addr"].startswith("fe80::")


@pytest.mark.parametrize(
    "ifname,vrf", LINKS, ids=["point-to-point", "broadcast", "vrf"]
)
def test_link_down(tgen, ifname, vrf):
    r1 = tgen.gears["r1"]
    listeners = Listeners(r1, NOTIF, 2)
    r1.net.cmd_raises("ip link set {} down".format(ifname))
    try:
        notifs = listeners.notifications()
    finally:
        r1.net.cmd_raises("ip link set {} up".format(ifname))
    for version in SHOW:
        check_lost(notifs, version, ifname, vrf)


@pytest.mark.parametrize(
    "version,command",
    [("ospfv2", "clear ip ospf neighbor"), ("ospfv3", "clear ipv6 ospf6 interface")],
    ids=["ospfd", "ospf6d"],
)
def test_cleared(tgen, version, command):
    "The neighbors go down and come back to Full"
    r1 = tgen.gears["r1"]
    listeners = Listeners(r1, NOTIF, 0)
    r1.vtysh_cmd(command)
    expect_full(tgen)
    notifs = listeners.notifications(timeout=1)
    for ifname, vrf in LINKS:
        if vrf != "default":
            continue
        got = states(notifs, version, ifname)
        assert got and got[0] in ("down", "init") and got[-1] == "full", notifs


@pytest.mark.parametrize(
    "version,daemon", [("ospfv2", "ospfd"), ("ospfv3", "ospf6d")], ids=["ospfd", "ospf6d"]
)
def test_peer_silent(tgen, version, daemon):
    "The peer stops without a word and the dead interval runs out"
    r1, r2 = tgen.gears["r1"], tgen.gears["r2"]
    listeners = Listeners(r1, NOTIF, len(LINKS))
    pid = int(r2.net.cmd_raises("cat /var/run/frr/{}.pid".format(daemon)))
    r2.net.cmd_raises("kill -{} {}".format(int(signal.SIGSTOP), pid))
    try:
        notifs = listeners.notifications()
    finally:
        r2.net.cmd_raises("kill -{} {}".format(int(signal.SIGCONT), pid))
    for ifname, vrf in LINKS:
        check_lost(notifs, version, ifname, vrf)


@pytest.mark.parametrize(
    "version,removed,restored",
    [
        ("ospfv2", "no ip ospf area 0.0.0.0", "ip ospf area 0.0.0.0"),
        ("ospfv3", "no ipv6 ospf6 area 0.0.0.0", "ipv6 ospf6 area 0.0.0.0"),
    ],
    ids=["ospfd", "ospf6d"],
)
def test_interface_unconfigured(tgen, version, removed, restored):
    r1 = tgen.gears["r1"]
    config = "configure terminal\ninterface r1-eth0\n{}\n"
    listeners = Listeners(r1, NOTIF, 1)
    r1.vtysh_multicmd(config.format(removed))
    try:
        check_lost(listeners.notifications(), version, "r1-eth0", "default")
    finally:
        r1.vtysh_multicmd(config.format(restored))


def test_mgmtd_restart(tgen):
    "The daemons connect to a new mgmtd and their notifications reach clients again"
    r1 = tgen.gears["r1"]
    r1.net.killRouterDaemons(["mgmtd"])
    # ospf6d resets its interfaces when the configuration it has is entered
    # again, and the neighbors lost by that would be taken for this test's.
    r1.net.skip_unified_vtysh = True
    r1.net.startRouterDaemons(["mgmtd"])
    r1.net.skip_unified_vtysh = False

    def _registered():
        output = r1.vtysh_cmd("show mgmt backend-adapter all")
        return all(name in output for name in ("ospfd", "ospf6d"))

    _, ok = topotest.run_and_expect(_registered, True, count=20, wait=3)
    assert ok, "the daemons did not connect to the new mgmtd"
    test_link_down(tgen, "r1-eth0", "default")
