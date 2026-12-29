// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * ospf6d's YANG notifications.
 */

#include <zebra.h>

#include "if.h"
#include "linklist.h"
#include "northbound.h"
#include "vrf.h"
#include "yang_wrappers.h"

#include "ospf6_proto.h"
#include "ospf6_lsa.h"
#include "ospf6_lsdb.h"
#include "ospf6_route.h"
#include "ospf6_top.h"
#include "ospf6_area.h"
#include "ospf6_interface.h"
#include "ospf6_neighbor.h"
#include "ospf6_nb_notifications.h"

/* clang-format off */
const struct frr_yang_module_info frr_ospf_notif_info = {
	.name = "frr-ospf-notif",
	.nodes = { { .xpath = NULL } },
};
/* clang-format on */

/*
 * XPath: /frr-ospf-notif:nbr-state-change
 *
 * The values of nbr-state-type are those of OSPF6_NEIGHBOR_*.
 */
static int ospf6_notif_nbr_state_change(struct ospf6_neighbor *on, int state, int old_state)
{
	const char *xpath = "/frr-ospf-notif:nbr-state-change";
	const struct ospf6_interface *oi = on->ospf6_if;
	char xpath_arg[XPATH_MAXLEN];
	char addr[INET_ADDRSTRLEN];
	struct list *args = yang_data_list_new();

	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/version", xpath);
	listnode_add(args, yang_data_new_string(xpath_arg, "ospfv3"));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/vrf", xpath);
	listnode_add(args, yang_data_new_string(xpath_arg, oi->interface->vrf->name));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/area-id", xpath);
	snprintfrr(addr, sizeof(addr), "%pI4", &oi->area->area_id);
	listnode_add(args, yang_data_new_string(xpath_arg, addr));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/interface", xpath);
	listnode_add(args, yang_data_new_string(xpath_arg, oi->interface->name));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/neighbor-router-id", xpath);
	snprintfrr(addr, sizeof(addr), "%pI4", &on->router_id);
	listnode_add(args, yang_data_new_string(xpath_arg, addr));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/neighbor-ip-addr", xpath);
	listnode_add(args, yang_data_new_ipv6(xpath_arg, &on->linklocal_addr));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/state", xpath);
	listnode_add(args, yang_data_new_enum(xpath_arg, state));

	return nb_notification_send(xpath, args);
}

void ospf6_notif_init(void)
{
	hook_register(ospf6_neighbor_change, ospf6_notif_nbr_state_change);
}
