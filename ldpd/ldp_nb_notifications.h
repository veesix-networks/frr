// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * ldpd's YANG notifications, sent by the parent process.
 */

#ifndef _FRR_LDP_NB_NOTIFICATIONS_H_
#define _FRR_LDP_NB_NOTIFICATIONS_H_

struct ldp_nbr_state;

extern const struct frr_yang_module_info frr_ldp_notif_info;

extern void ldp_notif_nbr_state_change(const struct ldp_nbr_state *nbr);

#endif /* _FRR_LDP_NB_NOTIFICATIONS_H_ */
