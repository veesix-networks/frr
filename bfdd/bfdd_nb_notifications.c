// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * bfdd's YANG notifications.
 */

#include <zebra.h>

#include "linklist.h"
#include "northbound.h"
#include "vrf.h"
#include "yang_wrappers.h"

#include "bfd.h"

static void notif_add_addr(struct list *args, const char *xpath, const char *leaf, int family,
			   const struct in6_addr *addr)
{
	char xpath_arg[XPATH_MAXLEN];

	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/%s", xpath, leaf);
	if (family == AF_INET)
		listnode_add(args, yang_data_new_ipv4(xpath_arg, (const struct in_addr *)addr));
	else
		listnode_add(args, yang_data_new_ipv6(xpath_arg, addr));
}

static void notif_add_string(struct list *args, const char *xpath, const char *leaf,
			     const char *value)
{
	char xpath_arg[XPATH_MAXLEN];

	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/%s", xpath, leaf);
	listnode_add(args, yang_data_new_string(xpath_arg, value));
}

/*
 * XPath: /frr-bfdd:session-state-change
 */
void bfdd_notif_session_state_change(struct bfd_session *bs, uint8_t state)
{
	const char *xpath = "/frr-bfdd:session-state-change";
	const struct bfd_key *key = &bs->key;
	struct in6_addr local, peer;
	char xpath_arg[XPATH_MAXLEN];
	struct list *args;

	/* The clients of a session are told its state again when one joins. */
	if (state == bs->notif_state)
		return;
	bs->notif_state = state;

	/* The key is packed. */
	local = key->local;
	peer = key->peer;

	args = yang_data_list_new();
	notif_add_string(args, xpath, "vrf", key->vrfname[0] ? key->vrfname : VRF_DEFAULT_NAME);
	if (key->ifname[0])
		notif_add_string(args, xpath, "interface", key->ifname);
	if (key->bfdname[0])
		notif_add_string(args, xpath, "bfd-name", key->bfdname);
	notif_add_addr(args, xpath, "dest-addr", key->family, &peer);
	if (memcmp(&local, &in6addr_any, sizeof(local)))
		notif_add_addr(args, xpath, "source-addr", key->family, &local);
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/multi-hop", xpath);
	listnode_add(args, yang_data_new_bool(xpath_arg, key->mhop));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/state", xpath);
	listnode_add(args, yang_data_new_enum(xpath_arg, state));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/diagnostic", xpath);
	listnode_add(args, yang_data_new_enum(xpath_arg, bs->local_diag));

	nb_notification_send(xpath, args);
}
