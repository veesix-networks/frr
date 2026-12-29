// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * bgpd's YANG notifications.
 */

#include <zebra.h>

#include "linklist.h"
#include "northbound.h"
#include "sockunion.h"
#include "vrf.h"
#include "yang_wrappers.h"

#include "bgpd/bgpd.h"
#include "bgpd/bgp_nb_notifications.h"

/* clang-format off */
const struct frr_yang_module_info frr_bgp_notif_info = {
	.name = "frr-bgp-notif",
	.nodes = { { .xpath = NULL } },
};
/* clang-format on */

static struct list *notif_peer_hdr(const char *xpath, const struct peer *peer)
{
	const union sockunion *su = &peer->connection->su;
	struct list *args = yang_data_list_new();
	char xpath_arg[XPATH_MAXLEN];

	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/vrf", xpath);
	listnode_add(args, yang_data_new_string(xpath_arg, peer->bgp->name ? peer->bgp->name
									   : VRF_DEFAULT_NAME));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/remote-address", xpath);
	if (sockunion_family(su) == AF_INET)
		listnode_add(args, yang_data_new_ipv4(xpath_arg, &su->sin.sin_addr));
	else if (sockunion_family(su) == AF_INET6)
		listnode_add(args, yang_data_new_ipv6(xpath_arg, &su->sin6.sin6_addr));
	if (peer->conf_if) {
		snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/interface", xpath);
		listnode_add(args, yang_data_new_string(xpath_arg, peer->conf_if));
	}

	return args;
}

/* Clearing and Deleted are bgpd's own; the session is gone in both. */
static int peer_state_yang(enum bgp_fsm_status status)
{
	return status > Established ? Idle : status;
}

/*
 * XPath: /frr-bgp-notif:peer-state-change
 */
static int bgp_notif_peer_state_change(struct peer_connection *connection)
{
	const char *xpath = "/frr-bgp-notif:peer-state-change";
	int state = peer_state_yang(connection->status);
	char xpath_arg[XPATH_MAXLEN];
	struct list *args;

	/*
	 * The peer of an incoming connection that may collide is not the one
	 * configured. If it wins, its connection is moved to the configured
	 * peer before that becomes Established.
	 */
	if (!peer_is_config_node(connection->peer))
		return 0;

	if (state == peer_state_yang(connection->ostatus))
		return 0;

	args = notif_peer_hdr(xpath, connection->peer);
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/state", xpath);
	listnode_add(args, yang_data_new_enum(xpath_arg, state));

	return nb_notification_send(xpath, args);
}

/*
 * XPath: /frr-bgp-notif:end-of-rib
 */
void bgp_notif_end_of_rib(const struct peer *peer, afi_t afi, safi_t safi, bool received)
{
	const char *xpath = "/frr-bgp-notif:end-of-rib";
	const char *name = yang_afi_safi_value2identity(afi, safi);
	struct list *args = notif_peer_hdr(xpath, peer);
	char xpath_arg[XPATH_MAXLEN];

	if (name) {
		snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/afi-safi-name", xpath);
		listnode_add(args, yang_data_new_string(xpath_arg, name));
	}
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/direction", xpath);
	listnode_add(args, yang_data_new_enum(xpath_arg, received));

	nb_notification_send(xpath, args);
}

void bgp_notif_init(void)
{
	hook_register(peer_status_changed, bgp_notif_peer_state_change);
}
