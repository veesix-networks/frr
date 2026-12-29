# SPDX-License-Identifier: ISC
#
# Copyright (c) 2026 The osvbng Authors
#
"""
Front-end clients of mgmtd that collect a YANG notification.
"""

import json
import os
import subprocess
import time

from lib import topotest

FE_CLIENT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "fe_client.py")


class Listeners:
    """
    Several clients of one router that each collect the next `count`
    notifications named `notif`, e.g., "frr-isisd:adjacency-state-change", or
    every one until they are stopped when `count` is 0.
    """

    def __init__(self, router, notif, count, clients=2):
        self.notif = notif
        self.count = count
        self.procs = [
            router.net.popen(
                [FE_CLIENT, "--listen", "/" + notif, "--notify-count", str(count)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
            )
            for _ in range(clients)
        ]

        def _sessions():
            output = router.vtysh_cmd("show mgmt frontend-adapter all")
            return output.count("Session-Id:") >= clients

        _, ok = topotest.run_and_expect(_sessions, True, count=20, wait=3)
        if not ok:
            for proc in self.procs:
                proc.kill()
            assert ok, "the clients have no session: {}".format(
                [(proc.returncode, proc.communicate()[0]) for proc in self.procs]
            )
        topotest.sleep(1, "for the clients to have sent their selectors")

    def notifications(self, timeout=20):
        """
        What the clients received when they have their `count` or at the
        timeout, which has to be the same for each. With a `count` of 0 the
        clients are stopped at the timeout, not at one instant, so what they
        all had by then is compared and returned.
        """
        end = time.time() + timeout
        while time.time() < end and any(p.poll() is None for p in self.procs):
            time.sleep(0.1)
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()

        results = []
        for proc in self.procs:
            output, _ = proc.communicate()
            lines = [l for l in output.splitlines() if l.startswith("{")]
            results.append([json.loads(l)[self.notif] for l in lines])
        if not self.count:
            shortest = min(len(r) for r in results)
            results = [r[:shortest] for r in results]
        assert all(r == results[0] for r in results), results
        return results[0]
