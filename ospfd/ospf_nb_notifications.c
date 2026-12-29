// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * ospfd's YANG notifications.
 */

#include <zebra.h>

#include "if.h"
#include "linklist.h"
#include "northbound.h"
#include "table.h"
#include "vrf.h"
#include "yang_wrappers.h"

#include "ospfd/ospfd.h"
#include "ospfd/ospf_asbr.h"
#include "ospfd/ospf_lsa.h"
#include "ospfd/ospf_lsdb.h"
#include "ospfd/ospf_interface.h"
#include "ospfd/ospf_neighbor.h"
#include "ospfd/ospf_nsm.h"
#include "ospfd/ospf_nb_notifications.h"

/* clang-format off */
const struct frr_yang_module_info frr_ospf_notif_info = {
	.name = "frr-ospf-notif",
	.nodes = { { .xpath = NULL } },
};
/* clang-format on */

/* The values of nbr-state-type; ospfd frees a neighbor it moved to Deleted. */
static int nbr_state_yang(int state)
{
	return state <= NSM_Down ? 1 : state - NSM_Down + 1;
}

/*
 * XPath: /frr-ospf-notif:nbr-state-change
 */
static int ospf_notif_nbr_state_change(struct ospf_neighbor *nbr, int state, int old_state)
{
	const char *xpath = "/frr-ospf-notif:nbr-state-change";
	const struct ospf_interface *oi = nbr->oi;
	char xpath_arg[XPATH_MAXLEN];
	char addr[INET_ADDRSTRLEN];
	struct list *args;

	if (nbr_state_yang(state) == nbr_state_yang(old_state))
		return 0;

	args = yang_data_list_new();

	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/version", xpath);
	listnode_add(args, yang_data_new_string(xpath_arg, "ospfv2"));
	if (oi->ospf->instance) {
		snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/instance", xpath);
		listnode_add(args, yang_data_new_uint16(xpath_arg, oi->ospf->instance));
	}
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/vrf", xpath);
	listnode_add(args, yang_data_new_string(xpath_arg, ospf_get_name(oi->ospf)));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/area-id", xpath);
	snprintfrr(addr, sizeof(addr), "%pI4", &oi->area->area_id);
	listnode_add(args, yang_data_new_string(xpath_arg, addr));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/interface", xpath);
	listnode_add(args, yang_data_new_string(xpath_arg, oi->ifp->name));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/neighbor-router-id", xpath);
	snprintfrr(addr, sizeof(addr), "%pI4", &nbr->router_id);
	listnode_add(args, yang_data_new_string(xpath_arg, addr));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/neighbor-ip-addr", xpath);
	listnode_add(args, yang_data_new_ipv4(xpath_arg, &nbr->src));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/state", xpath);
	listnode_add(args, yang_data_new_enum(xpath_arg, nbr_state_yang(state)));

	return nb_notification_send(xpath, args);
}

void ospf_notif_init(void)
{
	hook_register(ospf_nsm_change, ospf_notif_nbr_state_change);
}
