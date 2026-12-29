#!/usr/bin/env python
# SPDX-License-Identifier: ISC
#
# Copyright (c) 2026 The osvbng Authors
#
"""
Test that bgpd's peer-state-change and end-of-rib notifications reach mgmtd's
front-end clients: for each way a session is lost, to several clients at once,
with the VRF of the peer, through connection collisions, and again after mgmtd
was restarted.
"""

import json
import signal

import pytest
from lib import topotest
from lib.mgmt_notif import Listeners
from lib.topogen import Topogen

pytestmark = [pytest.mark.bgpd, pytest.mark.mgmtd]

STATE = "frr-bgp-notif:peer-state-change"
EOR = "frr-bgp-notif:end-of-rib"

# A numbered peer, one configured by its interface and a dynamic one in a VRF.
PEERS = [
    ("r1-eth0", "default", {"remote-address": "10.0.1.2"}),
    ("r1-eth1", "default", {"interface": "r1-eth1"}),
    ("r1-eth2", "red", {"remote-address": "10.0.3.2"}),
]
IDS = ["numbered", "unnumbered", "vrf-dynamic"]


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
    "Every test starts with every session Established"
    if tgen.routers_have_failure():
        pytest.skip(tgen.errors)
    expect_established(tgen)


def expect_established(tgen):
    for router in tgen.routers().values():

        def _established():
            output = json.loads(router.vtysh_cmd("show bgp vrf all neighbors json"))
            return sum(
                1
                for vrf in output.values()
                for peer in vrf.values()
                if isinstance(peer, dict) and peer.get("bgpState") == "Established"
            )

        _, result = topotest.run_and_expect(_established, len(PEERS), count=20, wait=3)
        assert result == len(PEERS), router.vtysh_cmd("show bgp vrf all summary")


def of_peer(notifs, vrf, peer):
    return [
        n for n in notifs if n["vrf"] == vrf and all(n.get(k) == v for k, v in peer.items())
    ]


def states(notifs, vrf, peer):
    return [n["state"] for n in of_peer(notifs, vrf, peer)]


@pytest.mark.parametrize("ifname,vrf,peer", PEERS, ids=IDS)
def test_link_down(tgen, ifname, vrf, peer):
    r1 = tgen.gears["r1"]
    listeners = Listeners(r1, STATE, 1)
    r1.net.cmd_raises("ip link set {} down".format(ifname))
    try:
        notifs = listeners.notifications()
    finally:
        r1.net.cmd_raises("ip link set {} up".format(ifname))
    assert len(notifs) == 1 and states(notifs, vrf, peer) == ["idle"], notifs


def test_peer_silent(tgen):
    "The peer stops without a word and the hold time runs out"
    r1, r2 = tgen.gears["r1"], tgen.gears["r2"]
    listeners = Listeners(r1, STATE, 0)
    pid = int(r2.net.cmd_raises("cat /var/run/frr/bgpd.pid"))
    r2.net.cmd_raises("kill -{} {}".format(int(signal.SIGSTOP), pid))
    try:
        notifs = listeners.notifications(timeout=8)
    finally:
        r2.net.cmd_raises("kill -{} {}".format(int(signal.SIGCONT), pid))
    for _, vrf, peer in PEERS:
        assert states(notifs, vrf, peer)[:1] == ["idle"], notifs


def test_end_of_rib(tgen):
    "A new session announces the marker of each family, both ways"
    r1 = tgen.gears["r1"]
    listeners = Listeners(r1, EOR, 0)
    r1.vtysh_cmd("clear bgp 10.0.1.2")
    expect_established(tgen)
    topotest.sleep(3, "for the markers")
    got = sorted(
        (n["afi-safi-name"], n["direction"])
        for n in of_peer(listeners.notifications(timeout=1), *PEERS[0][1:])
    )
    assert got == [
        ("frr-routing:ipv4-unicast", "received"),
        ("frr-routing:ipv4-unicast", "sent"),
        ("frr-routing:ipv6-unicast", "received"),
        ("frr-routing:ipv6-unicast", "sent"),
    ]


def test_collision(tgen):
    """
    Both ends connect at once over a slow link, so that their connections cross
    and the one r1 opened is closed (RFC 4271, section 6.8). What is heard is the
    state of the peer and not a mix of the states of its two connections.
    """
    r1, r2 = tgen.gears["r1"], tgen.gears["r2"]
    rounds = 3
    for router in (r1, r2):
        router.net.cmd_raises(
            "tc qdisc add dev {}-eth0 root netem delay 300ms".format(router.name)
        )
    try:
        at_r1, at_r2 = Listeners(r1, STATE, 0), Listeners(r2, STATE, 0)
        for _ in range(rounds):
            r1.vtysh_cmd("clear bgp 10.0.1.2")
            r2.vtysh_cmd("clear bgp 10.0.1.1")
            topotest.sleep(1, "for the sessions to be closed")
            expect_established(tgen)
        heard_r1 = states(at_r1.notifications(timeout=1), "default", {"remote-address": "10.0.1.2"})
        heard_r2 = states(at_r2.notifications(timeout=1), "default", {"remote-address": "10.0.1.1"})
    finally:
        for router in (r1, r2):
            router.net.cmd_raises("tc qdisc del dev {}-eth0 root".format(router.name))

    # r1's own connection was closed and the one from r2 took its place
    assert ("idle", "established") in zip(heard_r1, heard_r1[1:]), heard_r1

    # r2's own connection was kept, and the FSM leads to each state in order
    before = {"openconfirm": "opensent", "established": "openconfirm"}
    for state, following in zip(heard_r2, heard_r2[1:]):
        assert before.get(following, state) == state, heard_r2
    assert heard_r2.count("established") >= rounds, heard_r2
    assert heard_r1[-1] == heard_r2[-1] == "established", (heard_r1, heard_r2)


def test_peer_removed(tgen):
    r1 = tgen.gears["r1"]
    config = "configure terminal\nrouter bgp 65001\n{}\n"
    listeners = Listeners(r1, STATE, 1)
    r1.vtysh_multicmd(config.format("no neighbor 10.0.1.2"))
    try:
        notifs = listeners.notifications()
    finally:
        r1.vtysh_multicmd(
            config.format(
                "neighbor 10.0.1.2 remote-as 65002\n"
                "neighbor 10.0.1.2 timers connect 1\n"
                "address-family ipv6 unicast\nneighbor 10.0.1.2 activate"
            )
        )
    assert states(notifs, *PEERS[0][1:]) == ["idle"], notifs


def test_mgmtd_restart(tgen):
    "bgpd connects to a new mgmtd and its notifications reach clients again"
    r1 = tgen.gears["r1"]
    r1.net.killRouterDaemons(["mgmtd"])
    r1.net.startRouterDaemons(["mgmtd"])

    def _registered():
        return "bgpd" in r1.vtysh_cmd("show mgmt backend-adapter all")

    _, ok = topotest.run_and_expect(_registered, True, count=20, wait=3)
    assert ok, "bgpd did not connect to the new mgmtd"
    test_link_down(tgen, *PEERS[0])
