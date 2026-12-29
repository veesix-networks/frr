// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * ldpd's YANG notifications, sent by the parent process.
 */

#include <zebra.h>

#include "ldpd.h"

#include "linklist.h"
#include "northbound.h"
#include "yang_wrappers.h"

#include "ldp_nb_notifications.h"

/* clang-format off */
const struct frr_yang_module_info frr_ldp_notif_info = {
	.name = "frr-ldp-notif",
	.nodes = { { .xpath = NULL } },
};
/* clang-format on */

static const char *nbr_state_yang(int state)
{
	switch (state) {
	case NBR_STA_INITIAL:
		return "initialized";
	case NBR_STA_OPENREC:
		return "openrec";
	case NBR_STA_OPENSENT:
		return "opensent";
	case NBR_STA_OPER:
		return "operational";
	default:
		return "non-existent";
	}
}

/*
 * XPath: /frr-ldp-notif:nbr-state-change
 */
void ldp_notif_nbr_state_change(const struct ldp_nbr_state *nbr)
{
	const char *xpath = "/frr-ldp-notif:nbr-state-change";
	struct list *args = yang_data_list_new();
	char xpath_arg[XPATH_MAXLEN];
	char lsr_id[INET_ADDRSTRLEN];

	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/lsr-id", xpath);
	snprintfrr(lsr_id, sizeof(lsr_id), "%pI4", &nbr->id);
	listnode_add(args, yang_data_new_string(xpath_arg, lsr_id));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/remote-address", xpath);
	if (nbr->af == AF_INET)
		listnode_add(args, yang_data_new_ipv4(xpath_arg, &nbr->raddr.v4));
	else
		listnode_add(args, yang_data_new_ipv6(xpath_arg, &nbr->raddr.v6));
	snprintfrr(xpath_arg, sizeof(xpath_arg), "%s/state", xpath);
	listnode_add(args, yang_data_new_string(xpath_arg, nbr_state_yang(nbr->state)));

	nb_notification_send(xpath, args);
}
